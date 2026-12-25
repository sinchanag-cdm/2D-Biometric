"""Tests for CameraSession neutral-pose steady gate and timeout."""
import numpy as np
import pytest

from app import face_backend
from app.workflow import AuthError
from ui import state


def _make_landmarks(yaw_shift=0.0, pitch_y=0.48, mouth_gap=0.01):
    """Build a minimal 478-point landmark array with controllable yaw, pitch, and mouth gap."""
    lm = np.full((478, 3), 0.5, dtype=np.float32)
    lm[33] = [0.35, 0.35, 0.0]     # LEFT_OUTER
    lm[263] = [0.65, 0.35, 0.0]    # RIGHT_OUTER
    lm[152] = [0.50, 0.75, 0.0]    # CHIN
    lm[1] = [0.50 + yaw_shift, pitch_y, 0.0]  # NOSE_TIP
    lm[61] = [0.42, 0.60, 0.0]     # MOUTH_LEFT
    lm[291] = [0.58, 0.60, 0.0]    # MOUTH_RIGHT
    lm[13] = [0.50, 0.60 - mouth_gap / 2.0, 0.0]   # LIP_TOP
    lm[14] = [0.50, 0.60 + mouth_gap / 2.0, 0.0]   # LIP_BOTTOM
    return lm


def test_is_neutral_pose_checks_yaw_pitch_and_mouth():
    shape = (480, 640, 3)
    assert face_backend.is_neutral_pose(_make_landmarks(), shape) is True
    assert face_backend.is_neutral_pose(_make_landmarks(yaw_shift=0.08), shape) is False   # turned
    assert face_backend.is_neutral_pose(_make_landmarks(pitch_y=0.38), shape) is False     # looking up
    assert face_backend.is_neutral_pose(_make_landmarks(mouth_gap=0.08), shape) is False   # mouth open


def test_get_embedding_waits_for_steady_neutral_pose_before_capturing(monkeypatch):
    class FakeCap:
        def __init__(self):
            self.released = False

        def release(self):
            self.released = True

    cap = FakeCap()
    now = {"t": 0.0}

    def fake_clock():
        now["t"] += 0.25
        return now["t"]

    # Sequence: 2 turned frames, 1 open-mouth frame, then steady neutral frames
    seq = [
        _make_landmarks(yaw_shift=0.08),
        _make_landmarks(yaw_shift=0.08),
        _make_landmarks(mouth_gap=0.08),
    ] + [_make_landmarks() for _ in range(20)]
    idx = {"i": 0}
    messages = []

    monkeypatch.setattr(face_backend, "read_frame", lambda _cap: np.zeros((480, 640, 3), dtype=np.uint8))
    monkeypatch.setattr(face_backend, "aligned_crop", lambda _f, _lm: np.zeros((160, 160, 3), dtype=np.uint8))

    def fake_analyze(_frame):
        i = min(idx["i"], len(seq) - 1)
        idx["i"] += 1
        return {"ok": True, "reason": "ok", "landmarks": seq[i]}

    monkeypatch.setattr(face_backend, "analyze_frame", fake_analyze)
    monkeypatch.setattr(face_backend.embed, "embed_crops", lambda crops: [np.ones(128) for _ in crops])

    sess = face_backend.CameraSession(
        on_frame=lambda _f, text, _r=None: messages.append(text),
        frames_needed=7,
        timeout=10.0,
        settle_timeout=10.0,
        steady_seconds=0.5,
        clock=fake_clock,
    )
    sess.cap = cap
    embs = sess.get_embedding()

    assert embs.shape == (7, 128)
    assert cap.released is True
    # First 3 non-neutral frames must emit "Look straight at the camera", never "(1/7)" yet
    assert all(m == "Look straight at the camera" for m in messages[:3])
    assert any("(7/7)" in m for m in messages)


def test_get_embedding_times_out_with_clear_message_if_never_neutral(monkeypatch):
    class FakeCap:
        def __init__(self):
            self.released = False

        def release(self):
            self.released = True

    cap = FakeCap()
    now = {"t": 0.0}

    def fake_clock():
        now["t"] += 0.5
        return now["t"]

    monkeypatch.setattr(face_backend, "read_frame", lambda _cap: np.zeros((480, 640, 3), dtype=np.uint8))
    monkeypatch.setattr(
        face_backend,
        "analyze_frame",
        lambda _f: {"ok": True, "reason": "ok", "landmarks": _make_landmarks(yaw_shift=0.08)},
    )

    sess = face_backend.CameraSession(
        on_frame=lambda _f, _t, _r=None: None,
        settle_timeout=2.0,
        steady_seconds=0.5,
        clock=fake_clock,
    )
    sess.cap = cap

    with pytest.raises(AuthError) as exc_info:
        sess.get_embedding()

    assert cap.released is True
    msg = str(exc_info.value)
    assert "look straight" in msg.lower()
    assert "mouth closed" in msg.lower()

    headline, tip = state.friendly_error(msg)
    assert "unavailable" not in headline.lower()
    assert "face forward" in headline.lower()
