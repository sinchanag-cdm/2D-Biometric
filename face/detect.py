"""face/detect.py - face detection, quality checks and landmarks (Member 3).

Main functions other modules use:
    get_landmarks(frame)  -> (N, 3) float array of normalised landmarks, or None
    check_frame(frame)    -> (ok, message)
    get_face_crop(frame)  -> tight, eye-levelled 160x160 BGR face, or None if the frame is not good enough
    aligned_crop(frame, landmarks) -> the same crop when you already have the landmarks
    analyze_frame(frame)  -> dict with every detail (used for debugging and evaluation)

Run the live test from the project root:   python -m face.detect
"""
import threading
from pathlib import Path

import cv2
import numpy as np
import mediapipe as mp
from mediapipe.tasks import python as mp_python
from mediapipe.tasks.python import vision

from face.camera import open_camera, read_frame

MODEL_PATH = Path(__file__).resolve().parent.parent / "models" / "face_landmarker.task"

# Quality thresholds. Tune these on your own laptop with the live test below.
MIN_BRIGHTNESS = 18          # average grey level of the face (0 = black, 255 = white)
DARK_FACE = 90               # darker than this: fix_light() brightens the face first
FULL_CONTRAST = 170          # grey range of a well-lit face
FLAT_FACE = 145              # less contrast than this (washed out): fix_light() too
MAX_BRIGHTNESS = 200
MIN_SHARPNESS = 40.0         # Laplacian variance; lower means blurrier
MAX_TURN = 30                # degrees left or right
MIN_TILT, MAX_TILT = -30, 40 # degrees up/down; laptop cameras look up at you, so not centred
MIN_FACE_WIDTH_RATIO = 0.20  # face must be at least 20% of the frame width
EDGE_MARGIN = 0.01           # face must not touch the frame edge
CROP_MARGIN = 0.15           # extra space around the face box (drawing / quality checks)
ALIGN_MARGIN = 0.08          # extra space around the face for the embedding crop (tight)
FACE_SIZE = 160              # FaceNet input size in pixels

# Landmark indices in the 478-point MediaPipe face mesh
LEFT_EYE_CORNERS = (33, 133)     # the eye on the LEFT of the image
RIGHT_EYE_CORNERS = (362, 263)   # the eye on the RIGHT of the image
FOREHEAD, CHIN = 10, 152

MESSAGES = {
    "ok": "Good",
    "no_face": "No face found - look at the camera",
    "multiple_faces": "More than one face - only one person please",
    "face_cut_off": "Face is cut off - move to the centre",
    "face_too_small": "Too far away - move closer",
    "looking_away": "Look straight at the camera",
    "too_dark": "Too dark - add more light",
    "too_bright": "Too bright - reduce the light",
    "too_blurry": "Image is blurry - hold still",
}

_landmarker = None
_lock = threading.Lock()     # the UI calls this from a background thread


def _get_landmarker():
    """Load the MediaPipe Face Landmarker once and reuse it."""
    global _landmarker
    if _landmarker is None:
        if not MODEL_PATH.exists():
            raise FileNotFoundError(
                f"Model file not found: {MODEL_PATH}\n"
                "Run:  python scripts/download_models.py"
            )
        options = vision.FaceLandmarkerOptions(
            base_options=mp_python.BaseOptions(model_asset_path=str(MODEL_PATH)),
            running_mode=vision.RunningMode.IMAGE,
            num_faces=2,  # ask for 2 so we can detect "more than one face"
        )
        _landmarker = vision.FaceLandmarker.create_from_options(options)
    return _landmarker


def _detect_all(frame):
    """Return a list with one (N, 3) landmark array per detected face."""
    rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)  # OpenCV is BGR, MediaPipe wants RGB
    mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=np.ascontiguousarray(rgb))
    with _lock:
        result = _get_landmarker().detect(mp_image)
    faces = []
    for face in result.face_landmarks:
        faces.append(np.array([[p.x, p.y, p.z] for p in face], dtype=np.float32))
    return faces


def get_landmarks(frame):
    """Landmarks of the single face in the frame (values 0..1), or None.

    Returns None if there is no face or more than one face.
    Member 4 (liveness) uses this too.
    """
    faces = _detect_all(frame)
    if len(faces) != 1:
        return None
    return faces[0]


