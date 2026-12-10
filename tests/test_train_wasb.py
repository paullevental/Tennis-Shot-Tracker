import random
from pathlib import Path

import numpy as np
import pytest
import torch

from tennis_tracker.train_wasb import (
    augment,
    default_out,
    heatmap_loss,
    target_heatmap,
    training_marks,
)
from tennis_tracker.wasb import MODEL_INPUT_SIZE, model_input, to_full_pixels, to_model_pixels


def test_target_heatmap_marks_a_small_disc_on_the_ball():
    heatmap = target_heatmap((100.0, 50.0))

    assert heatmap.shape == (MODEL_INPUT_SIZE[1], MODEL_INPUT_SIZE[0])
    assert heatmap[50, 100] == 1
    assert heatmap[50, 102] == 1
    assert heatmap[50, 103] == 0
    assert heatmap.sum() == 21


def test_target_heatmap_is_centred_on_the_mark_not_rounded_down():
    heatmap = target_heatmap((100.7, 50.7))

    ys, xs = np.nonzero(heatmap)
    assert xs.mean() == pytest.approx(100.7, abs=0.3)
    assert ys.mean() == pytest.approx(50.7, abs=0.3)


def test_target_heatmap_is_empty_without_a_ball():
    assert target_heatmap(None).sum() == 0


def test_loss_is_lower_when_the_model_points_at_the_ball():
    target = torch.from_numpy(target_heatmap((100.0, 50.0)))[None]
    right = torch.where(target > 0, 10.0, -10.0)
    wrong = torch.where(target > 0, -10.0, 10.0)

    assert heatmap_loss(right, target) < heatmap_loss(wrong, target)


def test_mirroring_moves_the_ball_with_the_picture():
    frame = np.zeros((MODEL_INPUT_SIZE[1], MODEL_INPUT_SIZE[0], 3), dtype=np.uint8)
    frame[50, 100] = 200
    rng = random.Random()
    rng.random = lambda: 0.0

    frames, position = augment([frame], (100.0, 50.0), rng)

    x, y = int(position[0]), int(position[1])
    assert frames[0][y, x].max() > 0


def test_pixel_conversion_round_trips():
    full = (1920, 1080)

    assert to_full_pixels(to_model_pixels((365.9, 450.1), full), full) == pytest.approx(
        (365.9, 450.1)
    )


def test_model_input_stacks_three_frames_oldest_first():
    frames = [np.full((1080, 1920, 3), value, dtype=np.uint8) for value in (30, 20, 10)]

    stacked = model_input(frames)

    assert stacked.shape == (9, MODEL_INPUT_SIZE[1], MODEL_INPUT_SIZE[0])
    assert stacked[0, 0, 0] < stacked[3, 0, 0] < stacked[6, 0, 0]


def test_training_marks_are_the_earliest_two_thirds_of_one_video():
    labels = {frame: (1.0, 2.0) for frame in range(0, 300, 2)}

    marks = training_marks(labels)

    assert len(marks) == 100
    assert max(marks) < min(set(labels) - set(marks))


def test_default_out_names_every_video():
    videos = [Path("data/raw/IMG_1373.MOV"), Path("data/raw/IMG_1384.MOV")]

    assert default_out(videos) == Path("models/wasb_IMG_1373_IMG_1384.pt")
