"""liveness/metrics.py - face measurements used by liveness (Member 4).

Functions other liveness files use (all take the landmarks from
face.detect.get_landmarks and the frame shape):
    eye_ratio(lm, shape)    -> average eye aspect ratio (drops when you blink)
    mouth_ratio(lm, shape)  -> mouth opening ratio (rises when the mouth opens)
    yaw(lm, shape)          -> about 0.5 facing the camera, moves toward 0 or 1 when turning
    pitch(lm, shape)        -> changes when looking up or down
    all_metrics(lm, shape)  -> dict with all four

Live viewer, from the repo root:   python -m liveness.metrics
"""
import cv2
import numpy as np

from face.camera import open_camera, read_frame
from face.detect import get_landmarks

# MediaPipe Face Landmarker point numbers
RIGHT_EYE = [33, 160, 158, 133, 153, 144]   # corner, top, top, corner, bottom, bottom
LEFT_EYE = [362, 385, 387, 263, 373, 380]
MOUTH_TOP, MOUTH_BOTTOM, MOUTH_LEFT, MOUTH_RIGHT = 13, 14, 78, 308
NOSE_TIP, CHEEK_LEFT, CHEEK_RIGHT, FOREHEAD, CHIN = 1, 234, 454, 10, 152


def to_pixels(lm, shape):
    """Landmarks are 0..1. Convert x, y to pixels so distances are not squashed."""
    h, w = shape[:2]
    return lm[:, :2] * np.array([w, h], dtype=np.float32)


def _dist(a, b):
    return float(np.linalg.norm(a - b))


def _single_eye(pts, idx):
    p1, p2, p3, p4, p5, p6 = (pts[i] for i in idx)
    width = _dist(p1, p4)
    if width == 0:
        return 0.0
    return (_dist(p2, p6) + _dist(p3, p5)) / (2.0 * width)


def eye_ratio(lm, shape):
    """Eye aspect ratio, averaged over both eyes."""
    pts = to_pixels(lm, shape)
    return (_single_eye(pts, RIGHT_EYE) + _single_eye(pts, LEFT_EYE)) / 2.0


def mouth_ratio(lm, shape):
    """Mouth opening height divided by mouth width."""
    pts = to_pixels(lm, shape)
    width = _dist(pts[MOUTH_LEFT], pts[MOUTH_RIGHT])
    if width == 0:
        return 0.0
    return _dist(pts[MOUTH_TOP], pts[MOUTH_BOTTOM]) / width


def yaw(lm, shape):
    """Where the nose sits between the two cheeks, from 0 to 1. About 0.5 = facing forward."""
    pts = to_pixels(lm, shape)
    left, right = pts[CHEEK_LEFT][0], pts[CHEEK_RIGHT][0]
    if right == left:
        return 0.5
    return float((pts[NOSE_TIP][0] - left) / (right - left))


def pitch(lm, shape):
    """Where the nose sits between forehead and chin, from 0 to 1."""
    pts = to_pixels(lm, shape)
    top, bottom = pts[FOREHEAD][1], pts[CHIN][1]
    if bottom == top:
        return 0.5
    return float((pts[NOSE_TIP][1] - top) / (bottom - top))


def all_metrics(lm, shape):
    return {
        "eye": eye_ratio(lm, shape),
        "mouth": mouth_ratio(lm, shape),
        "yaw": yaw(lm, shape),
        "pitch": pitch(lm, shape),
    }


def _live_viewer():
    """Show the camera with eye/mouth points and the four numbers. Press q to quit."""
    cap = open_camera()
    lowest_eye = None
    try:
        while True:
            frame = read_frame(cap)
            lm = get_landmarks(frame)
            if lm is None:
                cv2.putText(frame, "No face (or more than one)", (10, 30),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 255), 2)
            else:
                pts = to_pixels(lm, frame.shape).astype(int)
                for i in RIGHT_EYE + LEFT_EYE + [MOUTH_TOP, MOUTH_BOTTOM, MOUTH_LEFT, MOUTH_RIGHT, NOSE_TIP]:
                    cv2.circle(frame, tuple(pts[i]), 2, (0, 255, 0), -1)
                m = all_metrics(lm, frame.shape)
                lowest_eye = m["eye"] if lowest_eye is None else min(lowest_eye, m["eye"])
                lines = [
                    f"eye   {m['eye']:.3f}   (lowest so far {lowest_eye:.3f})",
                    f"mouth {m['mouth']:.3f}",
                    f"yaw   {m['yaw']:.3f}",
                    f"pitch {m['pitch']:.3f}",
                    "r = reset lowest   q = quit",
                ]
                for n, text in enumerate(lines):
                    cv2.putText(frame, text, (10, 30 + 28 * n),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)
            cv2.imshow("Liveness metrics (press q to quit)", frame)
            key = cv2.waitKey(1) & 0xFF
            if key == ord("q"):
                break
            if key == ord("r"):
                lowest_eye = None
    finally:
        cap.release()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    _live_viewer()
