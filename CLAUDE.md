# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## How to explain things to Paul

Paul is learning computer vision. Write every explanation, summary and question in plain words:

- Lead with what something is or does, in one sentence, before any detail.
- Explain or replace jargon the first time it appears. Don't write "the Phase 0 gate" or "recall"; write "the check that the ball model finds the ball in your own videos" or "the share of frames where the model found the ball".
- Say what a step is for, not only its name.
- Short sentences, one idea each. No unexplained abbreviations or internal labels.

## Project state

The project is in Phase 0. `Tennis Shot Tracker — Architecture Plan.md` is the source of truth for scope, architecture, data model and roadmap. Read it before proposing or writing code. The directory is not a git repository yet.

## Layout

- `src/tennis_tracker/`: reusable code, imported by the notebooks and tests. `video.py` reads and crops frames, `court.py` does the pixel-to-metre homography, `ball.py` turns heatmaps into positions and scores recall. `labels.py` picks the frames to hand-mark and reads and writes `data/labels/<video>.csv` (`frame,x,y`; empty x and y means no ball in play). `label_tool.py` is the matplotlib window for marking: `python -m tennis_tracker.label_tool data/raw/<video>`. It needs the `notebook` extra for matplotlib. `tracknet.py` loads and runs the TrackNet ball model. `wasb.py` runs the WASB ball model; its network, `wasb_hrnet.py`, is copied from github.com/nttcom/WASB-SBDT under the MIT licence, with the licence text kept at the top. `score.py` runs a model on the hand-marked frames and prints the score: `python -m tennis_tracker.score data/raw/<video> [--model wasb] [--weights ...] [--frames test]`. `train_wasb.py` retrains WASB on the earliest two thirds of the marks (`split_by_time` in `labels.py`); score the result with `--frames test`, the latest third, which training never sees.
- `docs/`: what has been built (`docs/built/`, one page per piece) and what is still to build (`docs/to-build.md`). When you build something, add or update its page and tick it off in `to-build.md`.
- `notebooks/`: experiments, numbered in order. `01_ball_tracking.ipynb` is the Phase 0 notebook. When notebook code becomes reusable, move it into `src/` and add tests.
- `data/raw/` (videos) and `data/labels/` (hand labels) are git-ignored.
- `models/` holds downloaded or trained weights. It is git-ignored. `tracknet_yastrebksv.pt` is the pretrained tennis TrackNet from github.com/yastrebksv/TrackNet (Google Drive id `1XEYZ4myUN7QT-NeBYJI0xteLsvs-ZAOl`, downloaded with `gdown`). It needs that repo's `model.py` (`BallTrackerNet`), kept at `models/tracknet_yastrebksv_model.py`. The repo has no licence, so never copy that code into `src/`; `tracknet.py` loads it from `models/`. Load it with `torch.load(..., weights_only=True)`. Its input is three consecutive BGR frames, current first, each resized to 640×360 and stacked into 9 channels. It was trained on 30 fps broadcast video, so on 60 fps footage feed every second frame. `wasb_tennis.pth.tar` is WASB's tennis weights (Google Drive id `14AeyIOCQ2UaQmbZLNQJa1H_eSwxUXk7z`); `wasb_<video>.pt` is a retrained copy.

## Commands

```bash
source .venv/bin/activate
pip install -e ".[dev,notebook,model]" --only-binary :all:   # package in editable mode, plus pytest, ruff, jupyter, torch
pytest                                  # all tests
pytest tests/test_court.py::test_rejects_wrong_number_of_corners   # one test
ruff check . && ruff format .
```

## Conventions

- Court coordinates are metres, with the origin at the near-left singles corner. x runs across the court, and y runs towards the far baseline. Corner order is always near-left, near-right, far-right, far-left.
- Frames from `iter_frames` are RGB. OpenCV's own drawing and reading functions use BGR.
- Model input sizes are `(width, height)`, as OpenCV expects. NumPy array shapes are `(height, width, channels)`.

## Environment

