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
    monkeypatch.setattr(face_backend.match_model, "align", lambda f, _lm: f)
    monkeypatch.setattr(face_backend.match_model, "embed_faces", lambda faces: np.ones((len(faces), 512)))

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

    assert embs.rows.shape == (7, 512) and embs.older().shape == (7, 128)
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
    assert "steady picture" in headline.lower()


def _session(monkeypatch, who, steps=("turn_left", "blink"), fail=False):
    """A camera where person who[n] sits in picture n. Movements are 'seen' at pictures 20 and 40."""
    import types
    frames = {"n": 0}

    class Challenge:
        def __init__(self, _steps=None):
            self.status, self.proof, self.normal, self.reason = "running", None, None, "Time is up"
            self.challenge, self.steps, self.step = "+".join(steps), steps, len(steps) - 1
            self.instruction = "x"

        def update(self, _lm, _shape):
            self.proof, self.normal = None, True
            if frames["n"] in (20, 40):
                self.proof = steps[frames["n"] // 20 - 1]
                if frames["n"] == 40:
                    self.status = "failed" if fail else "passed"

        def relaxed(self, _lm, _shape):
            return frames["n"] % 20 < 12

        time_left, numbers = (lambda self: 5), (lambda self: "")

    def read(_cap):
        frames["n"] += 1
        return np.full((480, 640, 3), who(frames["n"]), np.uint8)

    now = {"t": 0.0}

    def clock():
        now["t"] += 0.05
        return now["t"]

    vector = {1: np.eye(4)[0], 2: np.eye(4)[1]}
    monkeypatch.setattr(face_backend, "LivenessChallenge", Challenge)
    monkeypatch.setattr(face_backend, "warm_up", lambda _cap: None)
    monkeypatch.setattr(face_backend, "read_frame", read)
    monkeypatch.setattr(face_backend, "get_landmarks", lambda _f: _make_landmarks())
    monkeypatch.setattr(face_backend, "analyze_frame", lambda _f, _lm=None: {"ok": True, "reason": "ok", "landmarks": _make_landmarks()})
    monkeypatch.setattr(face_backend, "aligned_crop", lambda f, _lm: f[:2, :2])
    monkeypatch.setattr(face_backend.match_model, "align", lambda f, _lm: int(f[0, 0, 0]))
    monkeypatch.setattr(face_backend.match_model, "embed_faces", lambda faces: np.stack([vector[x] for x in faces]))
    monkeypatch.setattr(face_backend.embed, "embed_crops", lambda crops: [vector[int(c[0, 0, 0])] for c in crops])
    sess = face_backend.CameraSession(clock=clock)
    sess.cap = types.SimpleNamespace(release=lambda: None)
    return sess, frames


def test_pictures_taken_during_the_movements_are_enough(monkeypatch):
    sess, frames = _session(monkeypatch, lambda n: 1)
    assert sess.liveness_check()
    rows = sess.get_embedding()
    assert frames["n"] == 40                    # no extra pictures, no sitting still afterwards
    assert len(rows.rows) >= face_backend.ENOUGH and sess.cap is None


@pytest.mark.parametrize("who", [
    lambda n: 2 if 20 < n < 32 or n < 12 else 1,       # a photo while looking straight
    lambda n: 2 if n == 20 else 1,                     # somebody else does the first movement
    lambda n: 2 if n == 40 else 1,                     # ... or the last one
    lambda n: 2 if n > 20 else 1,                      # swapped halfway
])
def test_a_swapped_face_is_refused_in_the_faster_check(monkeypatch, who):
    from app.workflow import LivenessError
    sess, _ = _session(monkeypatch, who)
    sess.liveness_check()
    with pytest.raises(LivenessError, match="face changed"):
        sess.get_embedding()


def test_pictures_of_a_failed_try_are_not_used(monkeypatch):
    from app.workflow import LivenessError
    sess, frames = _session(monkeypatch, lambda n: 1, fail=True)
    with pytest.raises(LivenessError):
        sess.liveness_check()
    assert sess.cap is not None                 # the camera stays on for the next try
    old = list(sess.crops)
    frames["n"] = 39
    with pytest.raises(LivenessError):
        sess.liveness_check()
    assert old and not any(c is o for c in sess.crops for o in old)


def test_camera_start_skips_empty_and_black_frames(monkeypatch):
    from face import camera
    black, real = np.zeros((4, 4, 3), np.uint8), np.full((4, 4, 3), 90, np.uint8)
    reads = [(False, None), (True, black), (True, real), (True, real)]

    class Cap:
        isOpened = staticmethod(lambda: True)
        read = staticmethod(lambda: reads.pop(0))
    monkeypatch.setattr(camera.cv2, "VideoCapture", lambda *a: Cap())
    camera.open_camera()
    assert len(reads) == 1


def test_prepare_keeps_more_pictures_when_registering(monkeypatch):
    sess, _ = _session(monkeypatch, lambda n: 1)
    for purpose, pictures, one in (("register", 7, False), ("check", 5, False), ("open", 5, True)):
        sess.prepare(purpose)
        assert (sess.frames_needed, sess.one_movement) == (pictures, one)
