"""face/match_model.py - the model that decides "same person or not".

    align(frame, landmarks)  -> 112x112 BGR face, eyes, nose and mouth at fixed places
    embed_faces(faces)       -> one unit-length row of 512 numbers per face
    warm_up()                -> load the model before the first face check

Why not FaceNet (face/embed.py) any more: on a real webcam it accepted a brother in 26 of 30
tries, and this model in 0 of 30. Accounts that were registered with FaceNet still open until
their owner does one new scan. It can't tell identical twins apart.

app/face_backend.py also uses it to refuse a check where one person does the movements and then
holds up a photo of somebody else.

Model: InsightFace w600k_r50. Licence: NON-COMMERCIAL RESEARCH use only.
"""
import threading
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

# setup/selftest.py measures on this laptop which way of running the model is faster, see tune()
SPEED_FILE = MODEL_PATH.with_name("w600k_speed.txt")

_session = None
_lock = threading.Lock()


def _get_session():
    with _lock:
        return _load()


def _load():
    global _session
    if _session is None:
        if not MODEL_PATH.exists():
            raise FileNotFoundError("The new face model is missing. Run:  python scripts/download_models.py")
        try:
            extended = SPEED_FILE.read_text().strip() == "extended"
        except OSError:
            extended = False
        _session = _open(extended)
    return _session


def _open(extended: bool):
    """extended: without the processor-specific layout, which is slower on some laptops. The
    numbers it gives are the same (they differ by less than 0.00001)."""
    import os

    import onnxruntime
    options = onnxruntime.SessionOptions()      # it works while the camera runs: leave half for that
    options.intra_op_num_threads = max(1, (os.cpu_count() or 2) // 2)
    options.add_session_config_entry("session.intra_op.allow_spinning", "0")
    if extended:
        options.graph_optimization_level = onnxruntime.GraphOptimizationLevel.ORT_ENABLE_EXTENDED
    return onnxruntime.InferenceSession(str(MODEL_PATH), options, providers=["CPUExecutionProvider"])


def tune() -> str:
    """Try both ways on this laptop and remember the faster one. Takes a few seconds, once."""
    import time
    picture = np.full((1, 3, SIZE, SIZE), 0.1, np.float32)
    best = {}
    for name in ("all", "extended"):
        session = _open(name == "extended")
        feed = {session.get_inputs()[0].name: picture}
        session.run(None, feed)
        times = []
        for _ in range(7):
            start = time.perf_counter()
            session.run(None, feed)
            times.append(time.perf_counter() - start)
        best[name] = float(np.median(times))
    choice = min(best, key=best.get)
    SPEED_FILE.write_text(choice)
    return f"{choice} ({', '.join(f'{k} {1000 * v:.0f} ms' for k, v in best.items())})"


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
