# API contract

This page is the exact list of what the web app can ask the API, and what it gets back. The
API is the FastAPI server. The contract is written once, in Python, as **Pydantic models**
(Python classes that describe and check data). FastAPI turns those models into an
**OpenAPI file**: a machine-readable list of every endpoint and its data. The web app
generates its TypeScript types from that file with `openapi-typescript`. So there is one
source of truth: change a Pydantic model, regenerate, and the web build fails wherever it no
longer matches. Nobody writes API types by hand in TypeScript. The vision worker (the GPU
program that analyses the video) uses the same Python models for its side, in section 5.

**Status:** plan only. It builds on `docs/web-app-plan.md` and on the data model in the
architecture plan.

---

## 1. Conventions

These rules hold for every endpoint, so they are stated once here.

| Topic | Rule |
| --- | --- |
| **Base path** | Every endpoint starts with `/v1`, e.g. `GET /v1/me`. A new version (`/v2`) is only made for a breaking change: removing or renaming a field, or changing its type. Adding a field or an endpoint is not breaking. |
| **Sign-in token** | Every call sends `Authorization: Bearer <token>`, where the token is the Supabase sign-in token (a JWT: a signed note saying who you are). The API checks the signature and reads your user id from it. Missing or expired token: `401 unauthenticated`. Only `GET /v1/health` needs no token. |
| **First call creates you** | The first signed-in call from a new user creates their user row. There is no "register" endpoint: sign-up and invites are Supabase's job. |
| **JSON names** | `snake_case`, e.g. `height_cm`. |
| **Ids** | UUIDs (random 128-bit ids, written as strings like `"3f2b…"`). |
| **Timestamps** | ISO 8601 in UTC with a `Z`, e.g. `"2026-12-08T14:03:00Z"`. Field names end in `_at`. A calendar date (the day you played) is `YYYY-MM-DD`. |
| **Times in a video** | Seconds from the start of the original video, as a decimal number. Names end in `_s`, e.g. `t_contact_s`. Never frame numbers: the playback copy may have a different frame rate. |
| **Units in names** | Every number with a unit says it in its name: `_m` metres, `_cm`, `_kmh` km/h, `_mps` metres per second (not `_ms`, which reads as milliseconds), `_px` pixels, `_bytes`. Court positions are metres in the court frame from `court.py`: origin at the near-left singles corner, `x` across, `y` towards the far baseline. Image positions are pixels in the **original video's** frame (after the phone's rotation is applied). |
| **Errors** | One format everywhere: **problem+json** (the internet standard RFC 9457 for error bodies, `Content-Type: application/problem+json`). It carries a stable `code` that the web app switches on. See `Problem` in section 4 and the code list in section 3.9. `Problem`, `ErrorCode` and `FailureCode` are always in the OpenAPI file. |
| **Validation errors** | A body or query that breaks a rule answers `422 validation_failed`, with one entry per bad field in `errors`. FastAPI's own 422 format is replaced by this one, so the web app handles one shape. |
| **Someone else's thing** | Asking for another user's session or shot answers `404 not_found`, exactly as if it didn't exist. Nobody can learn which ids are real. |
| **Lists** | Only the sessions list is paged (with a cursor: an opaque bookmark string the server hands back, meaning "carry on from here"). Everything else returns all its items at once, because each is bounded by one video or one date range. Every list is an object `{ "items": [...] }`, never a bare array, so paging can be added later without a breaking change. |
| **Plain bodies** | A success response is the resource itself, with no `{ "data": ... }` wrapper. The HTTP status says whether it worked. |
| **Download links** | Any `*_url` in a response is a **presigned URL**: a link to one file in storage, signed by the API, that stops working after a time (`url_expires_at`). Links for reading last 1 hour; links for uploading last 15 minutes. |
| **Safe to repeat** | Some calls may be sent twice by accident (double tap, retry after a dropped connection). The ones that matter are made **idempotent**: sending them twice has the same effect as once. Details per endpoint. |

---

## 2. The session's life: the status state machine

A session is one uploaded video and everything found in it. Its `status` field says where it
is. Only the listed endpoints (or the worker) move it.

```
             POST upload            POST upload/complete        POST process
  created ───────────────▶ uploading ─────────────────▶ uploaded ───────────▶ queued
     ▲                         │                                                │
     └──── DELETE upload ──────┘                          worker's first        │
                                                          progress report       ▼
                                      ready ◀── worker: complete ──────── processing
                                                                          (stage, progress)
                                      failed ◀── worker: fail, or no report      │
                                        │        for 15 minutes ◀────────────────┘
                                        │        (or queued for over 6 hours)
                                        └──── POST process (retry) ───▶ queued
```

`uploading` means a multipart upload (the video sent in numbered pieces) is open. `ready` is
final in v1. This table is the only home of the status rules; the API's `services/status.py`
implements it and `test_status.py` checks every cell.

