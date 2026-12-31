"""One person's scores jumped between 0.2 and 0.9 from try to try on a real webcam."""
import numpy as np
import pytest

from app import face_backend
from app.face_backend import CameraSession
from face import detect, embed, match_model


def test_facenet_gets_rgb_with_its_own_scaling(monkeypatch):
    calls = []

    class DeepFace:
        @staticmethod
        def represent(img_path, normalization, **_):
            calls.append((normalization, tuple(int(v) for v in img_path[0][0, 0])))
            return [[{"embedding": [1.0, 2.0]}] for _ in img_path]

    monkeypatch.setattr(embed, "_deepface", DeepFace)
    crop = np.zeros((4, 4, 3), np.uint8)
    crop[..., 0] = 200                                            # blue in BGR
    embed.embed_for_match([crop])
    assert calls == [("Facenet", (0, 0, 200)), ("base", (200, 0, 0))]


def test_pictures_are_spread_over_time(monkeypatch):
    class Clock:
        t = 0.0

    def read(cap):
        Clock.t += 1 / 30
        return np.zeros((4, 4, 3), np.uint8)

    taken = []
    monkeypatch.setattr(face_backend.time, "monotonic", lambda: Clock.t)
    monkeypatch.setattr(face_backend, "read_frame", read)
    monkeypatch.setattr(face_backend, "analyze_frame", lambda f: {
        "ok": True, "landmarks": None, "turn": 0, "tilt": 0, "brightness": 100, "sharpness": 100})
    monkeypatch.setattr(face_backend, "aligned_crop", lambda f, lm: taken.append(Clock.t) or f)
    monkeypatch.setattr(match_model, "align", lambda f, lm: f)
    monkeypatch.setattr(match_model, "embed_faces", lambda crops: np.zeros((len(crops), 512)))
    session = CameraSession()
    session.cap = type("Cap", (), {"release": lambda s: None})()
    session.get_embedding()
    assert len(taken) == 5 and min(np.diff(taken)) >= face_backend.PICTURE_GAP - 1e-9
    assert len(session.pictures) == 5 and len(session.old_crops) == 5


@pytest.mark.parametrize("turn, tilt, reason", [(0, 5, "ok"), (45, 5, "looking_away"),
                                                (0, 60, "looking_away"), (20, 25, "ok")])
def test_looking_away_is_not_used(monkeypatch, turn, tilt, reason):
    from tests.test_guide_fixes import face_picture
    img, lm = face_picture(20, 230)
    monkeypatch.setattr(detect, "_detect_all", lambda f: [lm])
    monkeypatch.setattr(detect, "head_angles", lambda *a: (turn, tilt))
    assert detect.analyze_frame(img)["reason"] == reason


def test_head_angles():
    lm = np.full((478, 3), 0.5, np.float32)
    lm[33], lm[263], lm[10], lm[152] = (0.4, 0.4, 0), (0.6, 0.4, 0), (0.5, 0.2, 0), (0.5, 0.8, 0)
    assert detect.head_angles(lm, (480, 640, 3)) == pytest.approx((0, 0))
    lm[263, 2] = 0.2                                              # one eye further away
    assert detect.head_angles(lm, (480, 640, 3))[0] == pytest.approx(45, abs=0.1)
