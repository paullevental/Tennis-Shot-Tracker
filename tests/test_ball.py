import numpy as np
import pytest

from tennis_tracker.ball import detection_recall, locate_ball


def test_locate_ball_returns_peak_as_x_y():
    heatmap = np.zeros((288, 512))
    heatmap[100, 200] = 0.9

    assert locate_ball(heatmap) == (200.0, 100.0)


def test_locate_ball_returns_centre_of_a_flat_topped_peak():
    heatmap = np.zeros((288, 512))
    heatmap[99:102, 199:202] = 0.9
    heatmap[10, 10] = 0.6

    assert locate_ball(heatmap) == (200.0, 100.0)


def test_locate_ball_returns_none_below_threshold():
    heatmap = np.full((288, 512), 0.1)

    assert locate_ball(heatmap) is None


def test_recall_counts_only_frames_with_a_labelled_ball():
    labelled = [(10.0, 10.0), (50.0, 50.0), None, (90.0, 90.0)]
    predicted = [(11.0, 11.0), None, (5.0, 5.0), (120.0, 90.0)]

    assert detection_recall(predicted, labelled) == pytest.approx(1 / 3)


def test_recall_rejects_mismatched_lengths():
    with pytest.raises(ValueError, match="predictions"):
        detection_recall([None], [None, None])


def test_recall_rejects_labels_without_any_ball():
    with pytest.raises(ValueError, match="no labelled frames"):
        detection_recall([None, None], [None, None])