| Action | Allowed from | New status | Refused with |
| --- | --- | --- | --- |
| open upload | `created`, `uploading` | `uploading` | `409 session_locked` |
| complete upload | `uploading` (`uploaded`: return unchanged) | `uploaded` | `409 stale_upload` |
| cancel upload | `uploading` | `created` | `409 stale_upload` |
| save corners | `created`, `uploading`, `uploaded`, `failed` | (no change) | `409 session_locked` |
| process | `uploaded`, `failed` (`queued`/`processing`: return unchanged) | `queued` | `created`/`uploading`: `409 video_not_uploaded`; `ready`: `409 already_processed` |
| worker progress | `queued`, `processing` | `processing` | `409 stale_job` |
| worker complete | `queued`, `processing` | `ready` | `409 stale_job` |
| worker fail | `queued`, `processing` | `failed` | `409 stale_job` |
| timeout (on read) | `processing` with no report for 15 min, or `queued` for over 6 h | `failed` (`worker_timeout`) | — |
| delete session | anything but `queued`, `processing` | (gone) | `409 session_busy` |

Saving corners doesn't change the status, so you can tap corners while the upload runs.

**What "retry" does.** `POST /sessions/{id}/process` on a `failed` session runs the same checks
as the first time (limits included), clears the old failure, makes a new job id and puts the
session back to `queued`. You may change the corners before retrying. A session can be
processed at most 3 times (`attempt` counts them), so a broken video can't burn GPU time
forever. Failed runs don't count against the monthly minutes.

**The 15-minute timeout.** If a `processing` session hears nothing from the worker for 15
minutes (the worker crashed), the API marks it `failed` with code `worker_timeout`. A session
`queued` for more than 6 hours (the job never reached the worker) fails the same way. The API
checks both when the session is read, so no timer process is needed.

**Processing stages**, in order: `preparing` (reading the video, making the playback copy),
`pose` (finding your body joints), `ball` (finding the ball), `events` (hits and bounces),
`shot_types`, `measurements`, `saving`. `progress` is for the whole job, not one stage.

---

## 3. Endpoints

Each endpoint lists its checks. "Owner" means: the session (or shot) must belong to the
caller, else `404 not_found`. Every endpoint can also return `401 unauthenticated` and
`422 validation_failed`; those are not repeated below.

### 3.1 Health

**`GET /v1/health`**: is the API running. No token. `200 {"status": "ok"}`.

### 3.2 Me: profile, limits, usage

**`GET /v1/me`**: your profile, your limits, and what you've used this month.
- Response `200`: `Me`.

**`PUT /v1/me`**: save your profile. Replaces all profile fields at once (the form is small).
- Body: `ProfileUpdate`.
- Response `200`: `Me`.
- Handedness and height only affect sessions processed after the change.

**`DELETE /v1/me`**: delete your account and everything stored for it: every storage file under
`users/<your id>/`, every row, and the Supabase sign-in account.
- Response `204` (no body).
- Errors: `409 session_busy` if a session is `queued` or `processing`. Wait for it to finish,
  so the worker doesn't write files after the deletion.
- Sending it twice is safe: the second call gets `401`, because the account is gone.

### 3.3 Sessions

**`POST /v1/sessions`**: create a session.
- Body: `SessionCreate`.
- Response `201`: `Session`, with a `Location: /v1/sessions/{id}` header.
- Errors: `409 profile_incomplete` (handedness and height are missing; the pipeline needs both).
- Not safe to repeat. The web app disables the Create button while the call runs. If a reply is
  lost and the person taps again, they get one extra empty session, which they can delete. It
  costs no GPU time.

**`GET /v1/sessions`**: your sessions, newest first.
- Query: `limit` (integer 1–100, default 50), `cursor` (string, from the previous page's
  `next_cursor`).
- Response `200`: `SessionList`. `next_cursor` is `null` on the last page.
- Paged by `(created_at, id)`, so a session created while you scroll doesn't shift the pages.

**`GET /v1/sessions/{id}`**: one session, with its status, progress, video facts, corners, and
playback link. The web app polls this every 3 s while `queued` or `processing`.
- Response `200`: `Session`. Owner.

**`PATCH /v1/sessions/{id}`**: change the date, type, surface or notes. Only the fields sent are
changed.
- Body: `SessionUpdate`. Response `200`: `Session`. Owner.

**`DELETE /v1/sessions/{id}`**: delete a session, its video, its tracks and its shots.
- Response `204`. Owner.
- Errors: `409 session_busy` while `queued` or `processing`.
- If an upload is open, it is cancelled in storage too.

### 3.4 Upload

