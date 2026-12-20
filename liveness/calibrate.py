"""liveness/calibrate.py - guided recording of your liveness numbers (Member 4).

It shows a prompt on the camera window ("Blink several times", "Turn your head LEFT"...),
records the numbers from liveness/metrics.py for each step, and at the end prints
a summary and saves it to data/calibration_<date-time>.txt.

Run from the repo root:   python -m liveness.calibrate
(or just double-click run_calibration.bat)
"""
import time
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np

from face.camera import open_camera, read_frame
from face.detect import get_landmarks
from liveness import detectors as det
from liveness.metrics import all_metrics

GET_READY_SECONDS = 3
STEPS = [
    # (key, what to tell the user, seconds to record)
    ("straight", "Look STRAIGHT at the camera, eyes open", 3),
    ("blink", "BLINK several times", 5),
    ("mouth", "OPEN your mouth WIDE and hold", 3),
    ("left", "Turn a LITTLE to YOUR LEFT (keep both eyes in view)", 3),
    ("right", "Turn a LITTLE to YOUR RIGHT (keep both eyes in view)", 3),
    ("up", "Look UP and hold", 3),
    ("down", "Look DOWN and hold", 3),
]

OUT_DIR = Path(__file__).resolve().parent.parent / "data"


def _show(cap, title, line1, line2, colour):
    """Read a frame, show it mirrored with two lines of text, return (frame, metrics, landmarks)."""
    frame = read_frame(cap)
    lm = get_landmarks(frame)
    metrics = all_metrics(lm, frame.shape) if lm is not None else None
    view = cv2.flip(frame, 1)
    cv2.rectangle(view, (0, 0), (view.shape[1], 80), (0, 0, 0), -1)
    cv2.putText(view, line1, (10, 32), cv2.FONT_HERSHEY_SIMPLEX, 0.8, colour, 2)
    cv2.putText(view, line2, (10, 66), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (255, 255, 255), 2)
    if metrics is None:
        cv2.putText(view, "No face seen - look at the camera", (10, view.shape[0] - 20),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 255), 2)
    cv2.imshow(title, view)
    if cv2.waitKey(1) & 0xFF == ord("q"):
        raise KeyboardInterrupt
    return frame, metrics, lm


def save_snapshot(frame, lm, metrics, path):
    """Save the raw (not mirrored) camera frame with the nose and cheek points marked.

    Used to check which way the head turned. Stays on this laptop: data/ is not uploaded.
    """
    img = frame.copy()
    h, w = img.shape[:2]
    for idx, colour in ((1, (0, 0, 255)), (234, (255, 0, 0)), (454, (0, 255, 0))):
        x, y = int(lm[idx][0] * w), int(lm[idx][1] * h)
        cv2.circle(img, (x, y), 6, colour, -1)
        cv2.putText(img, str(idx), (x + 8, y), cv2.FONT_HERSHEY_SIMPLEX, 0.6, colour, 2)
    cv2.putText(img, f"yaw {metrics['yaw']:.3f}  pitch {metrics['pitch']:.3f}", (10, h - 15),
                cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)
    path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(path), img)


def wait_for_face(cap, title, seconds_needed=1.5):
    """Don't start until a face has been seen continuously for a moment."""
    seen_since = None
    while True:
        _, m, _ = _show(cap, title, "Sit in front of the camera and look at it",
                     "Waiting for your face...", (0, 255, 255))
        if m is None:
            seen_since = None
        elif seen_since is None:
            seen_since = time.monotonic()
        elif time.monotonic() - seen_since >= seconds_needed:
            return


def record(cap, title="FaceLock calibration (press q to stop)", stamp="snap"):
    data = {}
    wait_for_face(cap, title)
    for n, (key, text, seconds) in enumerate(STEPS, 1):
        end = time.monotonic() + GET_READY_SECONDS
        while (left := end - time.monotonic()) > 0:
            _show(cap, title, f"Step {n}/{len(STEPS)}: {text}", f"Get ready... {left:.0f}", (0, 255, 255))
        samples = []
        saved = False
        end = time.monotonic() + seconds
        while (left := end - time.monotonic()) > 0:
            frame, m, lm = _show(cap, title, f"Step {n}/{len(STEPS)}: {text}", f"Recording... {left:.1f}s",
                                 (0, 255, 0))
            if m is not None:
                samples.append(m)
                if not saved and left < seconds / 2:  # one picture from the middle of the step
                    save_snapshot(frame, lm, m, OUT_DIR / "snapshots" / f"{stamp}_{n}_{key}.jpg")
                    saved = True
        data[key] = samples
    return data


def _col(samples, k):
    return np.array([s[k] for s in samples], dtype=float)


