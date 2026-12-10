# Scoring the ball model

A command that runs the ball model on the frames you marked by hand and reports how often
it found the ball. This number decides whether the project can build on this model as is,
or needs to retrain it first.

## Run it

Mark frames first with the [hand-marking tool](hand-marking-tool.md), then:

```bash
source .venv/bin/activate
python -m tennis_tracker.score data/raw/IMG_1373.MOV               # TrackNet
python -m tennis_tracker.score data/raw/IMG_1373.MOV --model wasb  # WASB
```

Options:

- `--model tracknet` or `--model wasb` picks the [ball model](ball-model.md).
- `--weights path` scores other weights, such as a [retrained](retraining.md) model.
- `--frames test` scores only the latest third of your marks. Those are the frames retraining
  never sees, so use this to compare a retrained model fairly. `--frames train` scores the
  other two thirds. The default, `all`, scores every mark.

It runs the model only on the marked frames (each with the two frames before it). For 300
frames, expect about 5–10 minutes on this Mac's processor. Its answers are saved to
`data/predictions/<video name>_<weights name>.csv`, in the same format as the marks, every
10 frames. Saved answers are reused, so scoring the same model again costs no model time. A
stopped run picks up where it left off. Add `--device mps` once macOS is 15 or later.

## What it reports

- **Score:** of the frames where you marked a ball, the share where the model's answer was
  close enough to your click. It is given at two distances:
  - **4 px** in the full-size video: the rule in `ball.py` today.
  - **12 px** in the full-size video: the same 4 px measured at TrackNet's own 640-wide
    size, since every TrackNet pixel covers 3 video pixels. This is probably the fairer test.
    It stays 12 px for WASB too, so the two models are compared with the same rule.
- **False alarms:** of the frames where you marked no ball, how many times the model said
  it saw one anyway.

The plan sets no pass mark yet. 80% is the suggested starting point.

## Code

`src/tennis_tracker/score.py`. `summarise` does the comparison and has tests. `main` reads
the frames and runs the model.

## Limits

- One video so far. One session can't show how the model copes with other light, other
  courts or other camera spots. The plan asks for 3–5 sessions.
- Whether 4 px or 12 px is the right pass rule is still to be decided.
