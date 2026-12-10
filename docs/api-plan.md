# Plan: the API server

The API server is the FastAPI program that sits between the web app and everything else. It
checks who you are, keeps the database, signs upload and download links, enforces the limits,
and hands videos to the vision worker. `docs/api-contract.md` is the source of truth for its
endpoints and data shapes; this page says how to build it.

**Status:** plan only. **Size:** large (8 phases after Phase 0, most small or medium). Open
questions for Paul: contract section 8.

---

## 1. What the API does, and what it doesn't

It checks sign-in, keeps the database, signs storage links, enforces limits and status rules,
queues jobs, and serves track windows. It does no vision work, never holds video bytes, and
sends no emails.

---

## 2. Hosting and services

A free app for a few people, so every piece is on a free tier or close to it. Nothing runs (or
bills) while nobody uses the app, except storage.

| Piece | Where | Cost | Why |
| --- | --- | --- | --- |
| **API** | **Google Cloud Run**, one container, `min-instances=0`, `max-instances=2`, 1 vCPU, 512 MiB, same region as Supabase. Agreed (contract section 8, question 2). | Free tier (2 M requests and 180 000 vCPU-seconds a month) | Runs any Docker image, so `ffmpeg` is one `apt-get` line. *Scales to zero*: no running machine, no bill, when idle. A *cold start* (first request after idle) takes 1–3 s. `max-instances=2` caps the worst-case bill. |
| **Postgres + Auth** | **Supabase free project** | Free (500 MB database, 50 000 users) | One provider for both. Sign-up off; invites sent from the dashboard. Passwordless sign-in with an email code (`web-app-plan.md` 4.3). |
| **Sign-in emails** | **Resend** (or any SMTP sender), set as Supabase's custom SMTP | Free tier (about 3 000 emails a month) | Every sign-in sends a code by email. Supabase's built-in sender is for testing only and sends very few an hour. Needs a domain you own, to send from. |
| **Storage** | **Cloudflare R2**, one private bucket | Free up to 10 GB, then about $0.015 per GB a month; no download fees | S3-compatible, so `boto3` and Uppy work with it. Free downloads matter for playback. |
| **Vision worker** | **Modal**, one GPU function (`tennis-worker` / `process_job`) | Pay per second of GPU; Modal's free monthly credit covers light use | Starts a GPU only when a job arrives, then shuts down. |
| **Secrets** | Cloud Run env vars from Google Secret Manager; Modal secrets | Pennies | No secret in code or in the browser. |

**Database connection.** Use Supabase's connection pooler in **session mode** (port 5432 on the
pooler host). Its direct address is IPv6-only, which Cloud Run can't reach. Session mode, unlike
transaction mode, keeps `asyncpg`'s prepared statements working. Pool of at most 5 connections per
API instance, so 2 instances use at most 10.

### The job queue: Modal's own queue, not Redis + Celery

