# Video and court

Two small modules that everything else uses: one reads frames out of a video, the other
turns a pixel on screen into a position on the court in metres.

## Reading video: `src/tennis_tracker/video.py`

- `read_video_info(path)` gives frame rate, width, height and number of frames.
- `iter_frames(path, start_frame)` hands out frames one by one, in **RGB** colour order.
  OpenCV itself, and the ball model, use **BGR** order. Code that feeds the model reads
  frames with OpenCV directly instead.
- `crop_and_resize(frame, box, size)` cuts out a box and shrinks it.

## Pixels to metres: `src/tennis_tracker/court.py`

A *homography* is a formula that maps points in a flat plane seen at an angle (the court in
the video) to the same plane seen from straight above (a court diagram in metres). It is
worked out from four known points: the four singles corners.

- `compute_homography(corners_px)` works out the formula from the four corners' pixels.
- `pixels_to_court(points, homography)` turns pixels into metres.
  `court_to_pixels(points, homography)` goes the other way, for drawing on the video.
- `COURT_CORNERS_M` holds the corners in metres: the singles court is 8.23 m wide and
  23.77 m long.
- Court coordinates are metres. (0, 0) is the near-left singles corner, x runs across the
  court and y runs towards the far baseline.
- Corners always go in this order: near-left, near-right, far-right, far-left.

## Limits

- Calibration needs all four singles corners visible. In `IMG_1373.MOV`, the near-left corner
  is outside the frame, so the court mapping can't be done for that video as is.
  See [to-build.md](../to-build.md).
