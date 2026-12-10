# Tennis Shot Tracker — Architecture Plan

Dec 1, 2026 · @Paul Levental

## Overview

A web app where you film a practice session or match on your phone, upload it, and get back every shot detected, labelled and measured, plus an AI coach that reviews the session with you. Processing runs on a server in Python, where the computer-vision tooling is strongest. The browser only records, uploads and shows results.

**v1 does:**

- Upload or record a video from a phone on a tripod behind the baseline
- Detect each shot and classify it: forehand, backhand, serve, volley, overhead
- Measure ball speed, racket-arm speed, depth, direction, net clearance and in/out
- Save sessions and show trends across them
- Produce an AI coaching report per session, with a chat to ask follow-up questions

**v1 does not:** track the opponent's shots in detail, call lines at official accuracy, work from a handheld or moving camera, or process video live during play. Each of these is a later phase or an open question.

## User flow

A session goes from filming to coaching in six steps. Only step 3 needs you to do anything new compared with just filming.

1. **Set up.** Put the phone on a tripod or fence clip behind the baseline, landscape, with the whole court in frame. Record at 60 fps or higher if the phone allows.
2. **Record or upload.** Record in the browser (MediaRecorder API) or upload a file from the camera roll. Uploads go straight to storage in chunks, so a 1 GB file survives a bad connection.
3. **Calibrate the court.** On the first frame, tap the four corners of the singles court. This gives the app real-world scale, which speed, depth and in/out all depend on. Later, automatic court-line detection replaces the tapping.
4. **Processing.** A background job finds you, the ball and every shot. A progress bar shows the stage. Expect a few minutes for a 30-minute session on a GPU.
5. **Review.** A timeline of every shot, filterable by type and outcome. Tap a shot to jump to its clip with a skeleton overlay and ball trail. You can fix a wrong label in one tap, and the correction feeds back into training data.
6. **Coach.** The AI coach writes a session report and you can chat with it: "Why are my backhands landing short?" It answers from your metrics and the key frames of the relevant shots.

## System architecture

Five services and three data stores. The browser uploads video straight to storage, the API queues a job, and a GPU worker does all the vision work and writes shots to Postgres. The coach agent only ever reads those results.

```
 ┌───────────────────────────────────────────────────────────┐
 │ Web app (Next.js PWA): record, upload, tap court corners, │
 │ show results, coach chat                                  │
 └──┬───────────────────┬────────────────────────────────────┘
    │ 2. video, in      │ 1. ask for an upload link
    │    chunks, skips  │ 7. get results
    │    the API        │ 8. ask the coach
    │                   ▼
    │      ┌──────────────────────────┐  login  ┌──────────────────┐
    │      │ API (FastAPI)            │◀───────▶│ Auth             │
    │      │ sessions, job status     │         │ Supabase / Clerk │
    │      └────┬────────────────┬────┘         └──────────────────┘
    │   3. job  │                │ 8. question
    │           ▼                ▼
    │  ┌──────────────────┐  ┌──────────────────────────┐
    │  │ Job queue        │  │ Coach agent              │
    │  │ (Redis)          │  │ Claude, tools only,      │
    │  └────────┬─────────┘  │ never the raw video      │
    │    4. job │            └──────┬───────────────┬───┘
    │           ▼                   │ 9. metrics    │ 9. key frames
    │  ┌──────────────────┐         │               │
    │  │ Vision worker    │         │               │
    │  │ GPU, 6 stages,   │         │               │
    │  │ scales to zero   │         │               │
    │  └──┬───────────┬───┘         ▼               │
    │     │           │ 6. shots,  ┌──────────────┐ │
    │     │           └───────────▶│ Postgres     │ │
    │     │              bounces   │ shots, users │ │
    │     │ 5. read video;         │ reports      │ │
    │     │    write tracks,       └──────────────┘ │
    │     │    clips, key frames                    │
    ▼     ▼                                         ▼
 ┌───────────────────────────────────────────────────────────┐
 │ Object storage (R2 / S3): original video, clips,          │
 │ key frames, per-frame pose and ball tracks (Parquet)      │
 └───────────────────────────────────────────────────────────┘
```

**Eight components:** five services (web app, API, auth, vision worker, coach agent) and three
data stores (object storage, Postgres, job queue).

**One session, in the numbered order above:**