def summarise(data):
    """Turn the raw samples into readings and threshold advice. Returns text."""
    lines = []
    missing = [k for k, v in data.items() if len(v) < 5]
    if missing:
        lines.append(f"WARNING: face not seen enough during: {', '.join(missing)} - results may be wrong.")

    def med(key, k):
        return float(np.median(_col(data[key], k))) if data[key] else float("nan")

    eye_open = med("straight", "eye")
    eye_min = float(np.percentile(_col(data["blink"], "eye"), 5)) if data["blink"] else float("nan")
    mouth_closed = med("straight", "mouth")
    mouth_open = float(np.percentile(_col(data["mouth"], "mouth"), 75)) if data["mouth"] else float("nan")
    yaw0, yaw_l, yaw_r = med("straight", "yaw"), med("left", "yaw"), med("right", "yaw")
    p0, p_up, p_down = med("straight", "pitch"), med("up", "pitch"), med("down", "pitch")

    eye_lowest = float(_col(data["blink"], "eye").min()) if data["blink"] else float("nan")
    lines += [
        "READINGS",
        f"  eye    open {eye_open:.3f}   lowest while blinking {eye_min:.3f} (single lowest {eye_lowest:.3f})",
        f"  mouth  closed {mouth_closed:.3f}   open {mouth_open:.3f}",
        f"  yaw    straight {yaw0:.3f}   left {yaw_l:.3f}   right {yaw_r:.3f}",
        f"  pitch  straight {p0:.3f}   up {p_up:.3f}   down {p_down:.3f}",
        "",
    ]
    counts = ", ".join(f"{k} {len(v)}" for k, v in data.items())
    if len(data["straight"]) < 5:
        lines += ["The straight-ahead step had no face, so nothing can be checked. Please run it again.",
                  "", f"Frames with a face per step: {counts}"]
        return "\n".join(lines)
    lines.append("CHECKS AGAINST THE CURRENT SETTINGS IN detectors.py")

    def check(ok, good, bad):
        lines.append(("  OK    " + good) if ok else ("  FIX   " + bad))

    blink_ratio = eye_min / eye_open if eye_open else float("nan")
    check(blink_ratio < det.BLINK_CLOSED_RATIO,
          f"blink: eye drops to {blink_ratio:.0%} of open (needs below {det.BLINK_CLOSED_RATIO:.0%})",
          f"blink: eye only drops to {blink_ratio:.0%} of open; BLINK_CLOSED_RATIO "
          f"{det.BLINK_CLOSED_RATIO} is too low, try {min(0.85, blink_ratio + 0.08):.2f}")

    mouth_delta = mouth_open - mouth_closed
    check(mouth_delta >= det.MOUTH_OPEN_DELTA * 1.2,
          f"mouth: opens by {mouth_delta:.2f} (needs {det.MOUTH_OPEN_DELTA})",
          f"mouth: opens by only {mouth_delta:.2f}; try MOUTH_OPEN_DELTA = {max(0.1, mouth_delta * 0.6):.2f}")

    left_d, right_d = yaw_l - yaw0, yaw_r - yaw0
    if left_d * right_d > 0:
        lines.append("  ???   left and right turns moved yaw the SAME way - you probably turned the "
                     "same direction twice. Run again.")
    else:
        want_flip = left_d < 0 < right_d
        check(want_flip == det.FLIP_YAW,
              f"yaw direction: FLIP_YAW = {det.FLIP_YAW} is correct",
              f"yaw direction is reversed on this camera: set FLIP_YAW = {want_flip}")
    smallest_turn = min(abs(left_d), abs(right_d))
    check(smallest_turn >= det.YAW_DELTA * 1.2,
          f"head turn: moves {smallest_turn:.2f} (needs {det.YAW_DELTA})",
          f"head turn: moves only {smallest_turn:.2f}; try YAW_DELTA = {max(0.04, smallest_turn * 0.6):.2f}")

    up_d, down_d = p0 - p_up, p_down - p0  # positive when looking up lowers pitch
    if up_d * down_d < 0:
        lines.append("  ???   looking up and down moved pitch the SAME way - run again.")
    else:
        want_flip_p = up_d < 0 and down_d < 0
        check(want_flip_p == det.FLIP_PITCH,
              f"pitch direction: FLIP_PITCH = {det.FLIP_PITCH} is correct",
              f"pitch direction is reversed on this camera: set FLIP_PITCH = {want_flip_p}")
    smallest_tilt = min(abs(up_d), abs(down_d))
    check(smallest_tilt >= det.PITCH_DELTA * 1.2,
          f"look up/down: moves {smallest_tilt:.2f} (needs {det.PITCH_DELTA})",
          f"look up/down: moves only {smallest_tilt:.2f}; try PITCH_DELTA = {max(0.02, smallest_tilt * 0.6):.2f}")

    lines += ["", f"Frames with a face per step: {counts}"]
    return "\n".join(lines)


def main():
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    cap = open_camera()
    try:
        data = record(cap, stamp=stamp)
    except KeyboardInterrupt:
        print("Stopped.")
        return
    finally:
        cap.release()
        cv2.destroyAllWindows()

    text = summarise(data)
    OUT_DIR.mkdir(exist_ok=True)
    out = OUT_DIR / f"calibration_{stamp}.txt"
    out.write_text(f"FaceLock liveness calibration {stamp}\n\n{text}\n", encoding="utf-8")
    print("\n" + text)
    print(f"\nSaved to {out}")


if __name__ == "__main__":
    main()
