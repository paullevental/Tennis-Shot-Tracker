# How the WASB ball model works

WASB takes three video frames in a row and outputs a picture that is bright where the ball
is. The ball's position is the centre of that bright spot. This page walks through each step,
first the idea, then the code that does it.

```
 3 frames from the video          prepare            network             find the spot
 ┌──────┐┌──────┐┌──────┐       ┌───────────┐      ┌──────────┐       ┌────────────────┐
 │ t-4  ││ t-2  ││  t   │  ──▶  │ 9 × 288 × │ ──▶  │  HRNet   │ ──▶   │ heatmap for t  │ ──▶ (x, y)
 └──────┘└──────┘└──────┘       │   512     │      │ 1.5 M    │       │ brightest patch│     full-size
 1920×1080 each, BGR            │ numbers   │      │ weights  │       │ above 0.5      │     pixels
                                └───────────┘      └──────────┘       └────────────────┘
```

## Words used on this page

- **Weights:** the 1.5 million numbers inside the network. Training sets them. Running the
  model uses them unchanged.
- **Heatmap:** an image the same size as the model's input, with one value per pixel, from 0
  ("no ball here") to 1 ("ball here").
- **Channel:** one layer of numbers covering the whole image. A colour photo has 3 channels:
  red, green and blue.
- **Tensor:** PyTorch's name for a block of numbers with a shape, such as 9 × 288 × 512.

## Step 1: read three frames

**Idea.** A single frame often can't show the ball: it is a few pixels wide, blurred, and
looks like a shoe, a line or a ball lying on the court. Across three frames, the ball is the
small thing that *moves*. WASB looks at all three together for that reason.

**Code.** `score.py`, `main`:

```python
frames = [read_bgr(capture, frame - k * FRAME_STEP) for k in range(FRAMES_PER_INPUT)]
```

This reads frames t, t-2 and t-4, newest first. `FRAME_STEP` is 2 because WASB learned from
30 fps TV video and the phone films at 60 fps. Skipping every other frame makes the ball
move as far between frames as the model is used to.

## Step 2: prepare the input

**Idea.** The network was trained on pictures prepared in one exact way. Ours must be
prepared the same way, or it sees something unfamiliar.

**Code.** `wasb.py`, `model_input`:

| Line does | Why |
|---|---|
| `reversed(frames_bgr)` | WASB expects oldest first: t-4, t-2, t |
| `cv2.resize(frame, (512, 288))` | the size WASB was trained at. Each model pixel covers 3.75 × 3.75 video pixels |
| `cv2.COLOR_BGR2RGB` | OpenCV reads colours as blue-green-red. WASB was trained on red-green-blue |
| `/ 255`, then `- IMAGENET_MEAN) / IMAGENET_STD` | *normalising*: turns 0–255 colour values into numbers centred around 0, using the same averages WASB's training used |
| `np.concatenate(..., axis=2)` then `transpose(2, 0, 1)` | stacks 3 frames × 3 colours into 9 channels: a 9 × 288 × 512 tensor, channels first, as PyTorch expects |

## Step 3: the network

**Idea.** The network is a long chain of *filters*. A filter is a small grid of weights,
usually 3 × 3, that slides over the image and gives a high value wherever the image matches
its pattern. Early filters respond to simple things: edges, bright dots, a change between
two frames. Later filters combine those into "small round thing that moved".

WASB's network is an **HRNet** (high-resolution network). Most image networks shrink the image
step by step to see larger areas, and lose detail on the way. A 2-pixel ball would vanish.
HRNet avoids that by running several copies of the image side by side:

```
 full size   512×288  ════════════════════════════════════════════▶ heatmaps
 half size   256×144        ════════════╳════════════╳═════════════╱
 quarter     128×72                     ════════════╳═════════════╱
 eighth       64×36                                  ═════════════╱
                            ╳ = the branches swap information
```

- The **full-size branch** keeps exact pixel positions, which is needed to place the ball
  within a few pixels.
- The **smaller branches** each see a wider area per pixel. That gives context: "this dot is
  in the air above the court, not on the player's shoe".
- At each `╳` the branches share what they found, so the full-size branch gets the context.
- A last 1 × 1 filter turns the full-size branch into **3 heatmaps**, one per input frame.
  This project uses only the last one, for frame t.

**Code.** `wasb_hrnet.py`, class `HRNet`. It is WASB's own code, copied under its MIT
licence. `wasb.py` describes its layout in `CONFIG`. For example,
`"STAGE4": _stage(4, "BASIC", [2, 2, 2, 2], [16, 32, 64, 128])` means stage 4 has four
branches, with 16, 32, 64 and 128 channels from full size down to an eighth.
`load_wasb` builds the network and fills in the weights from the file:

