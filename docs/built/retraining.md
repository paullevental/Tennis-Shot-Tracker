# Retraining the ball model

A command that takes the ready-made WASB model and keeps training it on your own hand marks,
so it learns what the ball looks like from your camera spot. This is also called
*fine-tuning*: starting from a trained model rather than from nothing, so a few hundred
marks are enough to make a difference.

## Run it

```bash
source .venv/bin/activate
python -m tennis_tracker.train_wasb data/raw/IMG_1373.MOV
python -m tennis_tracker.score data/raw/IMG_1373.MOV --model wasb \
    --weights models/wasb_IMG_1373.pt --frames test
```

The first line trains and saves `models/wasb_IMG_1373.pt`. The second scores it.

To train on several sessions at once, list every video. Each video's marks are split by time on
their own, so `--frames test` still scores each video only on frames training never saw. Score
each video separately:

```bash
python -m tennis_tracker.train_wasb data/raw/IMG_1373.MOV data/raw/IMG_1384.MOV
python -m tennis_tracker.score data/raw/IMG_1384.MOV --model wasb \
    --weights models/wasb_IMG_1373_IMG_1384.pt --frames test
```

Before training on a new session, score the current model on all of its marks first
(`--frames all`). That is the only check on video the model has never seen.

On this Mac's processor, 10 passes over 200 frames take about 1½–2 hours, and the Mac is busy
the whole time. The model is saved after every pass, so stopping early keeps what it learned.
On Google Colab, add `--device cuda`. It should take minutes.

## Which frames it learns from

Your marks are split by time (`split_by_time` in `labels.py`):

- **Training:** the earliest two thirds (200 frames). The model learns from these.
- **Test:** the latest third (100 frames). The model never sees these. Only scores on these
  frames show how it does on video it hasn't learned from. Use `--frames test` when scoring.

Splitting by time, not at random, matters: a ball machine feeds similar balls in a row.
A random split would put test frames from the same feed next to training frames, and the
score would look better than it really is.

## How it learns: `src/tennis_tracker/train_wasb.py`

For each training frame:

1. It reads the frame and the two before it (2 and 4 frames earlier), shrunk to 512×288.
2. It builds the *target*: the heatmap the model should output. It's a disc of radius 2.5
   pixels on your mark, or all zeros when you pressed "no ball". The no-ball frames teach it
   not to raise false alarms.
3. *Augmentation*: it randomly mirrors the frames left to right and makes them brighter or
   darker. This makes 200 frames go further, because the model never sees exactly the same
   picture twice.
4. It compares the model's heatmap with the target, using WASB's own *loss*: a number that is
   large when the model is wrong. Then it nudges the model's weights to make that number
   smaller.

Settings, fixed before any results were seen: 10 passes, 4 frames at a time, learning rate
0.0001 (how big each nudge is). The *batch-norm* layers, which adjust themselves to each
group of frames, are frozen, because 4 frames are too few for them to adjust well.

## Results so far (`IMG_1373.MOV`, 100 test frames: 73 with a ball, 27 without)

| Model | Within 12 px | Within 4 px | Found nothing | False alarms |
|---|---|---|---|---|
| TrackNet, ready-made | 75% | 67% | 15 | 7 of 27 |
| WASB, ready-made | 75% | 60% | 16 | 8 of 27 |
| WASB, retrained (first run, with the bug) | 89% | 55% | 3 | 13 of 27 |
| WASB, retrained (second run, fixed): `models/wasb_IMG_1373_v2.pt` | **88%** | **84%** | 4 | 11 of 27 |

- Retraining mostly fixed "found nothing": 16 misses became 3. That was the main way both
  ready-made models failed, mostly on balls in the middle of the picture.
- The first run had a bug: the training target was rounded down to a whole model pixel, so
  the model learned to point about 2 px up and left of the ball. That's why the 4 px score
  fell. The second run, with the target centred on the exact mark, fixed it: the lean dropped
  to under 1 px, and the typical distance from your mark halved, from 3.6 px to 1.7 px.
- Some of the 13 "false alarms" look like real balls in flight, small and high against the
  dark back wall, in frames marked "no ball". Others are real mistakes: still balls by the
  net and the top of the net post.
- With 73 test balls, the second run's 84% (within 4 px) could really be anywhere from about
  76% to 92%.

## Limits

- 200 training frames from one session. A model trained on one session may learn that
  session's light and camera spot, and do worse on the next one. Mark frames from more
  sessions before trusting it.
- Only the newest frame of each three has a mark, so the model only learns from that one.
- Each change to the settings tried against the same 100 test frames makes the test score a
  little too hopeful. Keep changes few, or mark a fresh set for a final check.
