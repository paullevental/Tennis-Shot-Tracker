# Documentation

This folder says what exists and what is still to do. The overall design lives in
`Tennis Shot Tracker — Architecture Plan.md` at the project root.

- `built/`: one page per working piece. Each says what it does, how to run it, and its limits.
  - [Video and court](built/video-and-court.md): reading frames, and turning pixels into metres.
  - [Ball models](built/ball-model.md): the ready-made TrackNet and WASB models and how they are run.
  - [Hand-marking tool](built/hand-marking-tool.md): a window for clicking the real ball position.
  - [Scoring](built/scoring.md): compares the model's answers with your marks.
  - [How WASB works](built/how-wasb-works.md): the ball model step by step, idea and code.
  - [Retraining](built/retraining.md): teaches WASB your camera view from your marks.
- [to-build.md](to-build.md): what is still missing, in the order it is needed.

**Keeping it current.** When something gets built, add a page to `built/` and remove it from
`to-build.md`. When a page and the code disagree, the code is right: fix the page.
