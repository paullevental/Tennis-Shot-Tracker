import cv2
import numpy as np
import pytest

from tennis_tracker.video import crop_and_resize, iter_frames, read_video_info

FRAME_WIDTH = 64
FRAME_HEIGHT = 48
FRAME_COUNT = 5


@pytest.fixture
def video_path(tmp_path):
    path = tmp_path / "clip.avi"
    writer = cv2.VideoWriter(
        str(path), cv2.VideoWriter_fourcc(*"MJPG"), 30, (FRAME_WIDTH, FRAME_HEIGHT)
    )
    for _ in range(FRAME_COUNT):
        writer.write(np.zeros((FRAME_HEIGHT, FRAME_WIDTH, 3), dtype=np.uint8))
    writer.release()
    return path


def test_read_video_info(video_path):
    info = read_video_info(video_path)

    assert (info.width, info.height, info.frame_count) == (FRAME_WIDTH, FRAME_HEIGHT, FRAME_COUNT)


def test_iter_frames_starts_at_requested_frame(video_path):
    frames = list(iter_frames(video_path, start_frame=2))

    assert len(frames) == FRAME_COUNT - 2
    assert frames[0].shape == (FRAME_HEIGHT, FRAME_WIDTH, 3)


def test_missing_video_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        read_video_info(tmp_path / "missing.mp4")


def test_crop_and_resize_output_size():
    frame = np.zeros((1080, 1920, 3), dtype=np.uint8)

    resized = crop_and_resize(frame, (100, 200, 1124, 776), (512, 288))

    assert resized.shape == (288, 512, 3)


def test_crop_outside_frame_raises():
    frame = np.zeros((100, 100, 3), dtype=np.uint8)

    with pytest.raises(ValueError, match="outside the frame"):
        crop_and_resize(frame, (0, 0, 200, 50), (10, 10))
