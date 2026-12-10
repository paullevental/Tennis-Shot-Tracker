"""Run the WASB ball model (github.com/nttcom/WASB-SBDT, MIT licence).

See docs/built/ball-model.md. The network is in wasb_hrnet.py; the tennis weights are in models/.
"""

from pathlib import Path

import cv2
import numpy as np
import torch

from tennis_tracker.ball import Position, locate_ball
from tennis_tracker.wasb_hrnet import HRNet

MODEL_INPUT_SIZE = (512, 288)
FRAME_STEP = 2
FRAMES_PER_INPUT = 3
IMAGENET_MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
IMAGENET_STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)


def _stage(branches: int, block: str, blocks: list[int], channels: list[int]) -> dict:
    return {
        "NUM_MODULES": 1,
        "NUM_BRANCHES": branches,
        "BLOCK": block,
        "NUM_BLOCKS": blocks,
        "NUM_CHANNELS": channels,
        "FUSE_METHOD": "SUM",
    }


CONFIG = {
    "frames_in": FRAMES_PER_INPUT,
    "frames_out": FRAMES_PER_INPUT,
    "out_scales": [0],
    "MODEL": {
        "EXTRA": {
            "FINAL_CONV_KERNEL": 1,
            "PRETRAINED_LAYERS": ["*"],
            "STEM": {"INPLANES": 64, "STRIDES": [1, 1]},
            "STAGE1": _stage(1, "BOTTLENECK", [1], [32]),
            "STAGE2": _stage(2, "BASIC", [2, 2], [16, 32]),
            "STAGE3": _stage(3, "BASIC", [2, 2, 2], [16, 32, 64]),
            "STAGE4": _stage(4, "BASIC", [2, 2, 2, 2], [16, 32, 64, 128]),
            "DECONV": {"NUM_DECONVS": 0, "KERNEL_SIZE": [], "NUM_BASIC_BLOCKS": 2},
        }
    },
}


def load_wasb(weights_path: str | Path, device: str = "cpu") -> torch.nn.Module:
    """Load WASB weights: either the published checkpoint or a state dict saved by train_wasb."""
    model = HRNet(CONFIG)
    saved = torch.load(weights_path, map_location="cpu", weights_only=True)
    model.load_state_dict(saved.get("model_state_dict", saved))
    return model.to(device).eval()


def model_input(frames_bgr: list[np.ndarray]) -> torch.Tensor:
    """Turn frames (current first, as full-size BGR) into one 9-channel input, oldest first."""
    channels = []
    for frame in reversed(frames_bgr):
        rgb = cv2.cvtColor(cv2.resize(frame, MODEL_INPUT_SIZE), cv2.COLOR_BGR2RGB)
        channels.append((rgb.astype(np.float32) / 255 - IMAGENET_MEAN) / IMAGENET_STD)
    return torch.from_numpy(np.concatenate(channels, axis=2).transpose(2, 0, 1))


def to_model_pixels(position: Position, full_size: tuple[int, int]) -> Position:
    scale_x, scale_y = (m / f for m, f in zip(MODEL_INPUT_SIZE, full_size, strict=True))
    return (position[0] + 0.5) * scale_x - 0.5, (position[1] + 0.5) * scale_y - 0.5


def to_full_pixels(position: Position, full_size: tuple[int, int]) -> Position:
    scale_x, scale_y = (f / m for m, f in zip(MODEL_INPUT_SIZE, full_size, strict=True))
    return (position[0] + 0.5) * scale_x - 0.5, (position[1] + 0.5) * scale_y - 0.5


def predict_position(
    model: torch.nn.Module, frames_bgr: list[np.ndarray], device: str = "cpu"
) -> Position | None:
    """Ball position in full-frame pixels, or None.

    frames_bgr: the current frame, then FRAME_STEP earlier, then 2 * FRAME_STEP earlier,
    at full size and in BGR order, as OpenCV reads them.
    """
    with torch.no_grad():
        heatmaps = model(model_input(frames_bgr)[None].to(device))[0].sigmoid()
    position = locate_ball(heatmaps[0, -1].cpu().numpy())
    if position is None:
        return None
    full_height, full_width = frames_bgr[0].shape[:2]
    return to_full_pixels(position, (full_width, full_height))
