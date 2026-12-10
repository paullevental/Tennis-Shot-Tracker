"""Score the ball model against your hand marks.

    python -m tennis_tracker.score data/raw/IMG_1373.MOV
    python -m tennis_tracker.score data/raw/IMG_1373.MOV --model wasb --frames test

Runs the model only on the frames you marked (plus the two frames before each),
saves its answers to data/predictions/<video>_<weights>.csv, and prints the score.
--frames test scores only the latest third of your marks, the ones train_wasb never sees.
Answers already saved are reused, so a stopped run carries on where it left off.
"""

import argparse
from dataclasses import dataclass
from pathlib import Path

import cv2

from tennis_tracker import tracknet, wasb
from tennis_tracker.ball import MATCH_DISTANCE_PX, detection_recall
from tennis_tracker.labels import Labels, load_labels, save_labels, split_by_time
from tennis_tracker.tracknet import FRAME_STEP, FRAMES_PER_INPUT, MODEL_INPUT_SIZE

SAVE_EVERY = 10
DEFAULT_WEIGHTS = {
    "tracknet": Path("models/tracknet_yastrebksv.pt"),
    "wasb": Path("models/wasb_tennis.pth.tar"),
}


@dataclass(frozen=True)
class Summary:
    ball_frames: int
    no_ball_frames: int
    score_strict: float
    score_model_size: float
    model_size_px: float
    false_alarms: int


def summarise(labels: Labels, predictions: Labels, video_width: int = 1920) -> Summary:
    """Compare the model's answers with the hand marks, frame by frame."""
    frames = sorted(labels)
    marked = [labels[f] for f in frames]
    predicted = [predictions[f] for f in frames]
    model_size_px = MATCH_DISTANCE_PX * video_width / MODEL_INPUT_SIZE[0]
    no_ball = [p for m, p in zip(marked, predicted, strict=True) if m is None]
    return Summary(
        ball_frames=len(frames) - len(no_ball),
        no_ball_frames=len(no_ball),
        score_strict=detection_recall(predicted, marked),
        score_model_size=detection_recall(predicted, marked, model_size_px),
        model_size_px=model_size_px,
        false_alarms=sum(p is not None for p in no_ball),
    )


def read_bgr(capture: cv2.VideoCapture, frame: int):
    capture.set(cv2.CAP_PROP_POS_FRAMES, frame)
    is_read, frame_bgr = capture.read()
    if not is_read:
        raise ValueError(f"cannot read frame {frame}")
    return frame_bgr


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("video", type=Path)
    parser.add_argument("--labels", type=Path, help="default: data/labels/<video name>.csv")
    parser.add_argument("--predictions", type=Path, help="default: data/predictions/<name>.csv")
    parser.add_argument("--model", choices=["tracknet", "wasb"], default="tracknet")
    parser.add_argument("--weights", type=Path, help="default: the pretrained weights in models/")
    parser.add_argument(
        "--model-code", type=Path, default=Path("models/tracknet_yastrebksv_model.py")
    )
    parser.add_argument("--frames", choices=["all", "train", "test"], default="all")
    parser.add_argument("--device", default="cpu", help="cpu, or mps on macOS 15 and later")
    args = parser.parse_args()

    weights = args.weights or DEFAULT_WEIGHTS[args.model]
    labels_path = args.labels or Path("data/labels") / f"{args.video.stem}.csv"
    predictions_path = (
        args.predictions or Path("data/predictions") / f"{args.video.stem}_{weights.stem}.csv"
    )
    labels = load_labels(labels_path)
    if not labels:
        raise SystemExit(f"No hand marks in {labels_path}. Run tennis_tracker.label_tool first.")
    if args.frames != "all":
        train, test = split_by_time(list(labels))
        labels = {f: labels[f] for f in (train if args.frames == "train" else test)}

    predictions = load_labels(predictions_path)
    todo = [f for f in sorted(labels) if f not in predictions]
    capture = cv2.VideoCapture(str(args.video))
    video_width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH))
    if todo:
        print(f"Running the model on {len(todo)} frames...")
        if args.model == "wasb":
            model, predict = wasb.load_wasb(weights, args.device), wasb.predict_position
        else:
            model = tracknet.load_tracknet(weights, args.model_code, args.device)
            predict = tracknet.predict_position
        for done, frame in enumerate(todo, start=1):
            frames = [read_bgr(capture, frame - k * FRAME_STEP) for k in range(FRAMES_PER_INPUT)]
            predictions[frame] = predict(model, frames, args.device)
            if done % SAVE_EVERY == 0 or done == len(todo):
                save_labels(predictions_path, predictions)
                print(f"  {done} of {len(todo)}")
    capture.release()

    s = summarise(labels, predictions, video_width)
    print(f"""
Model: {args.model}, weights {weights}, frames: {args.frames}
Marked frames: {len(labels)}
  with a ball in play: {s.ball_frames}
  with no ball in play: {s.no_ball_frames}

Score: share of ball frames where the model was close enough to your mark
  within {MATCH_DISTANCE_PX:g} px (the current rule): {s.score_strict:.0%}
  within {s.model_size_px:g} px ({MATCH_DISTANCE_PX:g} px at TrackNet's own size): \
{s.score_model_size:.0%}

False alarms: the model saw a ball in {s.false_alarms} of {s.no_ball_frames} no-ball frames""")


if __name__ == "__main__":
    main()
