import csv
import random
from pathlib import Path

from tennis_tracker.ball import Position

Labels = dict[int, Position | None]


def pick_frames(first: int, last: int, count: int, step: int = 2, seed: int = 0) -> list[int]:
    """Pick `count` frames between first and last, all multiples of step, sorted.

    The step matches how the model reads the video: every second frame of 60 fps footage.
    """
    candidates = range(-(-first // step) * step, last + 1, step)
    if count > len(candidates):
        raise ValueError(f"asked for {count} frames, but the range holds only {len(candidates)}")
    return sorted(random.Random(seed).sample(candidates, count))


def load_labels(path: str | Path) -> Labels:
    path = Path(path)
    if not path.exists():
        return {}
    with path.open(newline="") as file:
        return {
            int(row["frame"]): (float(row["x"]), float(row["y"])) if row["x"] else None
            for row in csv.DictReader(file)
        }


def save_labels(path: str | Path, labels: Labels) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(["frame", "x", "y"])
        for frame, position in sorted(labels.items()):
            writer.writerow([frame, *(position if position else ("", ""))])


def split_by_time(frames: list[int], test_share: float = 1 / 3) -> tuple[list[int], list[int]]:
    """Split frames into (train, test): the earliest frames train, the latest test.

    Splitting by time, not at random, keeps test frames out of the ball feeds used in training.
    """
    ordered = sorted(frames)
    cut = round(len(ordered) * (1 - test_share))
    return ordered[:cut], ordered[cut:]
