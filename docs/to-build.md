# To build

What is still missing, in the order it is needed. Nothing after the ball test should start
until the ball test passes: every later feature depends on finding the ball.

## Where things stand (7 December 2026)

The retrained WASB model (`models/wasb_IMG_1373_v2.pt`) finds the ball in **84%** of test
frames within 4 px, and 88% within 12 px. That's above the 80% suggestion, but on **one session
only**, `IMG_1373.MOV`. The plan asks for 3–5 sessions before building on the model.
[Retraining](built/retraining.md) has the full scores.

## Next steps, in order

1. **Recheck the "no ball" marks** (you, about 5 minutes). Then rescore, which takes seconds.
   ```bash
   python -m tennis_tracker.label_tool data/raw/IMG_1373.MOV --recheck
   ```
2. **Film 2–3 more sessions and score the model on them, without retraining** (you, plus
   one scoring run per video). This is what the ball test is still waiting on.
3. **Build the full-video ball path** (code, while you film). Every later stage needs the ball
   in every frame, not just in 300 sample frames.

Then the court mapping, and the rest of the pipeline below. The AI coach comes last, as a bonus.

## 1. Finish the ball test (now)

The check that the ball model finds the ball in your own videos.

- [x] **Mark ~300 frames of `IMG_1373.MOV`** with the [hand-marking tool](built/hand-marking-tool.md).
- [x] **Run the score** with [scoring](built/scoring.md).
- [ ] **Recheck all 59 "no ball" marks** with `--recheck`. Some look like real balls in flight,
      small and high against the dark back wall. Check all of them, not only the ones a model
      circled, or the score ends up too high.
- [ ] **Film 2–3 more sessions.** Change one thing each time:
  - different light: daytime, evening;
  - a different camera spot;
  - a real rally or match, not the ball machine.
- [ ] **Mark about 150 frames of each** with the marking tool.
- [ ] **Score `wasb_IMG_1373_v2.pt` on each new video, without retraining first.** That shows
      whether it works on video it has never seen. Use `--frames all`: none of these frames
      were used in training.
- [ ] **Choose the pass rule.** Suggested: 80% of ball frames within 4 px, on every session.
- [ ] **If a session fails:** retrain on marks from all sessions together, keeping each
      session's latest third back for testing.
- [ ] **Update macOS to 15 or later** (optional), so models can run on the Mac's graphics chip.

## 2. The ball's path through a whole video (next code)

Today the model runs only on marked frames. Event detection (hits and bounces) needs the
ball's position in every frame of a session.

- [ ] **Run the model on a full video on Google Colab** (`--device cuda`). On the Mac's
      processor a 10-minute video would take hours. Save one row per frame, in the same
      `frame,x,y` format as the marks.
- [ ] **Clean up the path** with simple rules:
  - drop balls that don't move over several frames, such as balls lying by the net;
  - drop one-off jumps that don't fit the path, such as the top of the net post;
  - fill short gaps, a few frames long, where the ball was briefly missed.
- [ ] **Score the cleaned path** against the marks, to check the rules cut false alarms
      without losing real balls.

## 3. Court mapping on real footage

Turns pixel positions into metres on the court. Needed for speed, depth and in/out.

- [ ] Calibrate from frames where a corner is off screen. In `IMG_1373.MOV` the near-left
      corner is out of shot. Either use other line crossings (such as where the service line
      meets a sideline) or film with all four corners in shot. Today's code needs all four
      singles corners.
- [ ] Move the court-marking steps from the notebook into reusable code.

## 4. The rest of the vision pipeline

These come from the architecture plan, which has the detail. Each stage feeds the next.

- [ ] **Player pose:** find the player's body joints in each frame.
- [ ] **Events:** detect when the racket hits the ball and when the ball bounces.
      Hand-written rules first.
- [ ] **Shot type:** forehand, backhand, serve, volley, overhead. Rules first.
- [ ] **Measurements:** speed, depth, direction, in/out, each with a confidence value.

## 5. The app

Only after the vision pipeline works. All of it is in the architecture plan.

- [ ] Processing service (FastAPI and a Celery worker) on a cloud graphics card that runs
      only while a video is being processed.
- [ ] Database (Postgres, one row per shot) and file storage for per-frame data.
- [ ] Web app (Next.js): upload, court calibration by tapping, shot timeline, corrections.

## 6. AI coach (bonus, last)

- [ ] A Claude agent that only works through tools and never sees raw video. Built after the
      app, as a bonus.

## Done

- [x] Hand-marking tool, with a recheck mode.
- [x] Scoring, for TrackNet and WASB, on all marks or only the test third.
- [x] WASB ball model, which scored the same as TrackNet ready-made (75% within 12 px).
- [x] Retraining script for WASB, which runs on the Mac (about 1½ hours) or on Colab.
- [x] Retrained WASB with the fixed training target: 84% within 4 px on the test frames.
