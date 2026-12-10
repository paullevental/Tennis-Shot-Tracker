# Ball model (TrackNet)

A ready-made neural network that looks at three video frames in a row and says where the
tennis ball is in the newest one. Using three frames lets it spot the ball by its movement,
even when the ball is a small blur.

## Where it comes from

- Code and weights from github.com/yastrebksv/TrackNet, an unofficial version of the
  TrackNet paper (2019). *Weights* are the numbers the network learned in training.
- It was trained on TV broadcasts at 1280×720 and 30 frames per second, not on phone footage
  from behind the baseline. Whether it works on this project's footage is exactly what the
  ball test checks.
- The repository has **no licence**, so its code may not be copied into this project.
  Both files live in `models/`, which is not version-controlled:
  - `models/tracknet_yastrebksv.pt`: the weights (43 MB).
  - `models/tracknet_yastrebksv_model.py`: the network's definition (`BallTrackerNet`).

To get them again on a new machine:

```bash
pip install -e ".[model]"
gdown 1XEYZ4myUN7QT-NeBYJI0xteLsvs-ZAOl -O models/tracknet_yastrebksv.pt
curl -L -o models/tracknet_yastrebksv_model.py \
  https://raw.githubusercontent.com/yastrebksv/TrackNet/main/model.py
```

## How it is run: `src/tennis_tracker/tracknet.py`

- `load_tracknet(weights, code)` loads the model. It uses `torch.load(..., weights_only=True)`,
  which refuses to run any code hidden in the weights file.
- `predict_position(model, frames)` takes three full-size BGR frames, newest first, each
  `FRAME_STEP` (2) apart. It shrinks them to 640×360 and runs the model. The model returns a
  *heatmap*, an image that is bright where it thinks the ball is. `locate_ball` (in `ball.py`)
  takes the centre of the brightest patch, and the result is scaled back to full-size pixels.
- Why every second frame: the model learned from 30 fps video, and the phone films at 60 fps.
  Skipping one frame makes the ball move the distance the model is used to.

## Speed

- On this Mac's processor: about 0.8 frames per second. A full 10-minute video would take
  about 6 hours, so only run it on the frames being scored.
- The Mac's graphics chip (`--device mps`) crashes on macOS 14.2. It should work on
  macOS 15 or later.
- A cloud graphics card should be hundreds of times faster. That has not been measured yet.

## What we've seen so far

On a 20-second stretch of `IMG_1373.MOV`, the model reported a ball in 80% of frames. Some
of those were right: it followed the ball after the bounce and as it left the machine. Some
were wrong: a spot on the player's leg, and a spot at the left edge of the court. A real score
needs the hand marks.

# Ball model (WASB)

A second ready-made ball model, newer than TrackNet (2023) and built for small, fast balls.
Like TrackNet, it looks at three frames in a row. It outputs one heatmap per frame. This
project uses the one for the newest frame.

## Where it comes from

- github.com/nttcom/WASB-SBDT, the paper's official code. It has an **MIT licence**, so its
  network code is copied into `src/tennis_tracker/wasb_hrnet.py`, with the licence text at the
  top. The only change: one function read its settings in a way that needed an extra library.
- Weights: `models/wasb_tennis.pth.tar` (6 MB), trained on the same TV broadcast tennis
  videos as TrackNet. To get them again:

  ```bash
  gdown 14AeyIOCQ2UaQmbZLNQJa1H_eSwxUXk7z -O models/wasb_tennis.pth.tar
  ```

## How it is run: `src/tennis_tracker/wasb.py`

- `load_wasb(weights)` loads either the published weights or a [retrained](retraining.md)
  model, with `weights_only=True`.
- `predict_position(model, frames)` takes the same input as TrackNet's: three full-size BGR
  frames, newest first, 2 apart. Inside, WASB needs them oldest first, in RGB, shrunk to
  512×288, and *normalised*: each colour shifted and scaled the way its training images were.
- WASB's heatmap goes through a *sigmoid*, a function that turns any number into a value
  between 0 and 1. Then `locate_ball` finds the ball as for TrackNet.
- Speed on this Mac's processor: about 1 frame per second.

[How WASB works](how-wasb-works.md) explains each step, and the training, in detail.
