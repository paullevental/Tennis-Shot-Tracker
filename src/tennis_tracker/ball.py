from collections.abc import Sequence

import cv2
import numpy as np

DETECTION_THRESHOLD = 0.5
MATCH_DISTANCE_PX = 4.0

Position = tuple[float, float]


def locate_ball(heatmap: np.ndarray, threshold: float = DETECTION_THRESHOLD) -> Position | None:
    """Return the (x, y) centre of the bright patch holding the heatmap peak.

    Returns None if the peak is below threshold. Using the patch centre rather than the
    single brightest pixel matters when the peak is flat-topped.
    """
    peak_y, peak_x = np.unravel_index(np.argmax(heatmap), heatmap.shape)
    if heatmap[peak_y, peak_x] < threshold:
        return None
    bright = (heatmap >= threshold).astype(np.uint8)
    _, patches, _, centres = cv2.connectedComponentsWithStats(bright)
    centre_x, centre_y = centres[patches[peak_y, peak_x]]
    return float(centre_x), float(centre_y)


def detection_recall(
    predicted: Sequence[Position | None],
    labelled: Sequence[Position | None],
    max_distance_px: float = MATCH_DISTANCE_PX,
) -> float:
    """Share of frames with a labelled ball where the prediction lands within max_distance_px."""
    if len(predicted) != len(labelled):
        raise ValueError(f"{len(predicted)} predictions for {len(labelled)} labelled frames")

    frames_with_ball = [
        (prediction, label)
        for prediction, label in zip(predicted, labelled, strict=True)
        if label is not None
    ]
    if not frames_with_ball:
        raise ValueError("no labelled frames contain a ball")

    matched = sum(
        1
        for prediction, label in frames_with_ball
        if prediction is not None and np.hypot(*np.subtract(prediction, label)) <= max_distance_px
    )
    return matched / len(frames_with_ball)
