from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np


@dataclass(frozen=True)
class VideoInfo:
    fps: float
    width: int
    height: int
    frame_count: int


def _open_video(path: str | Path) -> cv2.VideoCapture:
    capture = cv2.VideoCapture(str(path))
    if not capture.isOpened():
        raise FileNotFoundError(f"cannot open video: {path}")
    return capture


def read_video_info(path: str | Path) -> VideoInfo:
    capture = _open_video(path)
    try:
        return VideoInfo(
            fps=capture.get(cv2.CAP_PROP_FPS),
            width=int(capture.get(cv2.CAP_PROP_FRAME_WIDTH)),
            height=int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT)),
            frame_count=int(capture.get(cv2.CAP_PROP_FRAME_COUNT)),
        )
    finally:
        capture.release()


def iter_frames(path: str | Path, start_frame: int = 0) -> Iterator[np.ndarray]:
    """Yield frames as RGB arrays, starting at start_frame."""
    capture = _open_video(path)
    try:
        capture.set(cv2.CAP_PROP_POS_FRAMES, start_frame)
        while True:
            is_read, frame_bgr = capture.read()
            if not is_read:
                return
            yield cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
    finally:
        capture.release()


def crop_and_resize(
    frame: np.ndarray,
    crop_box: tuple[int, int, int, int],
    output_size: tuple[int, int],
) -> np.ndarray:
    """Crop to (x0, y0, x1, y1), then resize to (width, height)."""
    x0, y0, x1, y1 = crop_box
    if not (0 <= x0 < x1 <= frame.shape[1] and 0 <= y0 < y1 <= frame.shape[0]):
        raise ValueError(f"crop box {crop_box} is outside the frame {frame.shape[1::-1]}")
    return cv2.resize(frame[y0:y1, x0:x1], output_size, interpolation=cv2.INTER_AREA)
