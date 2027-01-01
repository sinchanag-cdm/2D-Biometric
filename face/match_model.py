"""face/match_model.py - is it the same person in all pictures of ONE face check?

    align(frame, landmarks)  -> 112x112 BGR face, eyes, nose and mouth at fixed places
    embed_faces(faces)       -> one unit-length row of 512 numbers per face
    warm_up()                -> load the model before the first face check

Registration and unlocking still use FaceNet (face/embed.py), so registered faces and
locked files are not affected by this model. app/face_backend.py uses it to refuse a
check where one person does the movements and then holds up a photo of somebody else.

Model: InsightFace w600k_r50. Licence: NON-COMMERCIAL RESEARCH use only.
"""
import threading
from pathlib import Path

import cv2
import numpy as np

from face.detect import LEFT_EYE_CORNERS, RIGHT_EYE_CORNERS, face_box

MODEL_PATH = Path(__file__).resolve().parent.parent / "models" / "w600k_r50.onnx"
SIZE = 112
NOSE, MOUTH_LEFT, MOUTH_RIGHT = 1, 61, 291

# Where the model expects both eyes, the nose tip and the mouth corners (pixels in 112x112)
PLACES = np.array([[38.2946, 51.6963], [73.5318, 51.5014], [56.0252, 71.7366],
                   [41.5493, 92.3655], [70.7299, 92.2041]])

DARK_FACE = 90               # darker than this: fix_light() brightens the face first
FLAT_FACE = 145              # less contrast than this (washed out): fix_light() too

_session = None
_lock = threading.Lock()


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


def _get_session():
    with _lock:
        return _load()


def _load():
    global _session
    if _session is None:
        if not MODEL_PATH.exists():
            raise FileNotFoundError("The new face model is missing. Run:  python scripts/download_models.py")
        import onnxruntime
        _session = onnxruntime.InferenceSession(str(MODEL_PATH), providers=["CPUExecutionProvider"])
    return _session


def _move_to_places(points):
    """2x3 matrix (turn, scale, shift) that best moves `points` onto PLACES (Umeyama)."""
    a, b = points - points.mean(axis=0), PLACES - PLACES.mean(axis=0)
    u, s, vt = np.linalg.svd(b.T @ a)
    flip = np.array([1, np.sign(np.linalg.det(u @ vt))])
    turn = (u * flip) @ vt * ((s * flip).sum() / (a ** 2).sum())
    return np.hstack([turn, (PLACES.mean(axis=0) - turn @ points.mean(axis=0))[:, None]])


def align(frame, landmarks):
    h, w = frame.shape[:2]
    pts = landmarks[:, :2].astype(np.float64) * [w, h]
    five = np.array([pts[list(LEFT_EYE_CORNERS)].mean(axis=0), pts[list(RIGHT_EYE_CORNERS)].mean(axis=0),
                     pts[NOSE], pts[MOUTH_LEFT], pts[MOUTH_RIGHT]])
    return cv2.warpAffine(fix_light(frame, landmarks), _move_to_places(five), (SIZE, SIZE))


def embed_faces(faces):
    session = _get_session()
    name = session.get_inputs()[0].name
    rows = []
    for face in faces:                             # one by one: the model is made for that
        rgb = face[..., ::-1].astype(np.float32) / 127.5 - 1
        row = session.run(None, {name: rgb.transpose(2, 0, 1)[None]})[0][0].astype(np.float64)
        rows.append(row / np.linalg.norm(row))
    return np.stack(rows)


def warm_up():
    embed_faces([np.full((SIZE, SIZE, 3), 128, np.uint8)])
