"""face/match_model.py - the model that decides "same person or not".

    align(frame, landmarks)  -> 112x112 BGR face, eyes, nose and mouth at fixed places
    embed_faces(faces)       -> one unit-length row of 512 numbers per face
    warm_up()                -> load the model before the first face check

Why not FaceNet any more: on a real webcam it accepted a brother in 26 of 30 tries.
Brothers and sisters scored as high as the owner did, so no threshold could split them.
This model (InsightFace w600k_r50, ArcFace training) keeps them much further apart; the
numbers are in docs/LIGHT_TEST_RESULTS.md. It cannot tell identical twins apart.

Licence: InsightFace gives this model for NON-COMMERCIAL RESEARCH use only.
"""
from pathlib import Path

import cv2
import numpy as np

from face.detect import LEFT_EYE_CORNERS, RIGHT_EYE_CORNERS, fix_light

MODEL_PATH = Path(__file__).resolve().parent.parent / "models" / "w600k_r50.onnx"
SIZE = 112
NOSE, MOUTH_LEFT, MOUTH_RIGHT = 1, 61, 291

# Where the model expects both eyes, the nose tip and the mouth corners (pixels in 112x112)
PLACES = np.array([[38.2946, 51.6963], [73.5318, 51.5014], [56.0252, 71.7366],
                   [41.5493, 92.3655], [70.7299, 92.2041]])

_session = None


def _get_session():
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
