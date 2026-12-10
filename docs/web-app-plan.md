# Plan: the web app

The web app is the part you see in the browser. It uploads a session video, lets you tap the
court corners, shows how processing is going, and then shows every shot. It does **no vision
work** and holds **no data of its own**. It only talks to the API (the FastAPI server) and to
file storage.

**Status:** plan only, waiting for your go-ahead. **Size:** large (8 phases after W0, section 7.3).

> **When to start:** after the ball test passes; see W0 in section 7.3.

---

## 1. What the app must do

Taken from the architecture plan, steps 1–6 of the user flow, for v1:

1. **Sign in, by invitation** from the Supabase dashboard (Supabase is the service that handles
   accounts and sign-in). No passwords: you sign in with a 6-digit code sent to your email.
   Each person sees only their own sessions.
2. **Fill in a short profile** on first sign-in: handedness and height.
3. **Upload a video** from the camera roll. A 1 GB file must survive a dropped connection.
4. **Tap the four court corners** on one frame of the video, chosen after the phone was set down.
5. **Show processing progress**: place in the queue, which stage is running, and when it fails.
6. **Review shots**: a list of shots you can filter by type and in/out. Tapping a shot plays its
   clip with the skeleton and ball trail drawn on top, and shows where it landed on a court map.
7. **Fix a wrong shot type** in one tap. The fix is saved as training data.
8. **Show trends** across sessions, such as speed per shot type over time.
9. **Install on a phone** like an app (a PWA: a website you can add to the home screen).
10. **Delete your account**, which deletes every video, clip and shot.
11. **See your limits**: monthly processing minutes left, and one video processing at a time.

Not in v1: sharing a session with a coach, recording in the browser, the AI coach chat.

---

## 2. Key decisions, and why

Types, named corners, seconds, errors, limits and access rules are fixed by the contract
(`docs/api-contract.md` sections 1–4); the web app follows it. The web app's own choices:

| Decision | Why |
| --- | --- |
| **The browser uploads straight to storage**, with *presigned URLs*: short-lived links the API signs, each allowed to upload one piece of one file. Upload is split into parts (S3 *multipart upload*) and handled by **Uppy** (`@uppy/aws-s3`). | Video never passes through the API. A failed part is retried alone. Uppy already handles parts, retries and resuming. |
| **Tap corners while the upload runs.** The frame is read from the local file in the browser. | You don't wait for a 1 GB upload before calibrating. |
| **Progress by polling** every 3 seconds while a session is `queued` or `processing` (TanStack Query's `refetchInterval`). | Processing takes minutes. Polling needs no extra server. |
| **All data fetching in the browser with TanStack Query** (a library that fetches, caches and refreshes server data). Pages are thin *server components* (rendered on the server, no JavaScript sent) that place one *client component* (runs in the browser) on the screen. | One way of fetching. TanStack Query caches, retries and does *optimistic updates* (show your change at once, undo it if the server refuses). |
| **Ball trail and skeleton come from the API**, one shot's time window as JSON. | Parquet stays private to Python. The browser downloads a few kB per shot. |
| **Overlay drawn with `requestVideoFrameCallback`**, a browser call that runs once per video frame shown, with that frame's exact time. | Drawing stays in step with the video. A timer would drift. |
| **Tooling:** TypeScript `strict`, Tailwind CSS, shadcn/ui, Biome, Vitest, Testing Library, Playwright, MSW. | Few tools, each standard. Biome replaces ESLint plus Prettier. |

---

## 3. Patterns to mirror

Follow `CLAUDE.md` Conventions (court metres, corner order, `(width, height)`),
`tests/test_court.py` (one behaviour per test) and `docs/README.md` (a page per finished piece).
Never copy a type from the contract by hand.

---

## 4. Where the code goes

### 4.1 Files, each with one job

```
web/
  package.json            scripts: dev, build, gen:api, check, test, e2e
  next.config.ts
  biome.json
  vitest.config.ts        jsdom (a fake browser page for tests), coverage (section 7.2)
  playwright.config.ts
  public/icons/           app icons for the home screen
  e2e/                    Playwright journeys (section 7.2)
    fixtures/court.mp4    10 s H.264 test video with known corner positions
  src/
    proxy.ts              runs before every page: refreshes the sign-in cookie, sends
                          signed-out visitors to /login (Next.js 16 name; was middleware.ts)

    app/                  pages only: each one places a feature component, nothing more
      layout.tsx          <html>, fonts, <Providers>                         server
      providers.tsx       QueryClientProvider, toasts                        client
      manifest.ts         PWA manifest (name, icons, colours, display: standalone)
      not-found.tsx       "Not found" page                                   server
      (public)/           pages that need no sign-in
        login/page.tsx            <LoginForm>: email, then the 6-digit code (4.3)
        auth/confirm/route.ts     checks the link in an invite email (4.3)
        filming-guide/page.tsx    <FilmingGuide>, plain HTML, no JavaScript
        privacy/page.tsx          static text
      (app)/              pages that need sign-in
        layout.tsx        checks the user on the server, else redirect('/login'); nav bar
        error.tsx         catches crashes in any page below: "Something broke", Retry
        page.tsx          redirect('/sessions')
        welcome/page.tsx          <ProfileForm firstTime>
        sessions/page.tsx         <SessionList>
        sessions/new/page.tsx     <NewSession>
        sessions/[id]/page.tsx    <SessionPage id>: shows setup, progress or review by status
        trends/page.tsx           <TrendsView>
        account/page.tsx          <AccountView>

    lib/                  shared by several features; no React components
      api/schema.d.ts     generated by gen:api; never edited
      api/client.ts       the one openapi-fetch client; adds the token; turns errors into ApiError
      api/errors.ts       ApiError class, toApiError(), shouldRetry()
      api/error-messages.ts  the two tables: error or failure code → message and action (5.4)
      api/query-keys.ts   the one query-key factory (section 5.3)
      api/query-client.ts makeQueryClient(): defaults, retry rule, sign-out on 401
      auth/browser.ts     Supabase client for the browser (one instance)
      auth/server.ts      Supabase client for server components and route.ts, using cookies
      auth/proxy.ts       updateSession(): used only by proxy.ts
      court.ts            court size and lines in metres; courtToSvg()
      video-geometry.ts   fitContain(), screenToVideo(), videoToScreen()
      format.ts           formatDuration(), formatMeasured(), formatDate()
      env.ts              reads the three NEXT_PUBLIC_ settings, fails loudly if one is missing

    features/             one folder per feature; tests sit next to the file they test
      auth/        email-code sign-in form; section 4.3, 6.1
      profile/     profile form, usage panel, useMe; section 6.1
      sessions/    sessions list, status badge, details form, SessionPage; section 6.4, 6.6
      upload/      file facts, pre-checks, Uppy, resume, wake lock; section 6.2
      calibration/ frame, scrubber, corner picker; section 6.3
      setup/       new session, upload and corners together, start processing; section 6.4
      processing/  stages, failure panel; section 6.5
      review/      shot list, player, overlay, court map, type fix; section 6.7
      trends/      chart and table; section 6.8
      account/     account view, delete account; section 6.9
      guide/       FilmingGuide (shared by the guide page and the new-session page); section 6.10

    components/ui/        shadcn/ui components (Button, Dialog, Progress, Toast…), generated
    mocks/                fake API for tests and for `npm run dev:mock`
      handlers.ts         typed handlers (section 7.1)
      browser.ts, node.ts MSW start-up for the browser and for Vitest
      examples/           example JSON copied from the API by gen:api (section 7.1)
    test/
      setup.ts            MSW server on, fails on any unhandled request
      render.tsx          renderWithProviders(): fresh QueryClient per test
```

**Rules:** pages in `app/` hold no logic. A feature may import from `lib/` and
`components/ui/`, and from another feature only through that feature's hooks (for example
`setup/` uses `upload/` and `calibration/`). No barrel `index.ts` files (files that only
re-export other files): import the file itself, so each page only loads what it uses. Each file
stays under about 200 lines.