def face_box(landmarks, frame_shape, margin=CROP_MARGIN):
    """Pixel box (x1, y1, x2, y2) around the landmarks, with a margin, clipped to the frame."""
    h, w = frame_shape[:2]
    xs, ys = landmarks[:, 0] * w, landmarks[:, 1] * h
    x1, x2 = xs.min(), xs.max()
    y1, y2 = ys.min(), ys.max()
    pad_x, pad_y = (x2 - x1) * margin, (y2 - y1) * margin
    x1 = int(max(0, x1 - pad_x))
    y1 = int(max(0, y1 - pad_y))
    x2 = int(min(w, x2 + pad_x))
    y2 = int(min(h, y2 + pad_y))
    return x1, y1, x2, y2


def _face_grey(frame, landmarks):
    x1, y1, x2, y2 = face_box(landmarks, frame.shape, margin=0)
    crop = frame[y1:y2, x1:x2]
    return cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY) if crop.size else None


def fix_light(frame, landmarks):
    """Brighten a face that is dark or washed out because of light BEHIND the person.

    With a window or lamp in the background the webcam exposes for the background, so the
    face goes dark. The detail is still there: stretch the face's own darkest and
    brightest levels to the full range, then lift the middle tones. A face in normal
    light is returned unchanged, so faces registered earlier keep working.
    """
    grey = _face_grey(frame, landmarks)
    if grey is None:
        return frame
    low, high = np.percentile(grey, [1, 99])
    if grey.mean() >= DARK_FACE and high - low >= FLAT_FACE:
        return frame
    curve = np.clip((np.arange(256) - low) / max(high - low, 20), 0, 1)
    middle = np.clip(curve[grey].mean(), 0.02, 0.98)
    gamma = np.clip(np.log(0.45) / np.log(middle), 0.45, 1.6)
    return cv2.LUT(frame, (curve ** gamma * 255).astype(np.uint8))


def head_angles(landmarks, frame_shape):
    """(turn, tilt) of the head in degrees, about (0, 5) when looking at the camera."""
    h, w = frame_shape[:2]
    pts = landmarks * np.array([w, h, w])          # MediaPipe's depth uses the width scale
    across = pts[RIGHT_EYE_CORNERS[1]] - pts[LEFT_EYE_CORNERS[0]]
    down = pts[CHIN] - pts[FOREHEAD]
    return (float(np.degrees(np.arctan2(across[2], across[0]))),
            float(np.degrees(np.arctan2(down[2], down[1]))))


def analyze_frame(frame):
    """Run every check and return a dictionary with the details."""
    info = {
        "ok": False,
        "reason": "no_face",
        "message": MESSAGES["no_face"],
        "brightness": None,
        "sharpness": None,
        "turn": None,
        "tilt": None,
        "landmarks": None,
        "box": None,
    }

    def finish(reason):
        info["reason"] = reason
        info["message"] = MESSAGES[reason]
        info["ok"] = reason == "ok"
        return info

    faces = _detect_all(frame)
    if len(faces) == 0:
        return finish("no_face")
    if len(faces) > 1:
        return finish("multiple_faces")

    lm = faces[0]
    info["landmarks"] = lm
    box = face_box(lm, frame.shape)
    info["box"] = box

    xs, ys = lm[:, 0], lm[:, 1]
    if (xs.min() < EDGE_MARGIN or xs.max() > 1 - EDGE_MARGIN
            or ys.min() < EDGE_MARGIN or ys.max() > 1 - EDGE_MARGIN):
        return finish("face_cut_off")
    if (xs.max() - xs.min()) < MIN_FACE_WIDTH_RATIO:
        return finish("face_too_small")

    info["turn"], info["tilt"] = head_angles(lm, frame.shape)
    if abs(info["turn"]) > MAX_TURN or not MIN_TILT <= info["tilt"] <= MAX_TILT:
        return finish("looking_away")

    raw = _face_grey(frame, lm)
    if raw is None:
        return finish("face_cut_off")
    info["brightness"] = float(raw.mean())       # what the camera really saw
    # Sharpness is measured after fixing the light: a dark face has little contrast, and
    # used to be rejected as "blurry" when it was only badly lit.
    x1, y1, x2, y2 = box
    gray = cv2.cvtColor(fix_light(frame, lm)[y1:y2, x1:x2], cv2.COLOR_BGR2GRAY)
    # Resize first so the sharpness number does not depend on how close you sit.
    # Divide by the contrast too, so hazy light is not mistaken for a blurry picture.
    low, high = np.percentile(gray, [1, 99])
    contrast = min(1.0, max(high - low, 40) / FULL_CONTRAST)
    info["sharpness"] = float(
        cv2.Laplacian(cv2.resize(gray, (200, 200)), cv2.CV_64F).var() / contrast ** 2)

    if info["brightness"] < MIN_BRIGHTNESS:
        return finish("too_dark")
    if info["brightness"] > MAX_BRIGHTNESS:
        return finish("too_bright")
    if info["sharpness"] < MIN_SHARPNESS:
        return finish("too_blurry")
    return finish("ok")


