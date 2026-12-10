import pytest

from tennis_tracker.score import summarise


def test_summarise_scores_ball_frames_and_counts_false_alarms():
    labels = {0: (100.0, 100.0), 2: (100.0, 100.0), 4: (100.0, 100.0), 6: None, 8: None}
    predictions = {0: (102.0, 100.0), 2: (110.0, 100.0), 4: None, 6: (5.0, 5.0), 8: None}

    summary = summarise(labels, predictions)

    assert summary.ball_frames == 3
    assert summary.no_ball_frames == 2
    assert summary.score_strict == pytest.approx(1 / 3)
    assert summary.score_model_size == pytest.approx(2 / 3)
    assert summary.false_alarms == 1


def test_summarise_needs_a_prediction_for_every_marked_frame():
    with pytest.raises(KeyError):
        summarise({0: None, 2: (1.0, 1.0)}, {0: None})