### 4.2 Server and client components

Pages and layouts are server components (section 2) that only arrange things; Next.js 16 passes `params` as a promise, which the page awaits. `(app)/layout.tsx`
checks the sign-in cookie with `supabase.auth.getUser()` first, so a signed-out visitor never
sees a flash of the app. Everything in `features/` except `guide/` is a client component
(`"use client"`: runs in the browser), as is `providers.tsx`.

No server code fetches app data from the API. The server side only checks the sign-in cookie.

### 4.3 Sign-in, step by step

**Passwordless, with a code, not a link.** Signing in sends a 6-digit code to your email, which
you type into the app. A *magic link* (a sign-in link in the email) was rejected: on an iPhone,
the app added to the home screen keeps its own cookies, separate from Safari. A link opens in
Safari, so you'd be signed in there and still signed out in the app. A code is typed into the
app itself. No passwords also means no forgot-password or reset pages.

Supabase settings: public sign-up **off**; the "Magic Link" email template shows `{{ .Token }}`
(the 6-digit code) instead of a link; the invite email template points at
`/auth/confirm?token_hash={{ .TokenHash }}&type=invite`; a custom email sender (SMTP, see the
risks in section 8), because every sign-in now sends an email.

1. **Invite.** You invite a player from the Supabase dashboard. They get an email.
2. **Accept.** The link opens `auth/confirm/route.ts`. It calls
   `supabase.auth.verifyOtp({ type: 'invite', token_hash })`, which signs them in and sets the
   cookie, then → `/welcome`. A used or expired link → `/login?error=link_expired` ("This link
   has expired. Sign in with your email instead."). That works, because the invite already made
   the account.
3. **Profile.** `ProfileForm firstTime` saves name, handedness, height (and optional level,
   goals) with `PUT /v1/me`. Then → `/sessions`. The first API call also creates the user row.
4. **Later visits.** `/login` asks for your email and calls
   `supabase.auth.signInWithOtp({ email, options: { shouldCreateUser: false } })`.
   `shouldCreateUser: false` is what keeps sign-in invite-only: an email with no account gets no
   code. The form then asks for the code and calls
   `supabase.auth.verifyOtp({ email, token, type: 'email' })`. Then `/welcome` if
   `me.profile.complete` is false, else the page in `?next=` or `/sessions`. The sign-in lasts
   until you sign out (Supabase refreshes it by itself), so the code is needed rarely: on a new
   device or after signing out.
5. **Wrong or old code.** "That code is wrong or has expired." with a "Send a new code" button,
   which is disabled for 60 seconds after each send (Supabase refuses faster resends anyway).
   An email with no account gets the same "check your email" screen as one with an account, so
   the form never reveals who has been invited.
6. **Every page load.** `proxy.ts` calls `updateSession()`, which refreshes an expiring cookie and
   redirects to `/login?next=<path>` when there is no user, except under `(public)`.
7. **Every API call.** `lib/api/client.ts` has one openapi-fetch *middleware* (a function run
   on every request). It reads the current token with `supabase.auth.getSession()` and sets
   `Authorization: Bearer <token>`. Supabase's browser client refreshes the token by itself.
8. **A 401 from the API** (token expired or account deleted). `makeQueryClient()` handles it once
   for all queries and mutations: sign out locally, clear the cache, go to `/login?next=`.

Only three settings reach the browser: `NEXT_PUBLIC_SUPABASE_URL`,
`NEXT_PUBLIC_SUPABASE_ANON_KEY` (Supabase's public key, safe to expose: it grants nothing
without a sign-in) and `NEXT_PUBLIC_API_URL`. No secret lives in the web app.

---

## 5. Talking to the API

### 5.1 The contract

`docs/api-contract.md` is the source of truth for every endpoint, field, status and error code.
This plan doesn't repeat them. `npm run gen:api` turns the API's OpenAPI file into
`lib/api/schema.d.ts`; every request and response type comes from there.

### 5.2 Shot filters

**Shot filters are applied in the browser.** The shots list is fetched once, whole (at most
about 60 kB), and `filter-shots.ts` picks the matching ones. Switching a filter then costs no
request, and the shot-type fix updates one cache entry instead of one per filter. The API's
`type` and `in_out` query parameters stay unused in v1.

### 5.3 Query keys and cache rules

A **query key** is the name TanStack Query files a piece of server data under. All keys come from
one factory, `lib/api/query-keys.ts`, so a typo can't make two names for the same data:

```ts
export const qk = {
  me: () => ['me'] as const,
  sessions: () => ['sessions'] as const,                          // prefix for all below
  sessionList: () => ['sessions', 'list'] as const,
  session: (id: string) => ['sessions', id] as const,
  frame: (id: string, timeS: number) => ['sessions', id, 'frame', timeS] as const,
  shots: (id: string) => ['sessions', id, 'shots'] as const,
  tracks: (id: string, startS: number, endS: number) =>
    ['sessions', id, 'tracks', startS, endS] as const,
  trends: (p: TrendParams) => ['trends', p] as const,
}
```

| Key | Hook | Kept fresh for (`staleTime`) | Notes |
| --- | --- | --- | --- |
| `me` | `useMe` | 60 s | Refetched on focus. |
| `sessionList` | `useSessions` (`useInfiniteQuery`, cursor paging, a "Load more" button) | 30 s | Polls every 3 s only while any row on screen is `queued` or `processing`. |
| `session(id)` | `useSession` | 0 | Polls by `pollInterval()` (below). Refetched on focus, which also renews its 1-hour links. |
| `frame(id, t)` | `useCalibrationFrame` | forever, dropped 5 min after last use | Only for videos the browser can't decode. `t` is whole seconds. A frame never changes, so each one is fetched once. |
| `shots(id)` | `useShots` | forever | Only your own type fix changes them, and that updates the cache itself. |
| `tracks(id, s, e)` | `useTracks` | forever, dropped 5 min after last use | Tracks never change once `ready`. |
| `trends(p)` | `useTrend` | 5 min | |

**Polling stop rule** (`features/sessions/status.ts`):
`pollInterval(status) = status is 'queued' or 'processing' ? 3000 : false`. Polling also pauses
while the tab is hidden (TanStack Query's default). When a poll sees a session leave
`queued`/`processing`, `useSession` invalidates `me` (minutes used) and `sessionList`. The check
is the pure function `justFinished(previous, next)`, run inside the query function, so no extra
effect is needed.

**After each change** (a *mutation*), the cache is updated so no screen shows old data:

| Mutation | Cache change |
| --- | --- |
| `PUT /me` | Put the returned `Me` in `me`. |
| `DELETE /me` | Clear the whole cache, sign out, go to `/login`. |
| `POST /sessions` | Put the returned session in `session(id)`; invalidate `sessionList`. |
| `PATCH /sessions/{id}` | Put the returned session in `session(id)`; invalidate `sessionList`. |
| `DELETE /sessions/{id}` | Remove every key under `session(id)`; invalidate `sessionList`, `me`, `trends`. |
| `POST …/upload/complete` | Put the returned session in `session(id)`; invalidate `sessionList`. |
| `PUT …/calibration` | Set `session(id).calibration` to the returned value. |
| `POST …/process` | Put the returned session in `session(id)` (polling starts); invalidate `me`, `sessionList`. |
| `PATCH /shots/{id}` | **Optimistic**: cancel any `shots(id)` fetch, keep a copy, set the shot's type to the new value with `confidence` 1, `uncertain` false, `type_source` `user`. On error: put the copy back and show the error. On success: replace the shot with the server's. Then invalidate `trends`. |

**Retry rule** (`shouldRetry` in `lib/api/errors.ts`): applies to queries only. Retry up to 2
times only for network failures and `5xx`. Never retry a `4xx`: the same request will be
refused again. Mutations are never retried automatically.

**No double create.** The Create button is disabled while `POST /sessions` runs.

### 5.4 Errors: two tables, one file

`lib/api/client.ts` turns every failed response into an `ApiError` carrying the `Problem`
body. A failed connection becomes an `ApiError` with the web-only code `network`.
`lib/api/error-messages.ts` holds the two tables below: `errorMessages:
Record<ErrorCode | 'network', …>` and `failureMessages: Record<FailureCode, …>`, each checked with
`satisfies` (a TypeScript check that the table has an entry for every code). Two tables, because
`internal` is in both lists with different messages. `messageFor({ kind: 'error' | 'failure',
code })` reads the right one. So a code the API adds fails `npm run check` until it has a
message. The API's `detail` sentence (which carries numbers, such as minutes left) is shown
under the headline. Form-field errors (`validation_failed`) go next to the field named in
`errors[].field`.

| Error code | Headline shown | What the app offers |
| --- | --- | --- |
| `network` | You're offline or the server didn't answer. | Retry button. |
| `unauthenticated` | Please sign in again. | Goes to `/login?next=`. |
| `not_found` | This session doesn't exist. | Link to your sessions. |
| `internal` | Something went wrong on our side. | Retry button. |
| `validation_failed` | Please check the marked fields. | Errors shown on the fields. |
| `monthly_minutes_exceeded` | You've used this month's processing minutes. | Shows the reset date from `me.usage.resets_at`. |
| `profile_incomplete` | Add your handedness and height first. | Link to `/welcome`. |
| `session_busy` | This can't be done while a video is processing. | Link to the processing session. |
| `session_locked` | This session can't be changed any more. | Refetch the session. |
| `stale_upload` | The upload was replaced or cancelled. | Pick the file again. |
| `video_not_uploaded` | The video hasn't finished uploading. | Wait for upload. |
| `calibration_missing` | Tap the four court corners first. | Scroll to the corner picker. |
| `calibration_frame_mismatch` | The corners were tapped on a frame of a different size. | Tap the corners again. |
| `corners_invalid` | Those corners don't make a court shape. Check none are swapped. | Keep the points, highlight them. |
| `already_processing` | Another of your videos is processing. One at a time. | Link to it (`me.usage.active_session_id`). |
| `already_processed` | This session is already analysed. | Refetch; shows the review. |
| `retry_limit_reached` | This video has been tried the most times allowed. | Shows the API's `detail` (which has the number); suggest a new recording; delete button. |
| `session_not_ready` | Shots appear when processing is done. | Refetch the session. |
| `file_too_large` | This file is bigger than the limit. | Shows the limit. |
| `unsupported_file_type` | Only MP4 and MOV videos work. | Pick another file. |
| `video_too_long` | This video is longer than the limit. | Shows the limit; suggests trimming in the Photos app. |
| `invalid_video` | This file isn't a video we can read. | Pick another file. |
| `window_too_long` | (Should not happen: a bug.) | Logged; generic message. |

| Failure code | Headline shown | What the app offers |
| --- | --- | --- |
| `video_unreadable` | We couldn't read this video. | Delete; record again. |
| `court_not_found` | The corners don't fit the court in the video. | Tap the corners again, then Retry. |
| `no_player_found` | We couldn't find you in the video. | Link to the filming guide; Retry. |
| `no_ball_found` | We couldn't find the ball. | Link to the filming guide (light, frame rate); Retry. |
| `worker_timeout` | Processing stopped unexpectedly. | Retry. |
| `internal` | Something went wrong while analysing. | Retry. |

Failure messages come from `session.failure`; their text is `failure.message`, the action from
the table. Retry is hidden once `attempt` reaches `me.limits.max_attempts`.

---

## 6. Features in detail

Every data view shows three states besides success: **loading** (a grey placeholder the size of
the content, so nothing jumps), **error** (the message from 5.4 with its action) and **empty**
(one sentence saying what to do next).

### 6.1 Sign-in and profile (`features/auth`, `features/profile`)

- **Forms:** shadcn `Form` fields with labels; errors linked to their field
  (`aria-describedby`) and announced. Supabase errors get plain wording (4.3, step 5). The code
  field uses `inputMode="numeric"` and `autoComplete="one-time-code"`, so phones offer the code
  from the email above the keyboard.
- **ProfileForm**: height is a number field in cm, with the contract's limits shown as hints.
- **UsagePanel** (account and new-session pages): minutes left as a bar and a number
  ("42 of 120 minutes left, resets 1 January"), and the processing session if there is one. The
  nav bar shows minutes left as text.
- Empty: none. Error: the `me` error blocks the app with a Retry, since nothing works without it.

### 6.2 Upload (`features/upload`)

**What it does:** reads the file's facts, checks them against your limits, then sends it to
storage in parts while you tap corners.

**Reading the file's facts** (`video-facts.ts`): `mp4box.js` (a library that reads an MP4 or
MOV file's header without decoding the video) gives length, frame rate, width and height after
rotation, and codec (the compression format, such as H.264 or HEVC). It reads only the header,
so a 1 GB file takes well under a second. Loaded only on the new-session page.

**Checks before anything is sent** (`precheck.ts`, `checkFile(facts, file, me)`), all shown at
once as a checklist (`FileChecks`):

| Check | Result |
| --- | --- |
| MP4 or MOV (from the type, or the `.mov`/`.mp4` ending when the phone sends no type) | Block |
| Size ≤ `limits.max_file_bytes` | Block |
| Length ≤ `limits.max_video_s` | Block |
| Length in minutes ≤ `usage.minutes_left` | Block, with the reset date |
| Frame rate below 60 | Warn: "Ball tracking works best at 60 fps." |
| `profile.complete` | Block, link to `/welcome` |
| `usage.active_session_id` set | Inform: "You can upload and tap corners now. Press Start processing once your other video is done." |

The API checks all of these again. The browser check only saves a wasted upload.

**Uppy, mapped one to one onto the contract** (`s3-adapter.ts`). Uppy's `AwsS3` plugin, with
`shouldUseMultipart: true`, takes five functions. Each calls one endpoint through the typed
client:

| Uppy option | Endpoint | Mapping |
| --- | --- | --- |
| `createMultipartUpload(file)` | `POST /sessions/{id}/upload` | Sends `filename`, `content_type`, `size_bytes`, `duration_s` (from `video-facts`). When the phone gives no type, `content_type` is `video/quicktime` or `video/mp4`, from the file's ending. Returns `{ uploadId: upload_id, key: sessionId }`. Uppy needs a `key`; the real storage key stays on the server. |
| `signPart(file, { uploadId, partNumber })` | `POST …/upload/part` | `{ upload_id, part_number: partNumber }` → `{ url }`. |
| `listParts(file, { uploadId })` | `GET …/upload/parts?upload_id=` | `items` → `{ PartNumber, Size, ETag }`. |
| `completeMultipartUpload(file, { uploadId, parts })` | `POST …/upload/complete` | `parts` → `[{ part_number, etag }]`. Puts the returned session in the cache. |
| `abortMultipartUpload(file, { uploadId })` | `DELETE …/upload?upload_id=` | Called by the Cancel button. |

Part size: Uppy's default (equal parts, at least 5 MiB). Don't set `getChunkSize`.
`limit: 4` (four parts at once) keeps a phone's connection busy without choking it.

**`useUppyUpload(sessionId, file)`** creates one Uppy instance (lazily, in `useState`), destroys
it on unmount, and returns `{ progress, bytesSent, state: 'idle'|'uploading'|'paused'|'done'|'error', error, pause, resume, cancel }`.

**Resume.** A dropped connection is Uppy's job (it retries each part). After a reload, the person
picks the file again: `resume-store.ts` keeps `{ sessionId, uploadId, name, size, lastModified }`
in `localStorage` while an upload runs. A matching file gets the saved `uploadId` in Uppy's file
state (`s3Multipart`), so Uppy calls `listParts` and sends only the missing parts.

**Keeping the phone awake** (`useWakeLock(active)`): a screen Wake Lock (a browser feature that
stops the screen sleeping) while uploading; without one, "Keep this screen open until it finishes."

**UploadProgress** shows percent, megabytes sent, time left, and Pause, Resume, Cancel. Progress
is announced to screen readers at 10 % steps only, not on every byte.

### 6.3 Court corners (`features/calibration`)

**What it does:** shows one still frame and lets you place the four singles-court corners on it,
in the video's own pixels.

**Getting the frame** (`useCalibrationFrame(file | sessionId, timeS)`), returns
`{ url, widthPx, heightPx, timeS }` whichever path is used, so `CornerPicker` takes any image:

1. *Local file* (normal case): a hidden `<video>` plays the local file from an object URL, seeks
   to `timeS`, draws the frame onto a canvas, and turns it into an image URL. Width and height
   come from the decoded frame (`videoWidth`, `videoHeight`), which already applies the phone's
   rotation.
2. *Browser can't decode it* (often iPhone HEVC on Android Chrome or desktop): detected when
   `canPlayType` with the codec from `video-facts` says no, or when no frame arrives within 5 s.
   The picker then says "Your browser can't show this video. The frame will appear when the
   upload finishes." When the session is `uploaded`, it fetches `GET …/frame?time_s=` with the
   typed client (`parseAs: 'blob'`) and makes an object URL from the JPEG. Its size comes from
   `session.video`. On this path the slider moves in whole seconds, as the API rounds to them.

**Choosing the moment** (`FrameScrubber`): a slider over the video's length. It starts at
`defaultFrameTime(durationS) = min(30, durationS / 2)` seconds (in `IMG_1373.MOV` the camera
settles after about 30 s), with the hint "Pick a moment after the phone was set down." On the
server path, the frame is fetched when the slider is released, not while dragging.

**Placing corners** (`CornerPicker`, `CornerHandle`, `Loupe`):
- A prompt names the next corner, with a small court sketch highlighting it: "Tap the near-left
  corner (the one closest to you, on your left)." Order: near-left, near-right, far-right,
  far-left (`corners.ts`, `nextCorner()`).
- Each placed corner becomes a draggable handle with its name. Dragging shows a **loupe** (a
  magnified circle above the finger), because the finger hides the exact point.
- Tap and drag use pointer events. Positions are converted with
  `screenToVideo(point, frameSize, shownBox)` from `lib/video-geometry.ts`, which allows for the
  image being scaled and letterboxed (grey bars when its shape differs from the box).
- **State:** `corners: Partial<Corners>` in video pixels, plus the frame (url, size, time). Kept
  in `SessionSetup`, so it survives switching between upload and corner views on a phone.
- **Save** (`useSaveCalibration`): `PUT …/calibration` with `frame_time_s`, `frame_width_px`,
  `frame_height_px` and the four named corners. The convex-shape check is not repeated in the
  browser; the API answers `corners_invalid` at once, and the points stay on screen to adjust.
- Error: `session_locked` (already queued) → refetch the session.

### 6.4 New session and setup (`features/setup`, `features/sessions`)

- **`NewSession`** (page `/sessions/new`): first a short link to the filming guide, `UsagePanel`,
  and `FilePicker` (the file's checks run here). Then `SessionDetailsForm` (date played, type,
  surface, notes; date defaults to the file's date). Submit → `POST /sessions`. Then shows
  `SessionSetup` for the new session and updates the address to `/sessions/<id>` with
  `history.replaceState`, so a reload lands on the right session.
- **`SessionSetup`** shows upload progress and the corner picker together.
- **Starting processing:** `readyToProcess(session, uploadDone, cornersSaved)` is checked in the
  success handler of both the upload and the corner save. Whichever finishes second calls
  `POST …/process` (`useStartProcessing`). The person sees "Queued" and the page turns into the
  progress view. `already_processing` shows its message with a link; the session waits as
  `uploaded` and a "Start processing" button appears.
- **`SessionPage`** (page `/sessions/[id]`) picks the view from `session.status`:
  `created`/`uploading`/`uploaded` → `SessionSetup` (pick the same file again to resume);
  `queued`/`processing`/`failed` → `ProcessingStatus`; `ready` → `ShotReview`. A header shows
  the date, type and surface with Edit (`PATCH`) and Delete (confirm dialog; refused with
  `session_busy` while processing).

### 6.5 Processing status (`features/processing`)

- **Queued:** "Waiting for a free GPU. 2 videos ahead of yours." (`queue_position`).
- **Processing:** `StageList` lists the seven stages in plain words. `stages.ts` takes their
  order from the generated `stageValues` array and holds only the labels (`ball` →
  "Finding the ball", `shot_types` → "Naming each shot"…). It ticks the done ones, marks the
  current one, and shows one progress bar for the whole job. The current stage is in an
  `aria-live="polite"` region, so a screen reader hears each change once.
- **Failed:** `FailurePanel` shows the failure headline and action from 5.4, and Retry (which
  calls `POST …/process`) while `attempt < max_attempts`. For `court_not_found` it shows the
  corner picker first.
- **Ready:** the page swaps to shot review by itself.

### 6.6 Sessions list (`features/sessions`)

- One row per session: date played, type, length, status badge, shot count. Each row is a link.
- `StatusBadge` shows the status as a word and an icon, never by colour alone.
- Empty: "No sessions yet. Read the filming guide, then add your first video." with both links.
- Paging: "Load more" button while `next_cursor` is not null.

### 6.7 Shot review (`features/review`)

**What it does:** list of shots, a player for the selected one with the overlay, its numbers,
and a court map.

- **`useShotFilters`** keeps the filters (type, in/out/close, "uncertain hidden") and the
  selected shot in the address (`?type=forehand&in_out=close&shot=<id>`), so a view can be
  bookmarked and Back works. Invalid values in the address are ignored, not crashed on.
- **`ShotList`** shows `filterShots(shots, filters)`. Each row: number, time, type, launch speed,
  in/out. Rows are buttons in a list; Arrow Up/Down move between them, Enter plays. Long lists use
  CSS `content-visibility: auto` (the browser skips drawing rows off screen); no virtual-list
  library. Empty after filtering: "No shots match these filters." with Clear filters.
- **`MetricValue`** shows any `{value, confidence, uncertain}`: the value with its unit, or "—"
  when `value` is null. When `uncertain` is true, the value is greyed **and** labelled
  "uncertain" in text. `in_out` `close` shows "Close call" in words. Confidence is in the
  tooltip and the screen reader text.
- **`ShotPlayer`**: one `<video>` element for the whole session's playback copy
  (`session.video.playback_url`), `playsInline`, `preload="metadata"`, `muted` by default.
  Selecting a shot seeks to `clip.start_s` and plays; `clip.ts` pauses or loops at `clip.end_s`.
  Buttons: play/pause, replay, previous/next shot, slow motion (0.25×). If the link has expired,
  the session is refetched and the new link set at the same `currentTime`.
- **`OverlayCanvas`**: a `<canvas>` exactly over the video. `useTracks` fetches the selected
  shot's window (`clip.start_s` to `clip.end_s`). On each frame shown,
  `requestVideoFrameCallback` gives `mediaTime`; `overlay.ts` picks:
  - `trailAt(ball, t, fps)`: ball points from `t − 0.5 s` to `t`, split into pieces wherever
    two points are more than 1.5 frames apart (the ball was not found there);
  - `poseAt(pose, t, fps)`: the pose frame nearest `t`, or nothing if none within one frame;
  then draws them, converting video pixels with `videoToScreen()` (against
  `session.video.width_px`, `height_px`, not the playback copy's size). Browsers without
  `requestVideoFrameCallback` fall back to `requestAnimationFrame` with `currentTime`. A "Show overlay" switch hides it. Loading tracks
  never blocks playback; a tracks error shows "Overlay unavailable" on the player.
- **`CourtDiagram`**: an SVG whose drawing units are metres (`viewBox` in metres), so
  `courtToSvg({x_m, y_m})` only flips y (your baseline at the bottom). Shows the singles court
  lines, the selected shot's contact point (`player_xy_m`) and landing point (`landing_xy_m`),
  and a line between them. In, out and close are drawn as **different shapes** (filled dot,
  cross, ring) with a text label, plus colour. Uncertain points have a dashed outline. Missing
  values are left out, with "Landing point not measured" in text.
- **`ShotTypeMenu`**: one button with the current type opens the five types (shadcn
  `DropdownMenu`, keyboard and screen-reader ready). Choosing one calls `useFixShotType`
  (optimistic, 5.3). Choosing the type the model already gave confirms it (the API sets
  confidence 1 and saves it as training data). A small "You corrected this" tag shows when
  `type_source` is `user`, after a confirm too (labelling it "Confirmed" when the type didn't
  change is optional). On error the old type returns and a toast explains why.
- **State:** filters and selected shot (address); playing, overlay on/off (local). Everything
  else is server data.

### 6.8 Trends (`features/trends`)

- `MetricPicker` (launch speed, average speed, racket speed, % in, % deep, shot count, distance
  covered) and an optional date range, kept in the address. `useTrend` fetches `GET /trends`.
- `TrendChart` (Recharts, loaded only on this page): one line per shot type, x = date played,
  unit from `series.unit`. `chartRows(series)` turns lines into one row per date. Points resting
  on few shots (`n_shots` under 5, a display choice kept in `chart-rows.ts`) are drawn hollow.
  Lines are told apart by **dash pattern and label**, not colour alone.
- `TrendTable`: the same numbers as a table, under a "Show as table" switch. It is the
  accessible version of the chart.
- Empty: "Trends appear once two sessions are analysed."

### 6.9 Account (`features/account`)

- Profile form (same `ProfileForm`), `UsagePanel`, sign out, link to the privacy page.
- **Delete account** (`DeleteAccountDialog`): explains what is deleted, asks you to type
  "delete", then `DELETE /me`. `session_busy` → "Wait for your video to finish processing." On
  success: cache cleared, signed out, `/login?deleted=1` ("Your account and videos are deleted.").

### 6.10 Filming guide and PWA (`features/guide`, `app/manifest.ts`)

- **Filming guide**: a server-rendered page from the architecture plan's filming guidelines:
  behind your baseline and centred, as high as you can, all four singles corners and both
  baselines in frame, 60 fps or more, steady, good light, check the phone is set down before you
  start. Two pictures: a good and a bad framing.
- **PWA**: `manifest.ts` (name, short name, icons 192/512 px and a maskable one, theme colour,
  `display: "standalone"`, `start_url: "/sessions"`). No offline mode and no service worker
  (a background script that caches pages) in v1: the app needs the network anyway. Add a minimal
  one only if Android won't offer to install without it.

### 6.11 Pure functions with unit tests

These are where a mistake gives wrong numbers while the screen looks fine. Each has its own
`*.test.ts` next to it.

| Function | File | Checks |
| --- | --- | --- |
| `fitContain(frame, box)` | `lib/video-geometry.ts` | Shown size and offset for wide, tall and equal shapes. |
| `screenToVideo(point, frame, box)` | `lib/video-geometry.ts` | Tap at centre, corners, in a letterbox bar (rejected); a 1920×1080 frame shown at 480×270. |
| `videoToScreen(point, frame, box)` | `lib/video-geometry.ts` | Exact inverse of `screenToVideo` (round trip). |
| `courtToSvg(point)` | `lib/court.ts` | Near-left → bottom left; far-right → top right; net at the middle. |
| `trailAt(ball, t, fps)` | `features/review/overlay.ts` | Window bounds; breaks at gaps; empty before the first point. |
| `poseAt(pose, t, fps)` | `features/review/overlay.ts` | Nearest frame; nothing when the gap is over one frame; binary search on a 600-frame list. |
| `clipAction(t, clip, loop)` | `features/review/clip.ts` | Keep playing, pause or jump back at `end_s`. |
| `filterShots(shots, filters)` | `features/review/filter-shots.ts` | Type, in/out, close, hide uncertain; no filters returns all. |
| `parseFilters(searchParams)` | `features/review/filter-shots.ts` | Ignores unknown values. |
| `pollInterval(status)`, `justFinished(prev, next)` | `features/sessions/status.ts` | Every status (the test loops over the generated `sessionStatusValues`). |
| `readyToProcess(…)` | `features/setup/ready-to-process.ts` | Only when uploaded and corners saved and not yet queued. |
| `checkFile(facts, file, me)` | `features/upload/precheck.ts` | Each block and warn row of 6.2, at and just over each limit. |
| `rotatedSize(width, height, matrix)` | `features/upload/video-facts.ts` | 0°, 90°, 180°, 270° phone videos. |
| `matchesResume(record, file)` | `features/upload/resume-store.ts` | Same file; different size; different session. |
| `nextCorner(corners)` | `features/calibration/corners.ts` | Order of prompts; null when all four are placed. |
| `defaultFrameTime(durationS)` | `features/calibration/frame-time.ts` | Short and long videos. |
| `chartRows(series)` | `features/trends/chart-rows.ts` | Several lines with different dates; null values. |
| `shouldRetry(count, error)` | `lib/api/errors.ts` | Network and 5xx yes, 4xx no, stops after 2. |
| `messageFor({ kind, code })` | `lib/api/error-messages.ts` | Every code has a headline (loops over the generated `errorCodeValues` against `errorMessages`, and `failureCodeValues` against `failureMessages`). |
| `formatMeasured(m, unit)` | `lib/format.ts` | Value, null, uncertain. |

### 6.12 Accessibility

The aim is WCAG 2.2 AA (the usual web accessibility standard).

- **Tap targets** at least 44 × 44 px, including corner handles (small dot, 44 px touch area).
- **Corners by keyboard:** each `CornerHandle` is a focusable button named "Near-left corner, x
  412, y 980"; arrow keys move it 1 video pixel, Shift+Arrow 10; Enter places an unplaced corner
  at the centre.
- **Never colour alone:** in/out/close by shape and word; uncertain by grey **and** the word.
- Shadcn/Radix defaults for focus and dialogs; one polite live region; reduced motion respected;
  `vitest-axe` (an automatic accessibility checker) in component tests.

### 6.13 Performance

- **Only what each page needs.** Recharts loads only on `/trends` and `mp4box.js` and Uppy only on
  new-session and setup screens, through `next/dynamic` (a split into separate files loaded on
  demand). The player and overlay load only when a session is `ready`. Target: under 150 kB of
  compressed JavaScript for the sessions list.
- Check with Lighthouse on a phone profile at the end of phases W1 and W7.

---

## 7. Tests and phases

### 7.1 The fake API

- **Typed handlers.** `mocks/handlers.ts` uses `openapi-msw`, a small wrapper around MSW (Mock
  Service Worker: a library that answers the app's network requests in tests) typed from
  `schema.d.ts`. A handler whose path, status or body doesn't match the contract fails the type
  check.
- **One set of examples.** The example JSON lives with the API (`api/examples/*.json`, checked
  there against the Pydantic models); `gen:api` copies it into `web/src/mocks/examples/`
  (git-ignored). Tests only tweak it (`{ ...example, status: 'failed' }`).
- The fake storage `PUT` answers with an `ETag` header, so Uppy's last step is exercised.
- `npm run dev:mock` runs the app against the fake API in the browser, for building screens.

### 7.2 Tests and checks

```bash
cd web
npm run gen:api     # openapi-typescript --enum-values, plus copy the examples; a type error means the contract changed
npm run check       # tsc --noEmit && biome check && vitest run --coverage
npm run e2e         # Playwright journeys against the fake API
npm run e2e:stack   # journeys against the real local API and a real storage bucket
```

- **`gen:api`** runs `openapi-typescript --enum-values`. Besides the types, that emits runtime
  arrays such as `sessionStatusValues`, `stageValues` and `errorCodeValues`. Types vanish when the
  code runs; these arrays don't, so tests can loop over every value. Check the generated array
  names in W1 and use those.
- **Unit tests (Vitest)** for every function in 6.11.
- **Component tests (Testing Library)**, which act as a person would (find by role and label,
  click with `userEvent`), with MSW answering. One per interactive component, at least:
  corner placing by pointer and by keyboard; upload pre-checks blocking each limit; shot-type fix
  including the undo when the API refuses; processing view moving from queued to ready and
  stopping its polling; each error code showing its headline; delete-account confirmation.
- **Hook tests** (`renderHook`) for `useSession` polling and `useFixShotType`.
- **End-to-end journeys (Playwright)**, against the fake API, on a phone-sized screen and a
  desktop one:
  1. accept an invite, fill in the profile, see an empty sessions list; sign out, sign in again
     with an email code;
  2. new session: pick `e2e/fixtures/court.mp4`, place four corners, upload, see "Queued";
  3. progress: queued → processing (stages) → ready, then polling stops;
  4. review: filter, play a shot with the overlay, fix its type, reload, the fix is still there;
  5. delete the account.
- **Full-stack journeys** (`e2e:stack`), against the real local API and a real bucket. From W3:
  journey 2a, upload only (pick the file, upload, session is `uploaded`). This proves the `ETag`
  CORS setting and the upload adapter on real storage. From W5: journeys 2 and 3 in full, with
  the stub worker. Each phase runs the ones that exist by then.
- **Access tests** (two accounts, "not found" for the other's things) belong to the API plan and
  run against the real API.
- **Coverage:** 80 % of lines overall, measured, not used as a gate per file.

### 7.3 Phases

Each phase ends with something you can use, its checks passing, and a page in `docs/built/`.
Each phase's **Needs** line names the API phases (`api-plan.md` section 8) it waits for, so the
web and the API are built in step rather than the web waiting for the whole API.

**W0. Before any web code.** The ball test passes (the check in `to-build.md` section 1);
`git init`; Supabase project set up as in 4.3.

**W1. Skeleton, sign-in and profile. Size: M.** Needs: API phases 1–2.
`web/` set up (Next.js, strict TypeScript, Tailwind, shadcn/ui, Biome, Vitest, MSW,
Playwright); `gen:api`; `lib/`. Builds sections 4.3, 5 and 6.1.
**Done when:** an invited person fills in the profile and sees an empty sessions page; signs in
again with an email code from the home-screen app on a phone; an email with no invite gets no
code; a signed-out visitor to any app page lands on `/login`; an expired token sends you back to
sign-in; `npm run check` and journey 1 pass.

**W2. Sessions list, new-session form, limits. Size: S.** Needs: API phase 3 (sessions).
Builds section 6.6, `UsagePanel` (6.1), and the details form and `SessionPage` header (6.4).
**Done when:** a session can be created, edited and deleted; a double tap on Create makes one
session (button disabled); paging works with 60 fake sessions.

**W3. Upload. Size: L.** Needs: API phase 4 (upload), and the bucket CORS rules
(`api-plan.md` section 5).
Builds section 6.2.
**Done when:** a 1 GB file uploads from your phone over a patchy connection (turn Wi-Fi off and
on mid-way); reloading the page and picking the same file sends only the missing parts; a file
over each limit is refused before any byte is sent; `e2e:stack` journey 2a passes.

**W4. Court corners. Size: L.** Needs: API phase 5 (calibration).
Builds section 6.3, plus `SessionSetup` and `readyToProcess` from 6.4.
**Done when:** corners tapped on `IMG_1373.MOV`'s frame at 30 s (or a new video with all four
corners in frame) match the corners measured by hand in the notebook within 3 video pixels, on a
phone and on a laptop; an HEVC iPhone video on Chrome for Android uses the server frame;
journey 2 passes.

**W5. Processing status. Size: S.** Needs: API phase 6 (processing and the stub worker).
Builds section 6.5, plus `useStartProcessing` from 6.4.
**Done when:** with the real API and the stub worker, a session moves through queue and stages
by itself and polling stops at `ready`; a forced failure shows its message and Retry works;
`e2e:stack` passes. **The whole pipeline-independent app now works end to end.**

**W6. Account, filming guide, privacy, install. Size: M.** Needs: API phase 2 (`DELETE /me`);
phase 4 for the storage check.
Builds sections 6.9 and 6.10, and the privacy page.
**Done when:** the app installs on your phone and opens full screen; deleting a test account
removes its files from storage and its rows (checked in the Supabase dashboard); journey 5
passes.

**W7. Shot review. Size: L.** Needs: API phase 7 (results endpoints). Built against the stub
worker's shots; finished on a real one.
Builds section 6.7.
**Done when:** on one real processed session, the drawn ball sits on the ball in the video
(checked by eye at 0.25× on five shots); a corrected type is still there after reloading;
uncertain and close values read correctly with colour turned off (greyscale screenshot);
journey 4 passes.

**W8. Trends. Size: M.** Needs: API phase 7 (results endpoints), and two or more real processed
sessions.
Builds section 6.8.
**Done when:** launch speed by shot type shows as one line per type across your sessions; the
table matches the chart; Recharts is absent from every other page's files (checked with the
build's size report).

**Later:** recording in the browser (phone browsers often record at 30 fps, which the ball model
handles badly; test first); the AI coach chat (built last); calibration with other court points
once the API accepts them.

---

## 8. Risks

| Risk | How likely | What we do |
| --- | --- | --- |
| **Phone uploads stall** when the screen locks or the app goes to the background. | High | Wake Lock, Uppy part retries, resume by re-picking the file. |
| **`mp4box.js` can't read an unusual file.** | Low | Fall back to the `<video>` element's length and size; the API's `ffprobe` check is final. |
| **The API and the web app disagree** about data shapes. | Medium | Generated types and typed fake API; `gen:api` before `check`. |
| **One person sees another's video.** | Low if tested, very damaging | Access checked only in the API; API access tests; short-lived links; no secrets in the browser. |
| **A library changes its API** (Next.js renamed `middleware.ts` to `proxy.ts` in 16; Uppy changes major versions often). | Medium | Pin exact versions; update one library per change, with the journeys run. |
| **Other people's phones and filming setups** differ from yours. | High | Filming guide; low-confidence numbers shown as "uncertain"; failure messages point to the guide. |
| **Privacy law** (such as GDPR in Europe). | Medium | Delete-account that removes everything; privacy page; videos are kept until you delete the session or your account (contract section 8, question 4). Get advice before opening sign-up to the public. |
| **Sign-in codes don't arrive.** Every sign-in sends an email. Supabase's built-in sender is meant for testing and allows only a few emails an hour. | High without a custom sender | Set up a custom email sender (SMTP) on a free plan, such as Resend, in W0. Check spam-folder delivery to Gmail and iCloud addresses in W1. |

---

## 9. Still open

The questions for Paul, and his answers, are in one place: `api-contract.md` section 8. Settled
for this plan: passwordless sign-in with an email code, no Google or Apple; the suggested
limits; the web app on Vercel's free plan (the sign-in check in `proxy.ts` needs a server, so a
plain static host won't do).