def check_frame(frame):
    """Return (ok, message) for a frame."""
    info = analyze_frame(frame)
    return info["ok"], info["message"]


def aligned_crop(frame, landmarks, size=FACE_SIZE, margin=ALIGN_MARGIN):
    """Tight, eye-levelled, square face crop for the embedding model.

    Why: the old crop was a loose rectangle (15% margin, taller than wide). It kept
    hair, background and shoulders, and DeepFace pads a non-square picture with black
    bars before FaceNet sees it. Both make different people look more alike.

    0. If the face is dark or washed out (light behind you), fix the light first.
    1. Rotate the frame so both eyes are on one horizontal line (removes head tilt).
    2. Cut a SQUARE around the landmarks (forehead to chin, cheek to cheek) + 8%.
    3. Resize to 160 x 160, FaceNet's input size, so DeepFace does not resize or pad.
    Colour order stays BGR, which is what DeepFace expects for a NumPy image.
    """
    frame = fix_light(frame, landmarks)
    h, w = frame.shape[:2]
    pts = landmarks[:, :2].astype(np.float64) * np.array([w, h])
    left = pts[list(LEFT_EYE_CORNERS)].mean(axis=0)
    right = pts[list(RIGHT_EYE_CORNERS)].mean(axis=0)
    dx, dy = right - left
    angle = float(np.degrees(np.arctan2(dy, dx)))
    centre = tuple(float(v) for v in (left + right) / 2)

    M = cv2.getRotationMatrix2D(centre, angle, 1.0)
    rotated = cv2.warpAffine(frame, M, (w, h), flags=cv2.INTER_LINEAR,
                             borderMode=cv2.BORDER_REPLICATE)
    pts_r = np.hstack([pts, np.ones((len(pts), 1))]) @ M.T

    x1, y1 = pts_r.min(axis=0)
    x2, y2 = pts_r.max(axis=0)
    side = max(x2 - x1, y2 - y1) * (1 + 2 * margin)
    cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
    x1, y1, s = int(round(cx - side / 2)), int(round(cy - side / 2)), int(round(side))

    pad = max(0, -x1, -y1, x1 + s - w, y1 + s - h)   # face near the border: pad, keep square
    if pad:
        rotated = cv2.copyMakeBorder(rotated, pad, pad, pad, pad, cv2.BORDER_REPLICATE)
        x1, y1 = x1 + pad, y1 + pad
    crop = rotated[y1:y1 + s, x1:x1 + s]
    return cv2.resize(crop, (size, size), interpolation=cv2.INTER_AREA)


def get_face_crop(frame):
    """Return the aligned 160x160 BGR face if the frame passes every check, otherwise None."""
    info = analyze_frame(frame)
    if not info["ok"]:
        return None
    return aligned_crop(frame, info["landmarks"])


def _live_test():
    """Show the camera with the status and the numbers. Press q to quit."""
    cap = open_camera()
    try:
        while True:
            frame = read_frame(cap)
            info = analyze_frame(frame)
            colour = (0, 200, 0) if info["ok"] else (0, 0, 255)  # BGR: green or red
            if info["box"] is not None:
                x1, y1, x2, y2 = info["box"]
                cv2.rectangle(frame, (x1, y1), (x2, y2), colour, 2)
            cv2.putText(frame, info["message"], (10, 30),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.8, colour, 2)
            if info["brightness"] is not None:
                text = f"brightness {info['brightness']:.0f}   sharpness {info['sharpness']:.0f}"
                cv2.putText(frame, text, (10, 60),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)
            cv2.imshow("FaceLock detect test (press q to quit)", frame)
            if info["ok"]:
                cv2.imshow("crop given to FaceNet", aligned_crop(frame, info["landmarks"]))
            if cv2.waitKey(1) & 0xFF == ord("q"):
                break
    finally:
        cap.release()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    _live_test()
