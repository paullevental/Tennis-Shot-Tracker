import numpy as np
import pytest

from tennis_tracker.court import (
    COURT_CORNERS_M,
    COURT_LENGTH_M,
    SINGLES_WIDTH_M,
    compute_homography,
    court_to_pixels,
    pixels_to_court,
)

CORNERS_PX = np.array([[300, 900], [1600, 900], [1150, 300], [750, 300]], dtype=np.float32)


def test_corners_map_to_court_metres():
    homography = compute_homography(CORNERS_PX)

    np.testing.assert_allclose(pixels_to_court(CORNERS_PX, homography), COURT_CORNERS_M, atol=1e-3)


def test_court_centre_round_trips_through_pixels():
    homography = compute_homography(CORNERS_PX)
    centre_m = np.array([[SINGLES_WIDTH_M / 2, COURT_LENGTH_M / 2]])

    round_trip = pixels_to_court(court_to_pixels(centre_m, homography), homography)

    np.testing.assert_allclose(round_trip, centre_m, atol=1e-3)


def test_rejects_wrong_number_of_corners():
    with pytest.raises(ValueError, match="expected 4"):
        compute_homography(CORNERS_PX[:3])
