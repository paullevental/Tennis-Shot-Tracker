import pytest

from tennis_tracker.labels import load_labels, pick_frames, save_labels, split_by_time


def test_pick_frames_returns_sorted_unique_frames_on_the_step():
    frames = pick_frames(first=100, last=1000, count=50, step=2)

    assert len(frames) == 50
    assert frames == sorted(set(frames))
    assert all(100 <= f <= 1000 and f % 2 == 0 for f in frames)


def test_pick_frames_is_repeatable():
    assert pick_frames(0, 5000, 20) == pick_frames(0, 5000, 20)


def test_pick_frames_rejects_more_frames_than_the_range_holds():
    with pytest.raises(ValueError, match="only"):
        pick_frames(first=0, last=10, count=20, step=2)


def test_labels_round_trip_including_frames_without_a_ball(tmp_path):
    path = tmp_path / "labels.csv"
    labels = {4210: (1033.5, 388.0), 4212: None}

    save_labels(path, labels)

    assert load_labels(path) == labels


def test_load_labels_returns_empty_when_no_file_yet(tmp_path):
    assert load_labels(tmp_path / "missing.csv") == {}


def test_split_by_time_puts_the_latest_frames_in_test():
    train, test = split_by_time([8, 2, 6, 4, 0, 10])

    assert train == [0, 2, 4, 6]
    assert test == [8, 10]
