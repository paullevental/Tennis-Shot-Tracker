import numpy as np
import torch

from tennis_tracker.tracknet import MODEL_INPUT_SIZE, predict_position

WIDTH, HEIGHT = MODEL_INPUT_SIZE


class StubModel(torch.nn.Module):
    """Answers like TrackNet: one score per brightness level (256) per pixel."""

    def __init__(self, ball_at: tuple[int, int] | None):
        super().__init__()
        self.ball_at = ball_at

    def forward(self, x):
        assert x.shape == (1, 9, HEIGHT, WIDTH)
        scores = torch.zeros(1, 256, HEIGHT, WIDTH)
        scores[0, 0] = 1.0
        if self.ball_at:
            x_px, y_px = self.ball_at
            scores[0, 255, y_px, x_px] = 2.0
        return scores.reshape(1, 256, -1)


def frames(width=1280, height=720):
    return [np.zeros((height, width, 3), dtype=np.uint8) for _ in range(3)]


def test_predict_position_scales_back_to_the_full_frame():
    # 1280 is twice the model's 640, so model pixel 100 covers video pixels 200-201.
    assert predict_position(StubModel(ball_at=(100, 50)), frames()) == (200.5, 100.5)


def test_predict_position_returns_none_without_a_ball():
    assert predict_position(StubModel(ball_at=None), frames()) is None
