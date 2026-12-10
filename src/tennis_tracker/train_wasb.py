"""Retrain (fine-tune) the WASB ball model on your hand marks.

    python -m tennis_tracker.train_wasb data/raw/IMG_1373.MOV
    python -m tennis_tracker.train_wasb data/raw/IMG_1373.MOV data/raw/IMG_1384.MOV

Trains only on the earliest two thirds of each video's marks. Score the result on the rest of
each video with:

    python -m tennis_tracker.score data/raw/IMG_1373.MOV --model wasb \\
        --weights models/wasb_IMG_1373_IMG_1384.pt --frames test

The model is saved after every pass through the training frames, so a stopped run keeps
what it learned so far. See docs/built/retraining.md.
"""

import argparse
import random
from pathlib import Path

import cv2
import numpy as np
import torch

from tennis_tracker.ball import Position
from tennis_tracker.labels import Labels, load_labels, split_by_time
from tennis_tracker.wasb import (
    FRAME_STEP,
    FRAMES_PER_INPUT,
    MODEL_INPUT_SIZE,
    load_wasb,
    model_input,
    to_model_pixels,
)

BALL_RADIUS_PX = 2.5
LEARNING_RATE = 1e-4
EPOCHS = 10
BATCH_SIZE = 4


def target_heatmap(position: Position | None) -> np.ndarray:
    """What the model should output: 1 in a small disc on the ball, 0 everywhere else."""
    width, height = MODEL_INPUT_SIZE
    if position is None:
        return np.zeros((height, width), dtype=np.float32)
    ys, xs = np.mgrid[:height, :width]
    x, y = position
    return ((xs - x) ** 2 + (ys - y) ** 2 <= BALL_RADIUS_PX**2).astype(np.float32)


def heatmap_loss(predicted: torch.Tensor, target: torch.Tensor) -> torch.Tensor:
    """WASB's training loss: cross-entropy that down-weights pixels the model already gets right."""
    p = predicted.sigmoid().clamp(1e-6, 1 - 1e-6)
    loss = (1 - p) ** 2 * target * p.log() + p**2 * (1 - target) * (1 - p).log()
    return -loss.mean()


def read_examples(video: Path, marks: dict[int, Position | None]):
    """For each marked frame: the three model-size frames it needs, and the mark in model pixels."""
    capture = cv2.VideoCapture(str(video))
    full_size = (
        int(capture.get(cv2.CAP_PROP_FRAME_WIDTH)),
        int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT)),
    )
    examples = []
    for frame, mark in sorted(marks.items()):
        frames = []
        for k in range(FRAMES_PER_INPUT):
            capture.set(cv2.CAP_PROP_POS_FRAMES, frame - k * FRAME_STEP)
            is_read, image = capture.read()
            if not is_read:
                raise ValueError(f"cannot read frame {frame - k * FRAME_STEP}")
            frames.append(cv2.resize(image, MODEL_INPUT_SIZE))
        examples.append((frames, to_model_pixels(mark, full_size) if mark else None))
    capture.release()
    return examples


def augment(frames: list[np.ndarray], position: Position | None, rng: random.Random):
    """Make each example look a little different every pass: mirror it, change the brightness."""
    if rng.random() < 0.5:
        frames = [np.ascontiguousarray(f[:, ::-1]) for f in frames]
        if position:
            position = (MODEL_INPUT_SIZE[0] - 1 - position[0], position[1])
    gain = rng.uniform(0.7, 1.3)
    frames = [np.clip(f.astype(np.float32) * gain, 0, 255).astype(np.uint8) for f in frames]
    return frames, position


def freeze_batch_norm(model: torch.nn.Module) -> None:
    """Keep the layers that normalise by batch statistics as they are: 4 frames are too few."""
    for module in model.modules():
        if isinstance(module, torch.nn.BatchNorm2d):
            module.eval()
            for parameter in module.parameters():
                parameter.requires_grad = False


def training_marks(labels: Labels) -> Labels:
    """The earliest two thirds of one video's marks; the rest stay back for testing."""
    train_frames, _ = split_by_time(list(labels))
    return {frame: labels[frame] for frame in train_frames}


def default_out(videos: list[Path]) -> Path:
    return Path("models") / f"wasb_{'_'.join(video.stem for video in videos)}.pt"


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("videos", type=Path, nargs="+", help="one or more videos with marks")
    parser.add_argument("--weights", type=Path, default=Path("models/wasb_tennis.pth.tar"))
    parser.add_argument("--out", type=Path, help="default: models/wasb_<video names>.pt")
    parser.add_argument("--epochs", type=int, default=EPOCHS)
    parser.add_argument("--device", default="cpu", help="cpu, cuda on Colab, mps on macOS 15+")
    args = parser.parse_args()

    examples = []
    for video in args.videos:
        labels = load_labels(Path("data/labels") / f"{video.stem}.csv")
        if not labels:
            raise SystemExit(f"no marks for {video.name} in data/labels/")
        marks = training_marks(labels)
        print(
            f"{video.name}: training on {len(marks)} of {len(labels)} marked frames "
            f"(up to frame {max(marks)}); the later {len(labels) - len(marks)} are for testing."
        )
        examples += read_examples(video, marks)
    out = args.out or default_out(args.videos)

    model = load_wasb(args.weights, args.device)
    model.train()
    freeze_batch_norm(model)
    optimiser = torch.optim.Adam(
        [p for p in model.parameters() if p.requires_grad], lr=LEARNING_RATE
    )
    rng = random.Random(0)
    torch.manual_seed(0)

    for epoch in range(1, args.epochs + 1):
        rng.shuffle(examples)
        total = 0.0
        for start in range(0, len(examples), BATCH_SIZE):
            batch = [augment(f, p, rng) for f, p in examples[start : start + BATCH_SIZE]]
            inputs = torch.stack([model_input(f) for f, _ in batch]).to(args.device)
            targets = torch.from_numpy(np.stack([target_heatmap(p) for _, p in batch]))
            predicted = model(inputs)[0][:, -1]
            loss = heatmap_loss(predicted, targets.to(args.device))
            optimiser.zero_grad()
            loss.backward()
            optimiser.step()
            total += loss.item() * len(batch)
        torch.save(model.state_dict(), out)
        print(f"Pass {epoch} of {args.epochs}: loss {total / len(examples):.5f}, saved {out}")


if __name__ == "__main__":
    main()
