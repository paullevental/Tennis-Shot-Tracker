# Hand-marking tool

A window that shows video frames one at a time, so you can click where the ball really is.
These clicks are the "right answers" the ball model is scored against. Later, they can also
be used to retrain the model.

## Run it

```bash
source .venv/bin/activate
python -m tennis_tracker.label_tool data/raw/IMG_1373.MOV
```

| You do | What happens |
|---|---|
| Click the ball | Saves its position, shows the next frame |
| `n` | Saves "no ball in play in this frame" |
| `space` | Flicks to the frame 2 earlier and back, so a moving ball stands out |
| `u` | Undo: goes back one frame |
| `o`, then drag a box / `h` | Zoom in / zoom back out |

Mark only the ball in play. Ignore balls lying still on the court. Zoom in for far-court
balls: the score allows only a few pixels of error, so your clicks need to be that accurate.

Options: `--count 300` sets how many frames, `--start-s 30` skips the setup at the start,
and `--labels path.csv` saves somewhere else.

## Recheck "no ball" frames

```bash
python -m tennis_tracker.label_tool data/raw/IMG_1373.MOV --recheck
```

Goes back through every frame you marked "no ball". If any saved model answer
(`data/predictions/<video>_*.csv`) saw a ball there, a red circle shows where. Click the ball
if there really is one, or press `n` to keep "no ball". `u` undoes, back to the old answer.

Recheck all of them, not only the circled ones. Fixing only the frames where a model
disagreed with you fixes only the mistakes that help its score, so the score ends up too high.

If you close the window partway, the next `--recheck` starts again at the first "no ball"
frame. Frames you changed to a ball are no longer in the list.

## What it saves

`data/labels/<video name>.csv`, one row per frame:

```
frame,x,y
4210,1033.5,388.0
4212,,
```

x and y are full-size video pixels. Empty x and y means no ball in play. Each answer is saved
straight away, so you can close the window and carry on later.

## How frames are chosen: `src/tennis_tracker/labels.py`

`pick_frames` takes a random spread of frames, always the same ones for the same settings.
They are all even-numbered, to match the every-second-frame way the model reads 60 fps video.

## Limits

- No way to say "not sure". If you can't see the ball, press `n`. Frames without a ball
  don't count towards the score, so this can't hurt it.
- Undo only goes back through frames marked since you opened the window.
- Random frames include quiet moments between feeds. Expect only about half of them to
  show a ball in play.
