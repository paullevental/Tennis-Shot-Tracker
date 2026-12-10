"""Mark the ball in play by hand, one frame at a time.

    python -m tennis_tracker.label_tool data/raw/IMG_1373.MOV
    python -m tennis_tracker.label_tool data/raw/IMG_1373.MOV --recheck

Click the ball in play          save its position, go to the next frame
n                               no ball in play (hidden, out of shot, between feeds)
space                           flick to the frame 2 earlier and back, to spot what moves
u                               undo: go back one frame
o / h                           zoom to a box / zoom back out (matplotlib's own keys)

Ignore balls lying still on the court. Every answer is saved at once,
so you can close the window and carry on later.

--recheck goes back through every frame marked "no ball". A red circle shows where a model
saw a ball, if one did. Click the ball if there is one, or press n to keep "no ball".
"""

import argparse
from pathlib import Path

import cv2
import matplotlib.pyplot as plt

from tennis_tracker.labels import Labels, load_labels, pick_frames, save_labels
from tennis_tracker.video import read_video_info

LOOK_BACK = 2


def read_rgb(capture: cv2.VideoCapture, frame: int):
    capture.set(cv2.CAP_PROP_POS_FRAMES, frame)
    is_read, frame_bgr = capture.read()
    if not is_read:
        raise ValueError(f"cannot read frame {frame}")
    return cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)


def model_guesses(video: Path) -> dict[int, list]:
    """Every ball position any saved model answer gives, by frame."""
    guesses: dict[int, list] = {}
    for path in sorted(Path("data/predictions").glob(f"{video.stem}_*.csv")):
        for frame, position in load_labels(path).items():
            if position:
                guesses.setdefault(frame, []).append(position)
    return guesses


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("video", type=Path)
    parser.add_argument("--count", type=int, default=300, help="frames to mark")
    parser.add_argument("--start-s", type=float, default=30, help="skip the setup at the start")
    parser.add_argument("--labels", type=Path, help="default: data/labels/<video name>.csv")
    parser.add_argument("--recheck", action="store_true", help='recheck "no ball" frames')
    args = parser.parse_args()

    labels_path = args.labels or Path("data/labels") / f"{args.video.stem}.csv"
    info = read_video_info(args.video)
    labels = load_labels(labels_path)
    guesses = model_guesses(args.video) if args.recheck else {}
    if args.recheck:
        frames = [f for f in sorted(labels) if labels[f] is None]
        todo = list(frames)
    else:
        frames = pick_frames(int(args.start_s * info.fps), info.frame_count - 1, args.count)
        todo = [f for f in frames if f not in labels]
    before: Labels = {f: labels[f] for f in frames if f in labels}
    done: list[int] = []
    if not todo:
        print(f"All {len(frames)} frames are already marked in {labels_path}")
        return

    capture = cv2.VideoCapture(str(args.video))
    figure, axes = plt.subplots(figsize=(16, 9))
    figure.subplots_adjust(left=0.01, right=0.99, top=0.95, bottom=0.01)
    axes.set_axis_off()
    image = axes.imshow(read_rgb(capture, todo[0]))
    (hints,) = axes.plot([], [], "o", markersize=30, markerfacecolor="none", color="red")
    state = {"current": None, "earlier": None, "showing_earlier": False}

    def show(frame: int) -> None:
        state["current"] = read_rgb(capture, frame)
        state["earlier"] = read_rgb(capture, frame - LOOK_BACK)
        state["showing_earlier"] = False
        image.set_data(state["current"])
        hints.set_data(*zip(*guesses[frame], strict=True) if frame in guesses else ([], []))
        marked = len(frames) - len(todo)
        verb = "rechecked" if args.recheck else "marked"
        axes.set_title(
            f"frame {frame}   ({marked} of {len(frames)} {verb})   "
            "click = ball   n = no ball   space = flick   u = undo"
        )
        figure.canvas.draw_idle()

    def record(position) -> None:
        frame = todo.pop(0)
        labels[frame] = position
        save_labels(labels_path, labels)
        done.append(frame)
        if todo:
            show(todo[0])
        else:
            changed = sum(labels[f] != before.get(f) for f in frames)
            print(f"Done: {len(frames)} frames in {labels_path}, {changed} changed")
            plt.close(figure)

    def on_click(event) -> None:
        zooming = figure.canvas.toolbar is not None and figure.canvas.toolbar.mode
        if event.inaxes is axes and event.button == 1 and not zooming:
            record((round(event.xdata, 1), round(event.ydata, 1)))

    def on_key(event) -> None:
        if event.key == "n":
            record(None)
        elif event.key == " ":
            state["showing_earlier"] = not state["showing_earlier"]
            image.set_data(state["earlier"] if state["showing_earlier"] else state["current"])
            figure.canvas.draw_idle()
        elif event.key == "u" and done:
            frame = done.pop()
            if frame in before:
                labels[frame] = before[frame]
            else:
                del labels[frame]
            save_labels(labels_path, labels)
            todo.insert(0, frame)
            show(frame)

    figure.canvas.mpl_connect("button_press_event", on_click)
    figure.canvas.mpl_connect("key_press_event", on_key)
    show(todo[0])
    plt.show()
    capture.release()


if __name__ == "__main__":
    main()