The browser sends the video straight to storage in numbered parts (S3 multipart upload),
handled by Uppy (`@uppy/aws-s3`). The API only signs the links. These five endpoints are
exactly the five calls Uppy needs; one small adapter file in the web app maps them onto Uppy's
option names.

The browser chooses the part size. Every part except the last must be the same size and at
least 5 MiB; storage refuses anything else at `complete`.

**`POST /v1/sessions/{id}/upload`**: open an upload.
- Body: `UploadStart`.
- Response `201`: `UploadStarted` (`upload_id`). Owner.
- Status must be `created` or `uploading`; it becomes `uploading`. If an upload is already open,
  it is cancelled and replaced (the person picked another file).
- Checks before any byte is sent, so nobody uploads 1 GB only to be refused:
  - `422 file_too_large`: `size_bytes` over `limits.max_file_bytes`.
  - `422 unsupported_file_type`: `content_type` not `video/mp4` or `video/quicktime`.
  - `422 video_too_long`: `duration_s` over `limits.max_video_s`.
  - `403 monthly_minutes_exceeded`: `duration_s` is more than the minutes left this month.
  - `409 session_locked`: status is past `uploading`.
- `duration_s` here is what the browser read from the file, so it is only a first check. The
  real length is read in `complete` and checked again in `process`.