**Recommendation (pending Paul's answer, contract section 8, question 1): the API calls
`modal.Function.from_name("tennis-worker", "process_job").spawn(job)`, and Modal holds the
waiting jobs.** The global cap is `max_containers=GLOBAL_CAP` on the Modal
function: with a cap of 2, two jobs run and the rest wait in Modal's queue, as the contract asks.
`spawn` is one function call, survives API restarts (Modal stores the call), and already caps
concurrency.

Why not the alternatives: Redis + Celery needs two always-on services, and a Postgres jobs table
needs an always-on poller. Both defeat a GPU that scales to zero.

**Kept swappable** behind one small interface in `adapters/queue.py`, written as a `Protocol`
(a Python description of which methods a class must have, so a fake can stand in for the real
one):

```python
class JobQueue(Protocol):
    async def enqueue(self, job: Job) -> None: ...
```

Three versions: `ModalQueue` (production), `LocalStubQueue` (local development: runs the stub
worker as a background task on your Mac) and `FakeQueue` (tests: only records jobs). Moving to a
Postgres table or Celery later means writing one new class.

`queue_position` comes from Postgres, not from Modal: 1 + the number of `queued` sessions (from
anyone) with an earlier `queued_at`. Modal runs jobs roughly in arrival order, so this is a close
estimate, which is all the progress bar needs.

### Where `ffprobe` and `ffmpeg` run: inside the API container

The Docker image installs Debian's `ffmpeg` package (about 80 MB). Both tools read the video
straight from R2 through a 5-minute signed link, using *range requests* (asking for only some
bytes of a file). `ffprobe` reads only the header; `ffmpeg -ss <time> -i <url> -frames:v 1` seeks
to one frame. Neither downloads the whole video, so 512 MiB of memory is plenty.

Safety rules for both (a video is a file a stranger sent you):

- Called with an argument list, never through a shell.
- Forced to the MP4/MOV reader (`-f mov`) and to HTTPS only (`-protocol_whitelist https,tls,tcp`),
  so a crafted file can't make `ffmpeg` fetch other addresses.
- A time limit: 30 s for `ffprobe`, 60 s for a frame. On timeout: `422 invalid_video`.

---

## 3. Code layout

Two Python packages under `api/`, plus the database migrations.

```
api/
  contract/                     package "tennis-contract": the Pydantic models, nothing else
  src/tennis_api/               package "tennis-api": the server
  db/migrations/                plain SQL migrations (dbmate)
  tests/
  Dockerfile
  pyproject.toml                tennis-api: depends on tennis-contract
  openapi.json                  generated, committed; the web app builds its types from it
  examples/*.json               one example per response the web app mocks: Me, Session (one per
                                status), SessionList, ShotList, TrackWindow, TrendSeries, Problem.
                                Made by export_examples; web's gen:api copies them
```

**Why two packages, and why neither imports `tennis_tracker`.** The contract models are needed by
the API, the stub worker and the real GPU worker, and the worker must not install FastAPI,
Postgres drivers or `boto3` just to read a `Job`. So they live in `tennis-contract`, whose only
dependencies are `pydantic` and `httpx`. The API never computes a homography (the mapping from
pixels to court metres), so importing `court.py` would pull OpenCV and NumPy in for nothing.
`tennis_contract.calibration` holds the little it needs: `Corners.as_court_order()` (near-left,
near-right, far-right, far-left, the order `court.compute_homography` expects) and the corner
checks (inside the frame; convex, sides not crossing), a few lines of cross-product arithmetic.
One test in the main repo, `tests/test_contract_court.py`, imports both packages and checks that
`compute_homography(Corners(...).as_court_order())` maps the near-left corner to (0, 0) m and the
far-right one to (8.23, 23.77) m. That guards the one seam between them.

### `api/contract/src/tennis_contract/` (Pydantic only)

One file per heading of contract section 4 (`common.py`, `me.py`, `sessions.py`, `upload.py`,
`calibration.py`, `shots.py`, `tracks.py`, `trends.py`), plus:

| File | One job |
| --- | --- |
| `base.py` | `ResponseModel` base: `json_schema_serialization_defaults_required=True`, so every response field is required in OpenAPI and the TypeScript types have no optional fields (the contract's "always present, even when null"). |
| `worker.py` | `Job`, `ProgressReport`, `FailReport`, `ShotResult`, `BounceResult`, `JobResult`, and `WorkerErrorCode` (`stale_job`, `key_outside_prefix`), used only by the `/internal` routes and kept out of the public OpenAPI file. |
| `report_client.py` | `ReportClient`: sends progress, complete and fail to `job.report_url` with the worker token. It retries each report with growing pauses for up to 10 minutes, then gives up (the session then times out and can be retried). Raises `JobCancelled` on `404` or `409`. Used by the stub and the real worker. |

### `api/src/tennis_api/`: layered

Each layer only calls the one below it: `routers/` (HTTP only: read the request, call one
service function, return its model) → `services/` (the rules: ownership, limits, status changes,
safe repeats) → `repos/` (SQL) and `adapters/` (outside services).

```
main.py             create_app(): routers, middleware, error handlers, and the lifespan (code run
                    at start and stop) that opens the database pool and the storage client
config.py           Settings (pydantic-settings), read from environment variables
errors.py           ApiError(code, detail), the status for each ErrorCode, problem+json handlers
logging.py          JSON log lines (structlog) and the request-id middleware
auth.py             verify_token(token) -> Claims: checks a Supabase token against its public keys
deps.py             FastAPI dependencies as short Annotated aliases (Conn, CurrentUser, WorkerAuth,
                    StorageDep, QueueDep, ProbeDep, SettingsDep); tests swap these
db.py               creates and closes the asyncpg pool (search_path=app); transaction() helper
export_openapi.py   python -m tennis_api.export_openapi > api/openapi.json
export_examples.py  writes api/examples/*.json from the stub worker's output and test factories
stub_worker.py      the fake pipeline (section 6); imports only tennis_contract, boto3, pyarrow
modal_stub.py       deploys stub_worker on Modal under the real worker's name (CPU only)
routers/            one file per resource (contract sections 3.1–3.8), plus internal_jobs.py
                    (the three worker endpoints, include_in_schema=False)
services/
  me.py             get and save the profile; build Me; delete the account
  limits.py         usage(), check_upload_start(), check_process(); the only place limits are worked out
  status.py         require(action, status): the status table in contract section 2
  sessions.py       create, list, get, update, delete (deleting a ready session writes a
                    deleted_minutes row); signs the playback link, adds queue_position
  upload.py         the five upload actions
  calibration.py    save corners; make a calibration frame (JPEG bytes, nothing stored)
  processing.py     start_processing (checks, then queue); expire_stale_jobs
  worker_reports.py progress, complete, fail
  shots.py          list shots; fix a type (writes the correction)
  tracks.py         validate the window; read it through adapters/tracks_reader.py
  trends.py         pick the column for a metric from a fixed list; group rows into lines
  uncertainty.py    one threshold per metric; measured(value, confidence, metric) -> Measured.
                    The only place "uncertain" is decided
repos/              plain SQL with asyncpg; every function takes user_id and filters by it
  users.py          get, create-if-missing, update profile, delete; tombstones for deleted accounts
  sessions.py       every session query, incl. compare-and-set status updates and the usage sums
  calibrations.py   upsert (insert, or update if the row exists) and get corners
  shots.py          insert shots and bounces in bulk (copy_records_to_table), list, update type,
                    insert a label correction. Worker complete runs in one transaction: delete the
                    session's shots and bounces, insert the new ones, so twice means replaced
  trends.py         the one aggregate query
adapters/           outside services, each behind a small Protocol so tests use fakes
  storage.py        Storage protocol and R2Storage (boto3): sign part, list parts, complete, abort,
                    sign GET, head, put, copy, delete prefix; network calls run in a thread
  queue.py          JobQueue protocol; ModalQueue, LocalStubQueue, FakeQueue
  video_probe.py    probe(url) -> VideoFacts (ffprobe; swaps width and height for 90° videos),
                    grab_frame(url, time_s) -> bytes (ffmpeg)
  tracks_reader.py  reads one time window from a Parquet file in R2 with pyarrow, skipping row
                    groups (blocks of rows the file can be read in separately) outside the window
  supabase_admin.py delete_auth_user(user_id) with httpx and the service-role key; no Supabase SDK
```

Dependencies of `tennis-api`: `fastapi`, `uvicorn[standard]`, `pydantic-settings`, `asyncpg`,
`pyjwt[crypto]`, `boto3`, `pyarrow`, `httpx`, `structlog`, `modal`, `tennis-contract`. Dev:
`pytest`, `pytest-asyncio`, `pytest-postgresql`, `pytest-cov`, `asgi-lifespan`, `ruff`. No GPU
package anywhere.

### Status changes: compare-and-set

The status rules are the table in contract section 2. Every status change is one SQL statement
that checks the old status in its `WHERE`
(`UPDATE ... WHERE id = $1 AND user_id = $2 AND status = ANY($3) RETURNING ...`). If two requests
race, only one matches; the other sees no row and gets the refusal. This is called
*compare-and-set*. It resolves races to one winner without any extra locking.

---

## 4. Database

### Choices

- **No ORM; `asyncpg` with plain SQL in `repos/`.** An ORM (a library that turns tables into
  Python classes) would add a third description of the data, next to the SQL tables and the
  Pydantic models. The queries here are few and fixed, so plain SQL is shorter and readable.
- **Migrations** (numbered files that change the database's shape) **are plain SQL files run by
  `dbmate`** (`brew install dbmate`), each with an "up" and a "down" part. Files:
  `api/db/migrations/20261208000001_init.sql`, then one file per change. Run
  `dbmate --no-dump-schema up` before deploying a new API version. Never edit a migration that
  has run on the real database; add a new one.
- **Tables live in their own schema, `app`, not `public`.** Supabase automatically publishes the
  `public` schema through its "Data API", which the browser can reach with the public key. `app`
  is not published, and the Data API is switched off in the project settings.
- **No Row Level Security rules** (RLS: Postgres checking every row against a per-user rule).
  Only the API connects, so ownership is checked there once. As a cheap lock, RLS is still
  *enabled with no policies* on every table, so no other role can read anything.
- **How ownership is enforced.** Every repository function that touches a user's data takes
  `user_id` and puts `user_id = $n` in its `WHERE`. There is no "get session by id" without it.
  The only lookups without a user are the worker's, by `job_id`, behind the worker token. Shots
  and bounces carry their own `user_id`, tied to the session's by a two-column foreign key, so it
  can't disagree. Every query can then filter by `user_id` directly, without a join. A test
  lists every route and fails if one isn't in the two-account access test (section 7).
- **Row lock for limits.** `process` starts with
  `SELECT 1 FROM users WHERE id = $1 FOR UPDATE`: a *row lock*, which makes a second request from
  the same person wait until the first has finished. So two quick taps can't both pass the
  monthly check.

### Tables

All times `timestamptz` (time with time zone, stored as UTC). Ids `uuid`, made by Postgres's
`gen_random_uuid()`, as the contract requires. Text columns use `CHECK` rules for the contract's
fixed values, so bad data can't get in even through a bug.

**`users`**: one row per person. Columns: `id` (the token's `sub`), `email`, then one column
per `ProfileUpdate` field with the same limits as `CHECK` rules; `created_at`, `updated_at`.

**`deleted_accounts`**: `user_id uuid` primary key, `deleted_at`. A *tombstone*: a token stays
valid for up to an hour after the account is deleted, and "first call creates you" would
otherwise bring the account back. The sign-in check refuses these ids with `401`.

**`sessions`**: one per uploaded video, holding the video facts and processing state (each is
one-to-one with a session, so no separate tables).

| Group | Columns |
| --- | --- |
| Identity | `id` uuid PK; `user_id` uuid not null → `users` on delete cascade; `created_at`; `UNIQUE (id, user_id)` (target of the shots' two-column key) |
| What you entered | `played_on` date; `type`, `surface` text with checks; `notes` text ≤ 1000 |
| Status | `status` text not null default `created`, check in the 7 values |
| Open upload | `upload_id`, `upload_filename`, `upload_content_type` text; `upload_size_bytes` bigint |
| Video facts | `video_key` text; `video_duration_s`, `video_fps` double precision; `video_width_px`, `video_height_px` int; `video_codec` text; `video_size_bytes` bigint |
| Processing | `attempt` smallint default 0; `job_id` uuid unique; `queued_at`, `last_report_at`, `finished_at`; `stage` text (check); `progress` real (0–1); `failure_code` text (check); `failure_message` text |
| Results | `playback_key`, `ball_track_key`, `pose_track_key` text; `shot_count` int; `distance_covered_m` double precision; `distance_covered_conf` real |

Consistency checks: `status <> 'failed' OR failure_code IS NOT NULL`;
`status IN ('created','uploading') OR video_key IS NOT NULL`;
`status <> 'ready' OR shot_count IS NOT NULL`.

Indexes (an *index* is a sorted lookup list that makes a query fast):

| Index | For |
| --- | --- |
| `(user_id, created_at DESC, id DESC)` | sessions list paging |
| `UNIQUE (user_id) WHERE status IN ('queued','processing')` | a *partial unique index* (a uniqueness rule that applies only to rows matching a condition): **one video at a time per person, enforced by Postgres itself**, even if two requests race; a clash becomes `409 already_processing` |
| `(queued_at) WHERE status = 'queued'` | `queue_position` |
| `(user_id, played_on) WHERE status = 'ready'` | trends |
| `(user_id, queued_at)` | monthly minutes |

**`calibrations`**: `session_id` uuid PK → `sessions` on delete cascade; `frame_time_s` double
(≥ 0); `frame_width_px`, `frame_height_px` int (> 0); eight double columns
`near_left_x_px, near_left_y_px, …, far_left_y_px`; `updated_at`. Named columns, not a list, for
the same reason the contract names the corners.

**`shots`**: one row per detected shot. Each metric is two columns, value and confidence, rather
than JSON, so trends can average them in SQL. `uncertain` is not stored: it is worked out from
the confidence on every read, so changing a threshold needs no data change.

| Columns | Rule |
| --- | --- |
| `id` uuid PK; `session_id`, `user_id` uuid | `FOREIGN KEY (session_id, user_id) → sessions (id, user_id) ON DELETE CASCADE` |
| `shot_index` int | > 0; `UNIQUE (session_id, shot_index)` (also the index for listing a session's shots in order) |
| `t_contact_s`, `clip_start_s`, `clip_end_s` double | `clip_end_s > clip_start_s` |
| `type_source` text | `type_source IN ('model','user')` |

Then one value column and one `_conf` column per `Measured` field of `Shot`, with the same names
(`CourtPoint` fields become `_x_m`, `_y_m`, `_xy_conf`).

Every value column may be null ("could not be measured"); every `_conf` is not null, 0–1.

**`bounces`**: `id` uuid PK; `session_id`, `user_id` with the same two-column key; `t_s`,
`court_x_m`, `court_y_m` double; `shot_id` uuid null → `shots` on delete set null. Indexes on
`session_id` and `shot_id`.

**`label_corrections`**: the training set for the shot-type model. `id` bigint identity PK;
`shot_id` uuid → `shots` on delete cascade; `user_id` uuid → `users` on delete cascade;
`old_type`, `new_type` text; `created_at`. Index on `shot_id`. Deleting your data deletes your
corrections too: they are yours.

**`deleted_minutes`**: `user_id` uuid → `users` on delete cascade; `queued_at` timestamptz not
null; `duration_s` double precision not null. One row written only when a `ready` session is
deleted, so deleting a processed session doesn't give its minutes back. Index
`(user_id, queued_at)`.

### The usage sums (`repos/sessions.py`)

```sql
-- minutes used this month (UTC)
SELECT coalesce(sum(video_duration_s), 0) / 60 FROM (
  SELECT video_duration_s, queued_at FROM app.sessions
   WHERE user_id = $1 AND status IN ('queued','processing','ready')
  UNION ALL
  SELECT duration_s, queued_at FROM app.deleted_minutes
   WHERE user_id = $1
) u WHERE queued_at >= date_trunc('month', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC';
```

A failed run still gives its minutes back by itself, as the contract wants.

---

## 5. Cross-cutting pieces

### Config (`config.py`)

`Settings(BaseSettings)` reads environment variables; a local `.env` file (git-ignored) for
development. Secrets marked `SecretStr`, so they never print in logs.

| Group | Variables |
| --- | --- |
| Database | `DATABASE_URL` (secret) |
| Auth | `SUPABASE_URL`; `SUPABASE_SERVICE_ROLE_KEY` (secret; used only to delete accounts) |
| Storage | `R2_ACCOUNT_ID`, `R2_BUCKET`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY` (secret) |
| Worker | `WORKER_TOKEN` (secret), `PUBLIC_BASE_URL` (for `report_url`), `QUEUE_BACKEND` (`modal` / `local_stub` / `fake`), `MODAL_TOKEN_ID`, `MODAL_TOKEN_SECRET` (secret) |
| Web | `CORS_ORIGINS` (list) |
| Limits | `MONTHLY_MINUTES=120`, `MAX_VIDEO_S=1800`, `MAX_FILE_BYTES=4 GiB`, `MAX_ATTEMPTS=3`, `WORKER_TIMEOUT_MIN=15`, `QUEUED_TIMEOUT_H=6` |

The limit numbers are the agreed defaults (contract section 8, question 3); they are settings,
so they can change without a code change. The global cap is not an API setting: it is `max_containers` on the Modal function.

### Sign-in check (`auth.py`, `deps.CurrentUser`)

A *JWT* is a signed note from Supabase saying who you are. New Supabase projects sign it with a
private key and publish the matching public keys as a *JWKS* (a JSON list of public keys) at
`{SUPABASE_URL}/auth/v1/.well-known/jwks.json`.

- `PyJWT`'s `PyJWKClient` fetches the keys and keeps them for 10 minutes. On an unknown key id
  it fetches again once (Supabase rotated its key). The fetch runs in a thread.
- Checks: signature (`ES256` or `RS256` only, never `none` or `HS256`), `exp`,
  `aud == "authenticated"`, `iss == {SUPABASE_URL}/auth/v1`, `role == "authenticated"`, `sub`
  present. Any failure: `401 unauthenticated`, with no reason given.
- Then: get the user row. Only if there is none (the first call), check `deleted_accounts` and
  refuse a listed id with `401`; otherwise insert the row (`ON CONFLICT (id) DO NOTHING`). So
  almost every request costs one small query.
- Worker endpoints use `WorkerAuth` instead: `hmac.compare_digest` against `WORKER_TOKEN`.

### Errors (`errors.py`): one handler, one shape

- Services raise `ApiError(ErrorCode.X, "one sentence")`. The HTTP status comes from one dict
  `STATUS_FOR_CODE`, so status and code can't disagree.
- Handlers, all producing `Problem` with `Content-Type: application/problem+json`:
  - `ApiError` → its status and code.
  - FastAPI's `RequestValidationError` → `422 validation_failed`, one `FieldError` per bad field
    (dotted path). If the error came from the corner checks (they raise Pydantic's
    `PydanticCustomError("corners_invalid", ...)`), the code is `corners_invalid` instead.
  - Starlette's 404 for an unknown route → `404 not_found`; 405 → `404 not_found` too.
  - Anything else → `500 internal`, "Something went wrong on our side." The full error goes to
    the log with the request id, never to the client.
- `create_app()` passes `responses={'4XX': {'model': Problem}, '5XX': {'model': Problem}}` to
  `FastAPI(...)`, so every route documents `Problem`, and `ErrorCode` and `FailureCode` appear in
  OpenAPI once. `test_openapi.py` checks that both enums are in `components.schemas`.
- The `/internal` worker routes raise `WorkerErrorCode`s (`409 stale_job`,
  `422 key_outside_prefix`) in the same problem+json shape; they are not in the public file.

### Logging (`logging.py`)

- One JSON line per event on standard output; Cloud Run's log viewer reads JSON lines as fields.
- Middleware: takes `X-Request-ID` from the request or makes one, binds it (and the user id,
  once known) to every log line of that request, and returns it as a response header.
- One access line per request: method, route template (not the raw path), status, time taken.
- Never logged: tokens, signed URLs (their signatures are passwords for an hour), email bodies.

### Limits

All in `services/limits.py`, called from the services, in the order the contract lists.
**No general request rate limiter.** Sign-up is by invite, the costly actions are already
limited, and `max-instances=2` caps the API's own bill. A proper limiter needs a shared store
(memory counters reset on every cold start), which isn't worth it yet. The calibration frame
costs about one second of CPU per call, and the web app caches each frame it fetches; that is
accepted.

### The stale-job sweep (`services/processing.expire_stale_jobs`)

One `UPDATE` marks as `failed` / `worker_timeout` the caller's `processing` sessions with
`last_report_at` older than 15 minutes, and their `queued` sessions with `queued_at` older than
6 hours (the job never reached the worker). It runs at the start of `GET /me`, `GET /sessions`,
`GET /sessions/{id}` and `POST .../process`. Modal's function timeout (2 hours) kills a worker
that hangs without crashing.

### Starting a job (`services/processing.start_processing`)

1. In one transaction: lock the user row, run the checks, set `queued`, new `job_id`,
   `attempt + 1`, `queued_at = now()`, clear the old failure. Commit.
2. Call `queue.enqueue(job)`.
3. If the enqueue fails: undo step 1 with one compare-and-set update (back to the old status and
   attempt), then `500 internal`. The person can simply press the button again.

### Signed links

Link lifetimes for the browser are in contract section 1. Links for `ffprobe`/`ffmpeg` last 5
minutes. Signing is local arithmetic, not a network call, so signing a fresh playback link on every
`GET /sessions/{id}` costs nothing. The worker doesn't use signed links: it has its own R2 key,
limited to this bucket. R2 can't limit a key to a folder, so the API checks that every key in a
`JobResult` starts with the job's `output_prefix`.

### Bucket rules

- Bucket CORS: allow `PUT` and `GET` from the web app's origin, and **expose `ETag`** (without
  it every multipart upload fails at the last step).
- Bucket lifecycle rule: abort unfinished multipart uploads after 1 day, so abandoned uploads
  don't fill storage.

### CORS (`main.py`)

*CORS* is the browser rule that decides which websites may call the API. Allowed origins: only
`CORS_ORIGINS` (the web app's address, plus `http://localhost:3000` in development). Methods
`GET, POST, PUT, PATCH, DELETE`. Headers `Authorization, Content-Type`. Exposed
`Location, X-Request-ID`. `allow_credentials=False`: the token travels in a header, not a cookie.

### Deleting an account (`services/me.delete_account`)

Order chosen so a failure part-way can be retried:

1. Refuse with `409 session_busy` if a session is `queued` or `processing`.
2. Abort any open multipart uploads; delete every object under `users/<id>/` (in batches of 1 000).
3. Delete the Supabase sign-in account (a `404` from Supabase counts as done).
4. In one transaction: delete the `users` row (everything else follows by `ON DELETE CASCADE`)
   and insert the tombstone.

If step 2 or 3 fails, nothing in the database has changed yet, and the token still works for a
retry.

---

## 6. The stub worker

The stub worker pretends to be the vision pipeline, so the whole app can be built and tested
before the pipeline exists. It is `api/src/tennis_api/stub_worker.py`, a function
`run_job(job: Job, storage, reports: ReportClient)`:

1. Reports each stage, `preparing` to `saving`, with a short pause (`STUB_STAGE_SECONDS`,
   default 1 s; 0 in tests). Like the real worker, it must report at least every 2 minutes
   (contract section 5); the short pauses already meet that.
2. Copies `original.*` to `playback.mp4` with a server-side copy (no download).
3. Writes small `ball.parquet` and `pose.parquet` files with exactly the columns, types, sort
   order and 10-second row groups the contract fixes: a ball arc around each fake contact, and a
   standing skeleton that sways.
4. Sends a `JobResult` with 12 made-up shots spread over the video's length, built from the same
   `ShotResult` model the real worker uses. It is seeded from the session id, so the same session
   gives the same shots. It includes every shot type, a few `close` calls, and a few
   low-confidence numbers, so the web app's "uncertain" styling gets exercised.
5. `STUB_FAIL_WITH=no_ball_found` (or any `FailureCode`) makes it fail instead, to test the
   failure screen and retry.

Where it runs:

- **Tests:** called directly, with `FakeStorage` and a `ReportClient` pointed at the app in memory.
- **Your Mac:** `QUEUE_BACKEND=local_stub` runs it as a background task in the API process
  (development only: on Cloud Run, work after the response isn't guaranteed CPU time).
- **Deployed:** `modal_stub.py` deploys it on Modal as `tennis-worker` / `process_job` on a CPU.

**Where the real worker plugs in.** The real worker is a separate Modal app (its own plan, in a
top-level `worker/` folder) that depends on `tennis_tracker` and `tennis_contract`. It deploys
under the **same app and function name**, `tennis-worker` / `process_job`, with a GPU and
`max_containers=GLOBAL_CAP`, and replaces the stub. The API doesn't change at all. The contract
tests in section 7 run against both, so the real worker can't send a shape the API refuses.

---

## 7. Tests

```
api/tests/
  conftest.py               Postgres, migrations, app, clients, tokens, fakes
  fakes.py                  FakeStorage (in-memory dict), FakeQueue, FakeProbe
  factories.py              make_user, make_session(status=...), make_job_result(...)
  unit/
    test_calibration_model.py   corners inside frame, convex, swapped pair → corners_invalid, as_court_order
    test_status.py              every (action, status) pair against the table in contract section 2
    test_uncertainty.py
    test_cursor.py              encode/decode; a tampered cursor → 422
    test_errors.py              each handler gives problem+json; 500 hides details
    test_auth.py                good token; expired; wrong aud/iss; alg none; HS256; unknown key id; anon role
  api/
    test_me.py  test_sessions.py  test_upload.py  test_calibration.py  test_processing.py
    test_worker_reports.py  test_shots.py  test_tracks.py  test_trends.py
    test_limits.py              each limit at, below and above its edge; month roll-over in UTC;
                                deleting a ready session keeps its minutes counted
    test_access.py              the two-account test
    test_delete_account.py
    test_end_to_end.py          create → upload → corners → process → stub worker → ready → shots → tracks → trends
    test_openapi.py             api/openapi.json is up to date; /internal is absent; every response field
                                required; ErrorCode and FailureCode in components.schemas
    test_examples.py            each api/examples/*.json validates against its Pydantic model
  adapters/
    test_video_probe.py         real ffprobe/ffmpeg on tiny clips made with ffmpeg's test pattern, incl. a 90° rotated one
    test_tracks_reader.py       real Parquet in a temp folder; window edges; only some row groups read
    test_r2.py                  @pytest.mark.r2, opt-in: a real multipart upload to a test bucket
```

**A real Postgres, not mocks**, because the bugs that matter here live in SQL. `pytest-postgresql`
starts a throwaway Postgres from a local install (`brew install postgresql@17`, no Docker) once
per run; `dbmate up` runs the real migrations into it; each test ends with one `TRUNCATE ... CASCADE`.

**Tokens.** A fixture makes an ES256 key pair; the JWKS client is overridden to return its public
key; `make_token(user_id)` signs tokens. So the real checking code runs in every test.

**The two-account access test** (`test_access.py`). Account A makes a session with shots,
corners and an open upload. For every endpoint that takes a session or shot id, account B gets
`404 not_found`, and A's data is unchanged afterwards. B's list and trends don't include A's
session. A meta-test walks `app.routes` and fails if a route with `{id}` is missing from the list,
so a new endpoint can't skip the check.

**State machine tests.** `test_status.py` checks every cell of the table. `test_processing.py`
adds: two `process` calls at once (one `queued`, the other unchanged); a second session while the
first is queued (`already_processing`); retry after failure (new job id, attempt 2); a fourth try
(`retry_limit_reached`); the 15-minute timeout (by moving `last_report_at` back); the 6-hour
`queued` timeout; a report with an old job id (`409 stale_job`); `complete` twice (no doubled shots); a key outside the prefix
(`422 key_outside_prefix`); enqueue failure (status restored).

**Coverage:** 80% of lines overall, measured with `pytest --cov`, not used as a gate per file.
The named tests above already cover the risky files.

**Commands:**

```bash
cd api
pip install -e contract -e ".[dev]" --only-binary :all:
pytest                         # everything except opt-in R2
pytest -m r2                   # real bucket, needs R2 test credentials
ruff check . && ruff format .
python -m tennis_api.export_openapi > openapi.json
```

---

## 8. Phases

Each phase ends with its tests passing and a page in `docs/built/`, ticked off in
`docs/to-build.md`. Phases 1–6 don't need the vision pipeline and can be built alongside it.
Phase 7 can start on stub data, but is only done once real shots exist. Each web phase in
`web-app-plan.md` section 7.3 names the API phase it needs, so the two can be built in step.

### Phase 0. Before any API code

- The ball test passes (the check in `to-build.md` section 1).
- `git init` the project.
- Accounts: Supabase project (sign-up off, Data API off), R2 bucket (CORS, lifecycle rule, an
  API key and a separate worker key), Google Cloud project with Cloud Run, Modal account with a
  monthly spending limit.
- **Done when:** the four accounts exist and their secrets are in a local `.env`, not in code.

### Phase 1. Skeleton and contract package (S)

- `api/contract` with every model from the contract, and its validators.
- `tennis_api` with `config`, `logging`, `errors`, `main`, `routers/health.py`; `Dockerfile`
  (`python:3.12-slim`, `ffmpeg`, a non-root user); `export_openapi`.
- Deploy to Cloud Run (`gcloud run deploy --source api`, built in Google's cloud, no Docker
  needed on the Mac).
- **Done when:** `GET /v1/health` answers on the Cloud Run address; an unknown path answers
  problem+json `404 not_found`; the web plan can run `gen:api` against `openapi.json`.

### Phase 2. Database, sign-in and Me (M)

- First migration (all tables in section 4); `db.py`; `auth.py`; `repos/users.py`;
  `services/me.py`, `services/limits.py` (usage is all zeros for now); `GET/PUT/DELETE /v1/me`.
- **Done when:** a token from a real Supabase invite gets `Me`; a forged, expired or anon token
  gets `401`; after `DELETE /v1/me`, the same token gets `401` and the Supabase user is gone.

### Phase 3. Sessions (S)

- Create (profile complete), list with cursor, get, patch, delete.
- **Done when:** paging 120 sessions 50 at a time returns each exactly once; the two-account test
  passes for these endpoints.

### Phase 4. Upload (L)

- `adapters/storage.py` (R2), `adapters/video_probe.py` (`probe` only), the five upload endpoints,
  `complete` with the size check and `ffprobe`; session delete also deletes files and aborts an
  open upload.
- A small script `api/scripts/upload_file.py` makes the five calls, to try a real upload before
  the web app exists.
- **Done when:** `IMG_1373.MOV` (and an iPhone HEVC video) uploads through the script, resumes
  after the script is stopped half-way, and the session shows the right length, frame rate and
  size; a renamed text file ends as `422 invalid_video` with the file deleted.

### Phase 5. Court corners and calibration frame (M)

- `PUT .../calibration` with the corner checks; `GET .../frame` with `ffmpeg`, returning the JPEG.
  The route uses `response_class=Response` and `responses={200: {'content': {'image/jpeg': {}}}}`,
  so OpenAPI shows a JPEG.
- **Done when:** corners tapped in the notebook for `IMG_1373.MOV` save and read back exactly; a
  swapped pair gives `422 corners_invalid`; the frame at 30 s of an HEVC video comes back as a JPEG
  the right way up.

### Phase 6. Processing, worker reports and the stub worker (L)

- `services/status.py`, `services/processing.py`, `adapters/queue.py` (all three versions),
  the three `/internal/jobs` endpoints, `queue_position`, the timeout sweep, `stub_worker.py`,
  `modal_stub.py`, `ReportClient`, `export_examples.py`.
- **Done when:** on the deployed stack, a session goes `uploaded → queued → processing → ready`
  with stub shots, progress visible in `GET /sessions/{id}` along the way; with `STUB_FAIL_WITH`,
  it fails, and retry works; with two people and a cap of 1, the second shows
  `queue_position = 1`; usage and limits in `GET /me` add up.

### Phase 7. Results: shots, corrections, tracks, trends (L)

- Shots: `GET .../shots` with filters; `PATCH /shots/{id}` with the correction row;
  `uncertainty.py`.
- Tracks: `adapters/tracks_reader.py`, `GET .../tracks`.
- Trends: `repos/trends.py` (one query), `services/trends.py`, `GET /v1/trends`.
- **Done when**, for shots: for one session processed by the real pipeline, the shot list matches
  the worker's output field for field; a fix shows `type_source: user` and writes exactly one
  correction row; the same fix again writes none; confirming the model's type writes one row.
- **Done when**, for tracks: for a real session, a 10-second window returns in under 1 s from a
  cold API, its ball points match the Parquet rows for that window, and the log shows only that
  window's row groups were read.
- **Done when**, for trends: with three real sessions, `speed_launch_kmh` gives one line per shot
  type, each value equals the average worked out by hand over that session's certain shots, and
  `n_shots` matches.

### Phase 8. Ready for other players (S)

- A GitHub Action runs every 3 days: `pg_dump`, saved as a GitHub Actions artifact kept for 30
  days. It is both backup and keep-alive (section 9); it needs no R2 key in GitHub.
- Cloud Run alert on 5xx errors; Modal spending limit checked.
- Send one real invite to someone else and watch the full flow.
- **Done when:** a restore of the latest dump into a local Postgres works; an invited person
  signs in, uploads and sees their shots, and can't see yours.

---

## 9. Risks

| Risk | How likely | What we do |
| --- | --- | --- |
| A job is lost between "queued" and Modal (API dies after commit, before `spawn`). The session stays `queued` and blocks that person. | Low | Enqueue-failure undo (section 5). For the crash case, the 6-hour `queued` timeout fails it, and the person retries. |
| Supabase free project pauses after a week unused, or data is lost (no downloadable backups on the free tier). | High / Low | `pg_dump` Action every 3 days (phase 8) is both keep-alive and backup. |
| GPU bill grows. | Medium | Per-person limits; Modal spending limit; `max_containers`; `retries=0` on the Modal function so a crash isn't re-run automatically. |
| `ffprobe` misreads iPhone videos (rotation, HEVC, variable frame rate). | Medium | Rotation handled and tested; `avg_frame_rate` used; HEVC and rotated test clips in `test_video_probe.py`; real iPhone file in phase 4's check. |
| A new endpoint forgets the owner check. | Medium | `user_id` is a required argument of every repo function; the route-walking meta-test. |
| Cold starts make the first request slow (1–3 s, or up to ~5 s with `pyarrow` and `modal` imported). | Medium | Import `modal` and `pyarrow` lazily inside their adapters. If still annoying, `min-instances=1` costs a few dollars a month. |
