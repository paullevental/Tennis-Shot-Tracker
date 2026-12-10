"""Run the pretrained TrackNet ball model.

The weights and the network's code both live in models/ (see docs/built/ball-model.md).
The code has no licence, so it is loaded from there rather than copied into src/.
"""

import importlib.util
from pathlib import Path

import cv2
import numpy as np
import torch

from tennis_tracker.ball import Position, locate_ball

MODEL_INPUT_SIZE = (640, 360)
FRAME_STEP = 2
FRAMES_PER_INPUT = 3


def load_tracknet(
    weights_path: str | Path, code_path: str | Path, device: str = "cpu"
) -> torch.nn.Module:
    spec = importlib.util.spec_from_file_location("tracknet_model", code_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    model = module.BallTrackerNet()
    model.load_state_dict(torch.load(weights_path, map_location="cpu", weights_only=True))
    return model.to(device).eval()


def predict_position(
    model: torch.nn.Module, frames_bgr: list[np.ndarray], device: str = "cpu"
) -> Position | None:
    """Ball position in full-frame pixels, or None.

    frames_bgr: the current frame, then FRAME_STEP earlier, then 2 * FRAME_STEP earlier,
    at full size and in BGR order, as OpenCV reads them.
    """
    width, height = MODEL_INPUT_SIZE
    stacked = np.concatenate([cv2.resize(frame, (width, height)) for frame in frames_bgr], axis=2)
    model_input = torch.from_numpy(stacked.transpose(2, 0, 1)[None].astype(np.float32) / 255)
    with torch.no_grad():
        brightness = model(model_input.to(device)).argmax(dim=1).reshape(height, width)
    position = locate_ball(brightness.cpu().numpy() / 255)
    if position is None:
        return None
    full_height, full_width = frames_bgr[0].shape[:2]
    x_scale, y_scale = full_width / width, full_height / height
    return (position[0] + 0.5) * x_scale - 0.5, (position[1] + 0.5) * y_scale - 0.5