The `.venv` uses Python 3.12 (`/Library/Frameworks/Python.framework/Versions/3.12/bin/python3.12`). Don't move it to 3.15: OpenCV has no pre-built wheel for 3.15, and pip silently falls back to compiling it from source, which takes an hour or fails. Add `--only-binary :all:` when installing vision packages, so a missing wheel fails at once instead of starting a build.

Paul's machine is a MacBook Air with an M2 chip and 8 GB of memory, running macOS 14.2.1. Running PyTorch (2.15) on the Mac's graphics chip (`device="mps"`) crashes on this macOS with `-[MPSNDArray initWithBuffer:offset:descriptor:]: unrecognized selector`. That call only exists in macOS 15 and later, so updating macOS will likely fix it. Until then, use `device="cpu"`. On the processor, TrackNet runs at under 1 frame per second, so a full 10-minute video takes hours. Run the model only on the frames being scored, plus the two frames before each one. Do full-video runs on a cloud graphics card, such as Google Colab.

## Where work starts

The roadmap begins with **Phase 0: the ball-tracking test**. It's a notebook experiment, not an app. It checks whether a ready-made ball model finds the ball in videos Paul filmed himself:

1. Film 3–5 sessions on a phone, set up as the architecture plan describes.
2. Run a ball model (WASB or TrackNet) on them.
3. Mark the real ball position by hand in a few hundred frames.
4. Score the model with `detection_recall`: the share of frames where it was within 4 pixels of the hand mark.

Footage so far: `data/raw/IMG_1373.MOV` is a 9.8-minute ball-machine session, filmed indoors at 1920×1080 and 60 fps. The camera is low, behind the near baseline and left of centre, and it is steady from about 30 s onward. The first few seconds are from before the phone was set in place. The near-left court corner falls outside the frame, so the four-corner court calibration can't use it as is.

Every later feature (shots, speed, bounces, in/out) depends on finding the ball, so don't write web, API or database code until this test passes. The plan sets no pass mark yet; 80% of frames is the suggested starting point. If the score is low, retrain the model on the hand-marked frames and test again.

Status: the retrained WASB (`models/wasb_IMG_1373_v2.pt`) scores 84% within 4 px on the test third of `IMG_1373.MOV`, which is one session only. The current next steps are at the top of `docs/to-build.md`: recheck the "no ball" marks, film and score 2–3 more sessions without retraining, and build the full-video ball path. The AI coach is built last, as a bonus.

## Architecture (planned)

- **Split by language.** The web app is Next.js/TypeScript and only records, uploads and displays results. Everything vision-related is Python (FastAPI, a Celery worker, PyTorch, OpenCV).
- **Only the vision worker needs a GPU.** It runs on serverless GPU and scales to zero. Keep GPU dependencies out of the API and web code.
- **The vision pipeline runs six stages in order**, each feeding the next: court calibration (homography from four tapped corners), player pose, ball tracking (TrackNet-family heatmap model), event detection (contact and bounce), shot classification, measurement. Every position-based metric goes through the homography.
- **Rules first, models later.** Event detection and shot classification start as hand-written rules. They get replaced by small trained models once there are a few hundred user-corrected shots. The `Label correction` table is that training set.
- **Data storage.** Postgres holds one row per shot, and everything hangs off that row. Per-frame pose and ball tracks go to object storage as Parquet, referenced by URL. Don't put per-frame data in Postgres.
- **Every metric stores a confidence**, so the UI can hide or flag uncertain values.
- **The AI coach never sees raw video.** It is a Claude agent that works only through tools: `get_profile`, `get_session_summary`, `query_shots`, `get_shot_frames`, `compare_sessions`. Every number it states must come from a tool result. Every claim about technique must cite shot IDs. Session reports are generated once and cached.

## v1 scope limits

v1 measures only the near-side player's shots. It needs a static camera behind the baseline and processes video after upload, not live. It flags close line calls instead of judging them. Features marked v2 in the metrics catalog (net clearance, spin type, serve toss, recovery time, fatigue trend) are out of scope for v1.