1. The web app asks the API for an upload link.
2. The browser uploads the video in chunks **straight to object storage**, not through the API.
3. The API puts a processing job on the queue.
4. A GPU vision worker starts and takes the job.
5. The worker reads the video and runs the six pipeline stages. It writes the per-frame pose and
   ball tracks, clips and key frames to object storage.
6. It writes one row per shot, plus bounces, to Postgres, and marks the session ready.
7. The web app shows the results through the API.
8. A coach question goes from the web app, through the API, to the coach agent.
9. The agent answers only from tool results: metrics from Postgres, and key frames from
   object storage. It never sees the raw video.

The worker is the only part that needs a GPU, so it can scale to zero between uploads; everything else runs on ordinary web hosting.

## Computer vision pipeline

The pipeline runs six stages in order, each writing its output to the next. Start rule-based wherever possible, and replace rules with trained models once you have a few hundred of your own corrected shots.

1. **Court calibration.** Four tapped corners give a homography, a mapping from image pixels to court metres on the ground plane. Every position-based metric uses it. Later, detect court lines automatically (line detection plus fitting the known court model).
2. **Player pose.** Run a pose model on every frame to get body keypoints (wrists, elbows, shoulders, hips, knees, ankles). [MediaPipe Pose Landmarker](https://ai.google.dev/edge/mediapipe/solutions/vision/pose_landmarker/web_js) is fast and also runs in the browser, but it tracks one person best. If an opponent is in frame, use a multi-person model (YOLO-pose or RTMPose) and keep the player on the near side of the court via the homography. Project the ankles onto the court for your position and movement.
3. **Ball tracking.** A tennis ball at phone resolution is a few blurry pixels, so ordinary object detectors miss it. Use a TrackNet-family model, which reads several frames at once and outputs a heatmap of the ball's position. [TrackNetV3](https://arxiv.org/pdf/2409.14543) has open code and adds trajectory repair for missed frames; newer versions (V4, V5) exist. Then smooth the track and fill short gaps.
4. **Event detection.** A *contact* is where the ball's path changes direction near your wrist while wrist speed peaks. A *bounce* is where the ball's vertical image motion flips from falling to rising without a player nearby. Every contact becomes a shot; the next bounce gives its landing spot.
5. **Shot classification.** Start with rules on the pose window around contact:
   - Serve: first contact of a point, from behind the baseline, contact above the head after a toss
   - Overhead: contact above the head, not a serve
   - Volley: contact with no bounce since the opponent's shot, usually inside the service line
   - Forehand or backhand: contact on your dominant-hand side or the other side of the body (mirrored for left-handers)
   - Then train a small sequence model (1D CNN or GRU on about 1 second of keypoints) on your corrected labels to replace the rules. Public pose datasets, such as a [tennis actions set](https://data.mendeley.com/datasets/nv3rpsxhhk/1) with forehand, backhand, serve and ready position, can bootstrap it.
6. **Measurement.** Compute the metrics in the next section from contact, bounce, pose and court coordinates. Each metric stores a confidence, so the UI can hide or flag shaky values.

**How ball speed is measured from one camera.** One camera cannot see depth directly, so mid-flight ball positions are ambiguous. The reliable approach uses two ground points: where you stood at contact (feet through the homography) and where the ball bounced. Distance divided by time gives the average speed to the bounce. A simple flight model with drag and gravity then estimates launch speed, which is the number a radar gun shows. Treat it as an estimate: check it against a radar gun or a speed app early on, and expect it to get worse at 30 fps.

## Metrics catalog

v1 ships the per-shot metrics marked v1, which all come from contact, bounce and the court mapping. Session metrics are aggregates of those per-shot metrics, grouped by shot type.

| Metric | Level | How it's computed | Phase |
| --- | --- | --- | --- |
| Shot type | Shot | Classifier (pipeline stage 5) | v1 |
| Ball speed, avg and launch (km/h) | Shot | Contact-to-bounce distance and time, plus a flight model | v1 |
| Landing spot (x, y m) | Shot | Bounce through the homography | v1 |
| In / out | Shot | Landing spot against court lines | v1 |
| Depth zone | Shot | Landing distance from the baseline: deep, mid or short | v1 |
| Direction | Shot | Cross-court, middle or down the line, from contact and landing positions | v1 |
| Racket-arm speed (m/s) | Shot | Peak wrist speed before contact, scaled by your height | v1 |
| Contact point | Shot | Wrist position relative to the hips and front foot: in front, beside or late | v1 |
| Net clearance (cm) | Shot | Ball height as it crosses the net line; needs the net posts in the calibration | v2 |
| Spin type | Shot | Low-to-high versus high-to-low wrist path through contact | v2 |
| Serve toss height and placement | Shot | Ball peak above the head; serve-box target zone | v2 |
| Recovery time (s) | Shot | Time from contact back to the centre mark area | v2 |
| Shot mix and consistency | Session | Share by type; in-percentage and speed spread per type | v1 |
| Distance covered (m) | Session | Sum of ankle movement on the court | v1 |
| Rally length | Session | Shots between serve and the point's last bounce | v1 |
| Fatigue trend | Session | Speed and in-percentage, first third against last third | v2 |
| Progress | Across sessions | Any metric over time, per shot type | v1 |

## Data model

Shots are the centre of the model: everything the UI and the coach use hangs off a shot row. Postgres holds the rows. Bulky per-frame data (pose keypoints, ball track) goes to object storage as Parquet files that the row points to, so the database stays small.

| Entity | Key fields | Notes |
| --- | --- | --- |
| User | id, name, handedness, height\_cm, level, goals | Handedness and height feed classification and speed scaling |
| Session | id, user\_id, date, type (practice, match, drill), surface, notes, status | Status tracks processing: uploaded, processing, ready, failed |
| Video | id, session\_id, storage\_url, fps, resolution, duration\_s | Original file kept; a lower-resolution copy for playback |
| Calibration | session\_id, court\_corners\_px, homography, net\_posts\_px | One per session; reused if the camera didn't move |
| Shot | id, session\_id, t\_contact, type, type\_confidence, speed\_kmh, racket\_speed, contact\_xy, landing\_xy, in\_out, depth, direction, clip\_url, keyframe\_urls | One row per detected shot |
| Bounce | id, session\_id, t, court\_xy, shot\_id | Links a shot to where it landed |
| Track files | session\_id, pose\_parquet\_url, ball\_parquet\_url | Per-frame data in object storage, not in Postgres |
| Label correction | shot\_id, old\_type, new\_type, user\_id, created\_at | Your fixes; the training set for the classifier |
| Coach report | session\_id, summary, focus\_areas, drills, model, created\_at | Saved so it isn't regenerated on every visit |
| Chat message | session\_id (or null for cross-session), role, content, cited\_shot\_ids | Coach conversation history |

## AI coach agent

The coach is an LLM agent (Claude via the Anthropic API) that never watches the raw video. It works from your computed metrics and a handful of key frames, pulled in through tools. This keeps it cheap, keeps its numbers grounded in measured data, and lets it point at specific shots.

**Tools the agent can call**

| Tool | Returns |
| --- | --- |
| get\_profile | Handedness, level, goals, and the focus areas from past reports |
| get\_session\_summary | Aggregate metrics by shot type for one session |
| query\_shots | Shots matching filters (type, in/out, depth, speed range), with metrics |
| get\_shot\_frames | 3–5 key frames for a shot (preparation, contact, follow-through) with the skeleton drawn on |
| compare\_sessions | The same metrics across two or more sessions or a date range |

**Two modes**

- **Session report**, generated once after processing: what went well, the 2–3 biggest problems with the shots that show them, and one or two drills. Saved, not regenerated on each visit.
- **Chat**, on a session or across all sessions: you ask, and it decides which tools to call. For example, "Why are my backhands short?" leads it to query short backhands, compare their contact point with your deep ones, and look at frames from one of each.

**Rules in the system prompt:** every number must come from a tool result; every claim about technique cites shot IDs, which the UI turns into clickable clips; it says so when data is thin, such as fewer than 10 shots of a type. Past focus areas are stored, so the next report checks whether they improved.

**Cost control:** frames are downscaled before sending, only a few shots per question get images, and the report is cached.

## Tech stack

The recommended stack is TypeScript on the web and Python for the vision work: every serious pose and ball-tracking model ships Python code first.

| Layer | Recommendation | Why | Alternative |
| --- | --- | --- | --- |
| Web app | Next.js (React, TypeScript) as a PWA | Installable on a phone, one codebase, easy hosting | SvelteKit |
| Video player and overlays | HTML video element + canvas for the skeleton and ball trail | Frame-accurate seeking without a heavy library | — |
| Charts | Recharts or Observable Plot | Simple trend and court heat-map charts | D3 for custom court plots |
| API | FastAPI (Python) | Same language as the vision code; shares models | Next.js API routes + a separate worker |
| Job queue | Redis + Celery, or a managed queue | Processing takes minutes and must survive restarts | Temporal, if workflows grow |
| Vision worker | Python, PyTorch, OpenCV, MediaPipe or RTMPose, TrackNet | The ecosystem lives here | — |
| GPU compute | Serverless GPU (Modal, RunPod or Replicate) | Pay per minute processed; no idle GPU bill | Your own machine with a GPU during development |
| Database | Postgres (Supabase or Neon) | Relational shots and sessions; Supabase adds auth and storage | SQLite while prototyping |
| Object storage | Cloudflare R2 or S3 | Cheap storage for large videos; R2 has no download fees | Supabase Storage |
| Auth | Supabase Auth or Clerk | Off the shelf | — |
| AI coach | Anthropic API with tool use | Images plus tool calling for the agent | — |

**Browser vs server processing.** Pose could run in the browser with MediaPipe, which saves server cost and keeps video private. Ball tracking is too heavy for most phones, though, so v1 does everything on the server. A later option is a live mode where the browser runs pose only, for instant swing feedback without ball metrics.

## Filming guidelines and accuracy limits

Accuracy depends more on how the session is filmed than on the models, so the app should coach the setup before recording starts.

- **Position:** behind your baseline, centred, as high as you can get it (a fence clip about 2 m up beats a tripod at waist height). The whole court, both baselines and the net posts should be in frame.
- **Frame rate:** 60 fps minimum; 120 fps is better for speed and contact timing. At 30 fps a ball at 100 km/h moves about 0.9 m between frames.
- **Shutter and light:** daylight or bright indoor light reduces motion blur. Avoid filming into the sun.
- **Stability:** the camera must not move. A moved camera breaks the calibration; the app can detect this and ask you to recalibrate.
- **Setup check:** after the first few seconds, the app checks that the court is detected, you are visible, and the ball is found at least sometimes. Then it shows a green light before you start playing.

**Known limits of one camera:**

- Shots on the far side (your opponent's) are small and blurry; v1 measures only your shots.
- In/out calls near the line are not reliable to the centimetre; flag "close" calls instead of judging them.
- Ball spin rate cannot be measured; only spin type is inferred from the swing.

## Phased roadmap

Build in five phases, and don't start the next one until its gate is met. Phase 0 is a notebook experiment, not an app: if ball tracking fails on your footage, everything after it changes.

&#91;embedded content: roadmap · 5 phases, 4 gates\]

Phase 0 is cheap and answers the riskiest question, so do it before writing any web code.

## Open questions and risks

The biggest risk is ball tracking on amateur phone footage. Prove it works on your own videos in phase 0, before building any UI.

| Risk or question | Impact | Mitigation |
| --- | --- | --- |
| TrackNet models are trained on broadcast footage, not a phone behind the baseline | Missed contacts and bounces, so missing shots and metrics | Test on 3–5 of your own sessions first; fine-tune on a few hundred hand-labelled frames if recall is poor |
| Speed estimates drift from real values | Misleading progress charts | Validate against a radar gun; show speeds as ranges until checked |
| Opponent or other courts in frame | The wrong player tracked | Multi-person pose plus a court-side filter; let the user tap themselves once |
| GPU processing cost per session | Running costs | Process at reduced resolution for pose, full resolution only around the ball; serverless GPU billing |
| Video storage size (several GB per hour at 1080p 60 fps) | Storage costs | Keep a compressed copy and shot clips; delete the original after 30 days unless pinned |
| Privacy of other people on camera | Trust, possibly legal | Videos private by default; optional face blur on shared clips |

**Open questions for you:**

- [x] Is this just for you, or for other players and coaches too? Multi-user changes auth, sharing and cost.
      **Decided 8 Dec 2026: other players too.** Sharing with coaches is not in v1. See `docs/web-app-plan.md`.
- [ ] Mostly practice (feeding, rallies, serves) or matches? Match mode needs point and score tracking.
- [ ] What phone do you film with, and does it shoot 60 or 120 fps?
- [ ] Do you have a GPU machine for development, or start on cloud GPUs?

## Sources

- [MediaPipe Pose Landmarker for Web](https://ai.google.dev/edge/mediapipe/solutions/vision/pose_landmarker/web_js)
- [TrackNetV4 paper, with a summary of TrackNetV3](https://arxiv.org/pdf/2409.14543)
- [TrackNetV5 preprint](https://arxiv.org/html/2512.02789)
- [Tennis Player Actions Dataset for Human Pose Estimation](https://data.mendeley.com/datasets/nv3rpsxhhk/1)