```python
model = HRNet(CONFIG)
saved = torch.load(weights_path, map_location="cpu", weights_only=True)
model.load_state_dict(saved.get("model_state_dict", saved))
```

`weights_only=True` refuses to run any code hidden in a downloaded file.

## Step 4: turn the output into a heatmap

**Idea.** The network's raw outputs can be any number, such as -8 or +5. A *sigmoid* squeezes
each one into 0 to 1: very negative becomes about 0, very positive becomes about 1.

**Code.** `wasb.py`, `predict_position`:

```python
heatmaps = model(model_input(frames_bgr)[None].to(device))[0].sigmoid()
```

- `[None]` adds a batch dimension, because the network takes a batch of inputs, here a batch of one.
- `[0]` picks the full-size output. HRNet can return several sizes; WASB uses only this one.
- `heatmaps[0, -1]` is the first (only) item in the batch, last heatmap: frame t.

## Step 5: find the ball in the heatmap

**Idea.** If no pixel reaches 0.5, the model saw no ball. Otherwise, take the bright patch
containing the brightest pixel, and use the patch's centre. The centre is steadier than the
single brightest pixel when the top of the patch is flat.

**Code.** `ball.py`, `locate_ball`:

```python
peak_y, peak_x = np.unravel_index(np.argmax(heatmap), heatmap.shape)   # brightest pixel
if heatmap[peak_y, peak_x] < threshold:                                 # below 0.5: no ball
    return None
bright = (heatmap >= threshold).astype(np.uint8)                        # pixels above 0.5
_, patches, _, centres = cv2.connectedComponentsWithStats(bright)       # group touching pixels
centre_x, centre_y = centres[patches[peak_y, peak_x]]                   # centre of the peak's patch
```

## Step 6: scale back to the video's size

**Idea.** The position is in model pixels (512 wide). Your marks and the court maths use
video pixels (1920 wide), so scale it up by 3.75.

**Code.** `wasb.py`, `to_full_pixels`:

```python
(position[0] + 0.5) * scale_x - 0.5
```

The `+ 0.5` and `- 0.5` scale from the middle of a pixel, not its corner. Without them every
answer would be about 1.4 video pixels up and to the left.

## How training changes it

Training is a loop that adjusts the weights so the heatmap matches your marks.
`train_wasb.py` does it. [Retraining](retraining.md) has the commands and results.

1. **Show it a marked frame.** The same steps 1–3 as above, on one of your 200 training frames.
2. **Build the right answer** (`target_heatmap`): all zeros, with a disc of 1s of radius 2.5
   model pixels centred on your click. For a frame marked "no ball", all zeros.
3. **Measure how wrong it is** (`heatmap_loss`). This is WASB's own loss: a number that is large
   when the heatmap and the right answer differ. It gives little weight to pixels the model
   already gets right. That matters, because all but about 20 of the 147,456 pixels are "no ball", and
   without this the model could score well by never finding a ball.
4. **Nudge every weight** (`loss.backward()`, `optimiser.step()`). `backward` works out, for
   each of the 1.5 million weights, which direction would make the loss smaller. The *Adam
   optimiser* moves each weight a small step that way. The step size is the learning rate, 0.0001.
5. **Repeat**, 4 frames at a time, over all 200 frames, 10 times. Before each use a frame may be
   mirrored and made brighter or darker (`augment`), so the model never sees exactly the same
   picture twice and can't simply memorise them.

Two settings protect what WASB already knows:

- It **starts from the published weights**, not random numbers, and the learning rate is small.
  The model keeps what it learned from thousands of TV frames and only adjusts to your camera.
- **Batch-norm layers are frozen** (`freeze_batch_norm`). These layers rescale values using
  averages over each group of frames. With only 4 frames per group the averages would be
  noisy, so they keep the averages from the original training.

## Where everything is

| File | What it holds |
|---|---|
| `src/tennis_tracker/wasb_hrnet.py` | The network itself (WASB's code, MIT licence) |
| `src/tennis_tracker/wasb.py` | Settings, loading, input preparation, one prediction |
| `src/tennis_tracker/ball.py` | `locate_ball`: heatmap to position. Shared with TrackNet |
| `src/tennis_tracker/train_wasb.py` | Retraining on your marks |
| `src/tennis_tracker/score.py` | Runs a model on your marked frames and scores it |
| `models/wasb_tennis.pth.tar` | Published weights, trained on TV tennis |
| `models/wasb_IMG_1373_v2.pt` | Weights retrained on your marks. The best so far |
