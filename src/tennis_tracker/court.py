import cv2
import numpy as np

SINGLES_WIDTH_M = 8.23
COURT_LENGTH_M = 23.77

# Origin at the near-left singles corner; x runs across the court, y towards the far baseline.
COURT_CORNERS_M = np.array(
    [
        [0.0, 0.0],
        [SINGLES_WIDTH_M, 0.0],
        [SINGLES_WIDTH_M, COURT_LENGTH_M],
        [0.0, COURT_LENGTH_M],
    ],
    dtype=np.float32,
)


def compute_homography(corners_px: np.ndarray) -> np.ndarray:
    """Pixel-to-metre homography. Corners: near-left, near-right, far-right, far-left."""
    corners = np.asarray(corners_px, dtype=np.float32)
    if corners.shape != (4, 2):
        raise ValueError(f"expected 4 (x, y) corners, got shape {corners.shape}")
    return cv2.getPerspectiveTransform(corners, COURT_CORNERS_M)


def _apply_homography(points: np.ndarray, homography: np.ndarray) -> np.ndarray:
    points_array = np.asarray(points, dtype=np.float32).reshape(-1, 1, 2)
    return cv2.perspectiveTransform(points_array, homography).reshape(-1, 2)


def pixels_to_court(points_px: np.ndarray, homography: np.ndarray) -> np.ndarray:
    return _apply_homography(points_px, homography)


def court_to_pixels(points_m: np.ndarray, homography: np.ndarray) -> np.ndarray:
    return _apply_homography(points_m, np.linalg.inv(homography))