**`POST /v1/sessions/{id}/upload/part`**: sign the upload link for one part.
- Body: `PartSignRequest` (`upload_id`, `part_number`: 1–10000).
- Response `200`: `PartSigned` (`url`, `url_expires_at`, 15 minutes). Owner.
- Errors: `409 stale_upload` (`upload_id` is not the session's open upload).

**`GET /v1/sessions/{id}/upload/parts?upload_id=`**: which parts storage already has. Uppy uses
it to resume after a dropped connection or a page reload.
- Response `200`: `PartList`: `items` of `{part_number, size_bytes, etag}`. Owner.
- Errors: `409 stale_upload`.

**`POST /v1/sessions/{id}/upload/complete`**: join the parts into one file and check it.
- Body: `UploadComplete` (`upload_id`, `parts`: list of `{part_number, etag}`, in order). The
  `etag` is the receipt storage gave for each part.
- Response `200`: `Session`, now `uploaded`, with `video` filled in. Owner.
- The API checks the joined file's real size (a storage `HEAD` request), then reads its header
  with `ffprobe` (a tool that reads a video's facts without decoding it) to get length, frame
  rate, width, height and codec.
- Errors: `409 stale_upload`; `422 file_too_large` (real size over the limit; the file is
  deleted and the session goes back to `created`); `422 invalid_video` (no video stream, or
  unreadable; same clean-up); `422 video_too_long` (real length over the limit; same clean-up).
- Already `uploaded`: returns the session unchanged (safe to repeat).

**`DELETE /v1/sessions/{id}/upload?upload_id=`**: cancel an open upload. Storage drops the parts.
- Response `204`. Status goes back to `created`. Owner. Errors: `409 stale_upload`.

### 3.5 Court corners and the calibration frame

**`PUT /v1/sessions/{id}/calibration`**: save the four tapped court corners.
- Body: `CalibrationIn`: the four named corners in the video's own pixels, the width and height
  of the frame they were tapped on, and the time in the video of that frame.
- Response `200`: `Calibration`. Owner.
- Rules (checked by the Pydantic model):
  - every corner lies inside the frame (`0 ≤ x_px ≤ frame_width_px`, `0 ≤ y_px ≤ frame_height_px`);
  - the four corners, in the order near-left, near-right, far-right, far-left, make a convex
    shape (no corner pushed inward) whose sides don't cross. A swapped pair fails here, with `422 corners_invalid`,
    instead of quietly giving a wrong court.
- Errors: `409 session_locked` (status is `queued`, `processing` or `ready`).
- Python turns the named corners into the array order `court.compute_homography` expects. The
  homography itself is never sent to the browser: only the worker needs it.

**`GET /v1/sessions/{id}/frame?time_s=0`**: one frame of the uploaded video, as a JPEG. Only
for videos the browser can't decode itself (iPhone HEVC, the newer compression iPhones use by
default, on some browsers).
- Query: `time_s` (≥ 0; default 0). Rounded to whole seconds; a `time_s` past the end gives the
  last whole second.
- Response `200 image/jpeg`: the picture's bytes. Its size is `session.video.width_px` ×
  `height_px`. Owner.
- The API makes the JPEG with `ffmpeg` on each call. Nothing is stored. Each call costs about
  one second of CPU; the web app caches each `time_s` it has fetched.
- Errors: `409 video_not_uploaded`.

Why a time and not "the first frame": in `IMG_1373.MOV` the camera only settles after about
30 s. The corners must be tapped on a frame where the camera is in its final place.

### 3.6 Processing

**`POST /v1/sessions/{id}/process`**: queue the video for analysis, or retry a failed one.
- No body. Response `202` (accepted, not finished): `Session`, now `queued`. Owner.
- Checks, in this order:
  - Already `queued` or `processing`: return the session unchanged (safe to repeat). This comes
    first, or `already_processing` would match the session itself.
  - `409 video_not_uploaded`: status is `created` or `uploading`.
  - `409 calibration_missing`: no corners saved.
  - `409 calibration_frame_mismatch`: the corners were tapped on a frame whose size differs from
    the video's (for example, a rotated phone video). Tap again.
  - `409 profile_incomplete`.
  - `409 retry_limit_reached`: already tried 3 times.
  - `409 already_processing`: another of your sessions is `queued` or `processing`. One at a
    time per person.
  - `403 monthly_minutes_exceeded`: the video's real length is more than the minutes left.
- Already `ready`: `409 already_processed`.
- The global cap (videos processing at once, across everyone) is not an error: extra jobs wait,
  and `queue_position` shows it. Progress is read from `GET /v1/sessions/{id}`.

### 3.7 Shots

**`GET /v1/sessions/{id}/shots`**: every shot in a session, in time order, with its numbers.
- Query (both optional): `type` (`ShotType`), `in_out` (`in`, `out` or `close`).
- Response `200`: `ShotList` (`items`, no paging: one video has at most about a thousand shots,
  about 60 kB once compressed). Owner.
- Errors: `409 session_not_ready`.

**`PATCH /v1/shots/{id}`**: correct a shot's type.
- Body: `ShotTypeFix` (`type`).
- Response `200`: `Shot`, with `type.value` set, `type.confidence` 1 and `type_source` `user`.
  Owner (through the shot's session).
- Also writes one `Label correction` row (old type, new type, who, when): training data for the
  shot-type model.
- **Confirming the model's guess** (sending the type it already has, while `type_source` is
  `model`) does the same, with `old_type = new_type`: a confirmation is a training label too.
- The same type when `type_source` is already `user` changes nothing (safe to repeat).

### 3.8 Tracks and trends

**`GET /v1/sessions/{id}/tracks?start_s=&end_s=`**: the ball positions and body joints in one
time window, to draw the ball trail and skeleton over a shot's clip.
- Query: `start_s` (≥ 0), `end_s` (> `start_s`, at most 10 s later, else `422 window_too_long`).
  The web app asks for a shot's `clip.start_s` to `clip.end_s`; a shot's whole clip always fits
  in one window (clips are at most 10 s, section 4).
- Response `200`: `TrackWindow`. Owner. Errors: `409 session_not_ready`.
- The API reads only this window from the Parquet files; the browser never sees Parquet.

**`GET /v1/trends?metric=&shot_type=&from=&to=`**: one number per session over time, already
summed up by the server.
- Query: `metric` (`TrendMetric`, required), `shot_type` (optional; without it, one line per
  shot type), `from` and `to` (dates, optional, inclusive).
- Response `200`: `TrendSeries`. Only your `ready` sessions count.
- Each session's value is the average (or share) over its shots whose number for that metric
  is **not** `uncertain`. `n_shots` says how many shots it rests on, so the chart can fade
  thin points.
- `in_percent`: shots whose `in_out` is `close` are left out of both the top and the bottom of
  the share.
- `distance_covered_m` is a session metric: `shot_type` is ignored, and the answer is one line
  with `shot_type: null`.
- `shot_count` counts all shots, including those whose type is uncertain (grouped by the type
  they were given).

### 3.9 Error codes

The `code` values, all in one Python `StrEnum`, `ErrorCode`, so the web app gets them as a
TypeScript union.

| Status | Codes |
| --- | --- |
| 401 | `unauthenticated` |
| 403 | `monthly_minutes_exceeded` |
| 404 | `not_found` |
| 409 | `profile_incomplete`, `session_busy`, `session_locked`, `stale_upload`, `video_not_uploaded`, `calibration_missing`, `calibration_frame_mismatch`, `already_processing`, `already_processed`, `retry_limit_reached`, `session_not_ready` |
| 422 | `validation_failed`, `corners_invalid`, `file_too_large`, `unsupported_file_type`, `video_too_long`, `invalid_video`, `window_too_long` |
| 500 | `internal` (the message never includes internal details) |

Failure codes on a `failed` session (`FailureCode`, in `Session.failure.code`, not HTTP errors):
`video_unreadable`, `court_not_found` (the corners don't fit the video), `no_player_found`,
`no_ball_found`, `worker_timeout`, `internal`.

The worker's own error codes (`stale_job`, `key_outside_prefix`) are a separate list, used only
by the internal worker routes and kept out of the public OpenAPI file (section 5).

---

## 4. Shared data shapes

Written as Pydantic-style Python. `Literal[...]` means "one of these strings"; each becomes a
TypeScript union. `X | None` means the field may be `null`. Fields are always present in
responses, even when `null`, so the TypeScript types have no optional fields to forget.

The value lists the web app loops over (`SessionStatus`, `Stage`, `ErrorCode`, `FailureCode`)
are Python `StrEnum` classes, so each is one named schema in OpenAPI. (A `Literal` would be
written out inside every field that uses it, with no name of its own.)

### Basic pieces

```python
class Problem(BaseModel):                 # every error body
    type: str = "about:blank"
    title: str                            # short, for people: "Monthly minutes used up"
    status: int                           # same as the HTTP status
    code: ErrorCode                       # stable; the web app switches on this
    detail: str                           # one sentence the web app can show as it is
    errors: list[FieldError] = []         # only for 422 validation_failed

class FieldError(BaseModel):
    field: str                            # dotted path, e.g. "corners.near_left.x_px"
    message: str

class PixelPoint(BaseModel):              # in the original video's pixels
    x_px: float = Field(ge=0)
    y_px: float = Field(ge=0)

class CourtPoint(BaseModel):              # metres, court frame from court.py
    x_m: float
    y_m: float

class Measured[T](BaseModel):             # every metric, one shape
    value: T | None                       # None: could not be measured
    confidence: float = Field(ge=0, le=1) # 0 when value is None
    uncertain: bool                       # worked out by the API; the UI greys it out

class MeasuredIn[T](BaseModel):           # what the worker sends; the API adds `uncertain`
    value: T | None
    confidence: float = Field(ge=0, le=1)
```

**How confidence is shown: each metric is `{value, confidence, uncertain}`.** The number and
its confidence travel together, so the UI can't show one without the other. `uncertain` is
decided in Python, from a threshold per metric kept in one place in the API. The web app never
decides what "low" means, so the rule isn't written twice.

### Me, profile, limits

```python
Handedness = Literal["right", "left"]
Level = Literal["beginner", "intermediate", "advanced", "competitive"]

class ProfileUpdate(BaseModel):           # body of PUT /me
    display_name: str = Field(min_length=1, max_length=60)
    handedness: Handedness
    height_cm: int = Field(ge=100, le=230)
    level: Level | None = None
    goals: str | None = Field(default=None, max_length=500)

class Profile(BaseModel):
    display_name: str | None
    email: str                            # from the sign-in token; read only
    handedness: Handedness | None
    height_cm: int | None
    level: Level | None
    goals: str | None
    complete: bool                        # handedness and height both set

class Limits(BaseModel):                  # values set in API config, the same for everyone in v1
    monthly_minutes: int                  # video minutes you may process per calendar month (UTC)
    max_video_s: int                      # longest single video
    max_file_bytes: int
    max_attempts: int                     # processing tries per session (3)

class Usage(BaseModel):
    minutes_used: float                   # this month: queued + processing + ready sessions
    minutes_left: float
    resets_at: datetime                   # start of next month, UTC
    active_session_id: UUID | None        # your session that is queued or processing, if any

class Me(BaseModel):
    id: UUID
    profile: Profile
    limits: Limits
    usage: Usage
```

Minutes are counted from sessions, not from a separate counter: the sum of the video lengths of
your sessions queued this month that are `queued`, `processing` or `ready`, **including ones you
have since deleted**. A failed run then gives its minutes back by itself, with no refund code,
but deleting a processed session doesn't.

### Sessions

```python
SessionType = Literal["practice", "match", "drill"]
Surface = Literal["hard", "clay", "grass", "other"]
SessionStatus = StrEnum("SessionStatus", ["created", "uploading", "uploaded", "queued",
                                         "processing", "ready", "failed"])
Stage = StrEnum("Stage", ["preparing", "pose", "ball", "events", "shot_types",
                          "measurements", "saving"])   # each value equals its name

class SessionCreate(BaseModel):
    played_on: date
    type: SessionType
    surface: Surface
    notes: str | None = Field(default=None, max_length=1000)

class SessionUpdate(BaseModel):           # PATCH: send only what changes
    played_on: date | None = None
    type: SessionType | None = None
    surface: Surface | None = None
    notes: str | None = Field(default=None, max_length=1000)

class VideoFacts(BaseModel):              # read by ffprobe at upload/complete
    duration_s: float
    fps: float
    width_px: int                         # after rotation, as the video is shown
    height_px: int
    codec: str                            # e.g. "h264", "hevc"

class Video(VideoFacts):
    playback_url: str | None              # H.264 copy, made by the worker; None until ready
    url_expires_at: datetime | None

class Failure(BaseModel):
    code: FailureCode
    message: str                          # plain words, safe to show

class Session(BaseModel):
    id: UUID
    created_at: datetime
    played_on: date
    type: SessionType
    surface: Surface
    notes: str | None
    status: SessionStatus
    stage: Stage | None                   # only while processing
    progress: float | None                # 0–1, only while processing
    queue_position: int | None            # 1 = next; only while queued
    attempt: int                          # processing tries so far
    failure: Failure | None               # only when failed
    video: Video | None                   # None until uploaded
    calibration: Calibration | None
    shot_count: int | None                # None until ready
    distance_covered_m: Measured[float] | None   # session metric; None until ready

class SessionListItem(BaseModel):         # lighter: no links to sign for every row
    id: UUID
    created_at: datetime
    played_on: date
    type: SessionType
    status: SessionStatus
    duration_s: float | None
    shot_count: int | None

class SessionList(BaseModel):
    items: list[SessionListItem]
    next_cursor: str | None
```

### Upload

```python
class UploadStart(BaseModel):
    filename: str = Field(max_length=255)  # kept for display only; never used in a storage key
    content_type: str = Field(max_length=100)  # the API answers unsupported_file_type unless
                                               # it is video/mp4 or video/quicktime
    size_bytes: int = Field(gt=0)
    duration_s: float = Field(gt=0)        # as the browser read it

class UploadStarted(BaseModel):
    upload_id: str

class PartSignRequest(BaseModel):
    upload_id: str
    part_number: int = Field(ge=1, le=10000)

class PartSigned(BaseModel):
    url: str
    url_expires_at: datetime

class UploadedPart(BaseModel):
    part_number: int
    size_bytes: int
    etag: str

class PartList(BaseModel):
    items: list[UploadedPart]

class PartReceipt(BaseModel):
    part_number: int
    etag: str                              # the receipt storage gave for the part

class UploadComplete(BaseModel):
    upload_id: str
    parts: list[PartReceipt] = Field(min_length=1)
```

The storage key is never sent by the browser. The API always builds it as
`users/<user_id>/sessions/<session_id>/original.<ext>`, so a caller can't point an upload at
someone else's folder.

### Calibration

```python
class Corners(BaseModel):                 # named, so they can't arrive in the wrong order
    near_left: PixelPoint
    near_right: PixelPoint
    far_right: PixelPoint
    far_left: PixelPoint

class CalibrationIn(BaseModel):
    frame_time_s: float = Field(ge=0)     # which frame the corners were tapped on
    frame_width_px: int = Field(gt=0)
    frame_height_px: int = Field(gt=0)
    corners: Corners
    # model_validator: corners inside the frame; convex, sides not crossing

class Calibration(CalibrationIn):
    updated_at: datetime
```

### Shots

```python
ShotType = Literal["forehand", "backhand", "serve", "volley", "overhead"]
InOut = Literal["in", "out", "close"]     # "close": too near the line to judge; not a guess
Depth = Literal["deep", "mid", "short"]
Direction = Literal["cross_court", "middle", "down_the_line"]
ContactPoint = Literal["in_front", "beside", "late"]

class Clip(BaseModel):                    # a time range in the playback video, not a file
    start_s: float
    end_s: float
    # model_validator: 0 < end_s − start_s ≤ 10, so a clip always fits one track window.
    # The worker sends Clip too, so it can't send a longer one.

class Shot(BaseModel):
    id: UUID
    session_id: UUID
    index: int                            # 1, 2, 3… in time order
    t_contact_s: float
    clip: Clip
    type: Measured[ShotType]
    type_source: Literal["model", "user"]
    speed_avg_kmh: Measured[float]        # contact to bounce
    speed_launch_kmh: Measured[float]     # flight-model estimate; what a radar gun shows
    racket_speed_mps: Measured[float]
    contact_point: Measured[ContactPoint]
    player_xy_m: Measured[CourtPoint]     # where you stood at contact
    landing_xy_m: Measured[CourtPoint]    # where the ball bounced
    in_out: Measured[InOut]
    depth: Measured[Depth]
    direction: Measured[Direction]

class ShotList(BaseModel):
    items: list[Shot]

class ShotTypeFix(BaseModel):
    type: ShotType
```

A clip is a start and end time in the one playback video. The web player seeks to `start_s`.
This avoids cutting and storing hundreds of small clip files per session. `playback.mp4` keeps
the original's timeline: not trimmed, starting at 0, so `video.currentTime` equals these
seconds.

### Tracks

```python
KEYPOINT_NAMES = [                        # the 17 COCO body joints (the joint list of a widely
                                          # used body-pose dataset), in this order
    "nose", "left_eye", "right_eye", "left_ear", "right_ear",
    "left_shoulder", "right_shoulder", "left_elbow", "right_elbow",
    "left_wrist", "right_wrist", "left_hip", "right_hip",
    "left_knee", "right_knee", "left_ankle", "right_ankle",
]

class BallPoint(BaseModel):
    t_s: float
    x_px: float
    y_px: float
    confidence: float

class Keypoint(BaseModel):
    x_px: float
    y_px: float
    confidence: float

class PoseFrame(BaseModel):
    t_s: float
    keypoints: list[Keypoint | None]      # same order as keypoint_names; None = not seen

class TrackWindow(BaseModel):
    start_s: float
    end_s: float
    keypoint_names: list[str]             # KEYPOINT_NAMES, sent so the web app doesn't copy it
    ball: list[BallPoint]                 # only frames where the ball was found
    pose: list[PoseFrame]                 # the tracked player only
```

Positions are in the original video's pixels. The web app scales them to the size the video is
shown at, as it does for the corner taps. A 10-second window at 60 fps is about 50 kB of JSON
before compression. A gap in `ball` longer than one frame means "ball not found": the trail
breaks there.

### Trends

```python
TrendMetric = Literal["speed_launch_kmh", "speed_avg_kmh", "racket_speed_mps",
                      "in_percent", "deep_percent", "shot_count", "distance_covered_m"]

class TrendPoint(BaseModel):
    session_id: UUID
    played_on: date
    value: float | None                   # None: no certain shots of this type that session
    n_shots: int

class TrendLine(BaseModel):
    shot_type: ShotType | None            # None for session-wide metrics (distance_covered_m)
    points: list[TrendPoint]              # oldest first

class TrendSeries(BaseModel):
    metric: TrendMetric
    unit: Literal["km/h", "m/s", "%", "shots", "m"]
    lines: list[TrendLine]
```

---

## 5. Between the API and the vision worker

The worker is the GPU program that runs the six pipeline stages. The interface is kept as
narrow as possible: **one job message in, three kinds of report out, plus files in storage.**
The worker never connects to Postgres. It reports back to the API over HTTP, and the API writes
every row. So only the API knows the database tables, the GPU machine holds no database
password, and a stub worker is a short script. This is the recommended default, pending Paul's
answer (section 8, question 1): the architecture plan has the worker write rows itself.

The job and report models live in one Python module, `tennis_contract.worker`
(`api/contract/src/tennis_contract/worker.py`), that the API, the real worker and the stub
worker all import.

### What the API hands the worker

Put on the job queue when a session becomes `queued`. The global cap is the worker's
concurrency: with a cap of 2, at most 2 jobs run and the rest wait in the queue.

```python
class Job(BaseModel):
    job_id: UUID                          # new for every attempt
    session_id: UUID
    video_key: str                        # users/<u>/sessions/<s>/original.mov
    output_prefix: str                    # users/<u>/sessions/<s>/   (worker writes only here)
    video: VideoFacts                     # the ffprobe facts (no links)
    corners_px: list[tuple[float, float]] # 4 points, already in court.py order:
                                          # near-left, near-right, far-right, far-left
    frame_time_s: float                   # frame the corners were tapped on
    handedness: Handedness
    height_cm: int
    report_url: str                       # e.g. https://api…/internal/jobs/<job_id>
```

The API turns the named corners into the ordered list here, once. The worker reads and writes
storage with its own storage key, limited to the bucket.

### What the worker sends back

Three internal endpoints, not in the public OpenAPI file. Each needs the header
`Authorization: Bearer <WORKER_TOKEN>`, a secret shared by the API and the worker only.

| Call | Body | What the API does |
| --- | --- | --- |
| `POST /internal/jobs/{job_id}/progress` | `ProgressReport` | First call: `queued` → `processing`. Stores stage, progress and the time heard (for the 15-minute timeout). |
| `POST /internal/jobs/{job_id}/complete` | `JobResult` | In one database transaction: writes the shots and bounces, the playback and track file keys and `distance_covered_m`, then sets `ready`. |
| `POST /internal/jobs/{job_id}/fail` | `FailReport` | Sets `failed`. |

The worker sends a `progress` report at least every 2 minutes, even within one stage (repeating
the same stage with a higher `progress`). Otherwise a long `ball` stage would hit the 15-minute
timeout while the worker is healthy.

```python
class ProgressReport(BaseModel):
    stage: Stage
    progress: float = Field(ge=0, le=1)

class FailReport(BaseModel):
    code: FailureCode
    message: str

class ShotResult(BaseModel):              # Shot without id, session_id and type_source
    index: int
    t_contact_s: float
    clip: Clip                            # at most 10 s, checked by Clip's validator
    type: MeasuredIn[ShotType]            # the API adds `uncertain`
    speed_avg_kmh: MeasuredIn[float]
    ...                                   # every other metric of Shot, same names

class BounceResult(BaseModel):
    t_s: float
    court_xy_m: CourtPoint
    shot_index: int | None                # the shot that landed here, if any

class JobResult(BaseModel):
    playback_key: str                     # {prefix}playback.mp4, H.264; same timeline as the
                                          # original: not trimmed, starts at 0
    ball_track_key: str                   # {prefix}tracks/ball.parquet
    pose_track_key: str                   # {prefix}tracks/pose.parquet
    shots: list[ShotResult]
    bounces: list[BounceResult]
    distance_covered_m: MeasuredIn[float]
```

**Rules that keep it safe to repeat and safe to race.** The worker routes use their own codes,
`WorkerErrorCode = Literal["stale_job", "key_outside_prefix"]` in `tennis_contract.worker`, not
in the public OpenAPI file.
- A report for a `job_id` that is not the session's current job answers `409 stale_job`, and
  the worker stops. This happens after a retry started a newer job.
- A report after the session timed out gets `409 stale_job`; the result is dropped and the
  person retries.
- A report for a deleted session answers `404`, and the worker stops and writes nothing more.
- `complete` sent twice replaces the first result; it never adds shots twice.
- Every key in `JobResult` must start with the job's `output_prefix`, else
  `422 key_outside_prefix`.

**Track files** (Parquet: a compact column-by-column file format), both sorted by `t_s`, in
row groups (blocks of rows the file can be read in separately) of about 10 s, so the API can
read one window without the whole file:
- `ball.parquet`: `t_s` float64, `x_px` float32, `y_px` float32, `confidence` float32; one row
  per frame the model ran on; `x_px` and `y_px` empty when no ball.
- `pose.parquet`: `t_s` float64, `joint` int8 (index into `KEYPOINT_NAMES`), `x_px`, `y_px`,
  `confidence` float32; one row per joint per frame, tracked player only.

The stub worker is described in `api-plan.md` section 6.

---

## 6. Not in v1

- AI coach endpoints (report and chat). Built last; the Shot and trend models are what its
  tools will read.
- Sharing a session with a coach or friend, and any roles or permissions.
- Recording in the browser.
- Reprocessing a `ready` session, or changing its corners after processing.
- Calibration with points other than the four singles corners (see section 7).
- Key frames per shot (needed only by the coach).
- v2 metrics: net clearance, spin type, serve toss, recovery time, fatigue trend. Also rally
  length, which needs match mode.
- Live progress over WebSockets (polling every 3 s instead), webhooks, an admin API (invites
  are sent from the Supabase dashboard), data export.
- Automatic deletion of original videos after N days. Videos are kept until you delete the
  session or your account (agreed, section 8, question 4).

## 7. Settled later, by building or measuring

These don't need Paul's call; they are settled when the work reaches them.

- **A corner outside the frame** (as in `IMG_1373.MOV`): if the vision side uses other line crossings (`to-build.md`, section 3), `CalibrationIn` gains a second form, an added field.
- **`ffmpeg` in the API:** if the host can't run it, the probe and frame jobs move to a small CPU task on the worker's queue.
- **Body joints:** 17 COCO joints fixed here; a 33-joint model such as MediaPipe is mapped down to them. Settle it when the pose model is chosen.
- **The "close" margin and "uncertain" thresholds** per metric: set by checking measurements against real values (such as a radar gun) once the pipeline exists.

## 8. Questions for Paul, and his answers

The only list of questions for Paul; the API and web plans point here.

1. **Worker and queue. Still open.** Do you confirm that the worker reports to the API over HTTP
   and never touches Postgres (section 5)? And that Modal's own queue replaces Redis and Celery
   (`api-plan.md` section 2)? Both are the recommended defaults, and the plans use them until
   answered. A yes means the architecture plan and `CLAUDE.md` change from "Celery worker" to
   "The API puts jobs on Modal with `spawn`. The worker reports progress and results to the API
   over HTTP and never connects to Postgres."
2. **Hosting accounts. Yes (9 Dec 2026).** Google Cloud Run for the API (an account with billing
   turned on, needed even for the free tier) and Vercel's free plan for the web app.
3. **Limit numbers. Yes, the suggested ones (9 Dec 2026):** 120 minutes a month, videos up to
   30 minutes, files up to 4 GB, 1–2 videos processing at once across everyone (start at 1).
   They are settings, revisited once the GPU price per minute is known.
4. **Keeping videos. Kept until the person deletes them (9 Dec 2026)**, the recommended default.
   Automatic deletion after some days stays out of v1 (section 6).
5. **Sign-in. Passwordless, no Google or Apple (9 Dec 2026).** A 6-digit code sent by email,
   typed into the app (`web-app-plan.md` section 4.3). This changes nothing in this contract:
   the API only checks the Supabase token, however it was got.
6. **Shorter plans. Yes (9 Dec 2026).** About 210 more lines move out of the plans into code
   comments and `docs/built/` pages as each part is built (UI wording, per-phase file lists,
   reasons beside rules).
