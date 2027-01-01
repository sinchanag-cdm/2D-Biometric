"""Liveness without a camera: a made-up 3D head, and flat photos of that same head."""
import numpy as np
import pytest

from app import face_backend
from app.face_backend import CameraSession
from app.workflow import AuthError, LivenessError
from face import match_model
from liveness import liveness as L

SHAPE = (480, 640, 3)


class Clock:
    t = 0.0

    def __call__(self):
        return self.t


def head(eye=0.3, mouth=0.0):
    """478 points of a head in 3D. x right, y down, z away from the camera. Face width about 2."""
    rng = np.random.default_rng(1)
    xy = rng.uniform(-1, 1, (478, 2)) * [0.9, 1.1]
    for i, place in {10: (0, -1.2), 152: (0, 1.2), 234: (-1, 0), 454: (1, 0), 127: (-1, -.3), 356: (1, -.3),
                     1: (0, .25), 4: (0, .2), 5: (0, .1), 2: (0, .4), 61: (-.35, .7), 291: (.35, .7)}.items():
        xy[i] = place
    for idx, cx in ((L.LEFT_EYE, -.45), (L.RIGHT_EYE, .45)):
        w, half = .36, eye * .36 / 2
        p1, p2, p3, p4, p5, p6 = idx
        xy[p1], xy[p4] = (cx - w / 2, -.35), (cx + w / 2, -.35)
        xy[p2], xy[p6] = (cx - w / 6, -.35 - half), (cx - w / 6, -.35 + half)
        xy[p3], xy[p5] = (cx + w / 6, -.35 - half), (cx + w / 6, -.35 + half)
    gap = mouth * .7
    xy[13], xy[14] = (0, .7 - gap / 2), (0, .7 + gap / 2)
    z = .65 * (xy[:, 0] ** 2 + .3 * xy[:, 1] ** 2)            # round, the ears lie further back
    z[L.NOSE] = [-.5, -.5, -.35]                            # the nose sticks out
    return np.column_stack([xy, z])


def turned(points, turn=0, tilt=0, roll=0):
    a, b, c = np.radians([-turn, tilt, roll])                # + = to the person's own left
    ry = np.array([[np.cos(a), 0, np.sin(a)], [0, 1, 0], [-np.sin(a), 0, np.cos(a)]])
    rx = np.array([[1, 0, 0], [0, np.cos(b), -np.sin(b)], [0, np.sin(b), np.cos(b)]])
    rz = np.array([[np.cos(c), -np.sin(c), 0], [np.sin(c), np.cos(c), 0], [0, 0, 1]])
    return points @ (rz @ ry @ rx).T


def landmarks(points, claimed_turn=None):
    """What the camera sees, as MediaPipe gives it. claimed_turn: the turn MediaPipe THINKS it is."""
    scale = 600 / (points[:, 2] + 7)
    lm = np.column_stack([.5 + points[:, 0] * scale / 640, .5 + points[:, 1] * scale / 480,
                          points[:, 2] * 86 / 640])
    if claimed_turn is not None:
        across = (lm[263, 0] - lm[33, 0])
        lm[33, 2], lm[263, 2] = 0, across * np.tan(np.radians(claimed_turn))
    return lm


def photo(turn=0, tilt=0, roll=0, **face):
    """A flat photo. MediaPipe is fooled completely: it reports the full turn."""
    flat = head(**face) * [1, 1, 0]
    return landmarks(turned(flat, turn, tilt, roll), claimed_turn=turn)


def real(turn=0, tilt=0, roll=0, **face):
    return landmarks(turned(head(**face), turn, tilt, roll))


def check(*steps):
    ch = L.LivenessChallenge(steps, clock=Clock())
    return ch


def feed(ch, *frames, dt=.05):
    for lm in frames:
        ch.clock.t += dt
        ch.update(lm, SHAPE)
    return ch.status


STRAIGHT = [real()] * 7
BLINK = [real(eye=.3), real(eye=.05), real(eye=.3)]
LEFT = [real(turn=t) for t in (0, 0, 10, 20, 26, 28, 28, 28, 20, 10, 0, 0)]
RIGHT = [real(turn=-t) for t in (0, 0, 10, 20, 26, 28, 28, 28, 20, 10, 0, 0)]
MOUTH = [real(mouth=m) for m in (.2, .6, .6, .6, .1, 0)]
DO = {"turn_left": LEFT, "turn_right": RIGHT, "blink": BLINK, "open_mouth": MOUTH}


@pytest.mark.parametrize("steps", L.CHALLENGES)
def test_a_real_head_passes_every_check(steps):
    ch = check(*steps)
    assert feed(ch, *STRAIGHT) == "running"
    assert feed(ch, *DO[steps[0]]) == "running" and ch.step == 1
    assert feed(ch, *DO[steps[1]]) == "passed"


def test_eight_checks_each_with_a_turn_and_a_face_action():
    assert len(set(L.CHALLENGES)) == 8
    for steps in L.CHALLENGES:
        assert len(set(steps) & set(L.TURNS)) == 1 and len(set(steps) & set(L.FACE_ACTIONS)) == 1


def test_a_still_photo_passes_nothing():
    for steps in L.CHALLENGES:
        ch = check(*steps)
        feed(ch, *[photo()] * 60)
        assert ch.step == 0 and ch.status == "running"


@pytest.mark.parametrize("roll", [0, 20, -35])
@pytest.mark.parametrize("tilt", [0, 25, -40])
@pytest.mark.parametrize("turn", [0, 25, 40, 60])
def test_a_flat_photo_has_no_depth_however_it_is_held(turn, tilt, roll):
    depth, nose = L.depth_seen(photo(), photo(turn, tilt, roll), SHAPE)
    assert depth < .005 and nose < .005
    ch = check("turn_left", "blink")
    feed(ch, *[photo()] * 7, *[photo(turn * k / 10, tilt * k / 10, roll * k / 10) for k in range(11)],
         *[photo(turn, tilt, roll)] * 10)
    assert ch.step == 0


def test_rotating_a_photo_no_longer_counts_as_a_turn():
    """In fix 8 this alone passed "turn right"."""
    ch = check("turn_right", "blink")
    feed(ch, *[photo()] * 7, *[photo(roll=r) for r in range(0, 40, 2)])
    assert ch.step == 0


def test_tilting_a_photo_does_not_count_as_a_blink():
    ch = check("blink", "turn_left")
    feed(ch, *[photo()] * 7, *[photo(tilt=t) for t in (20, 40, 60, 62, 60, 40, 20, 0, 0)])
    assert ch.step == 0


def test_real_head_has_depth():
    depth, nose = L.depth_seen(real(), real(turn=25), SHAPE)
    assert depth > L.TURN_DEPTH and nose > L.NOSE_DEPTH


def test_small_turn_is_not_enough():
    ch = check("turn_left", "blink")
    feed(ch, *STRAIGHT, *[real(turn=12)] * 10)
    assert ch.step == 0 and "a bit more" in ch.instruction


def test_wrong_side_and_turn_at_the_wrong_time_fail():
    ch = check("turn_left", "blink")
    assert feed(ch, *STRAIGHT, *RIGHT) == "failed" and "other side" in ch.reason
    ch = check("blink", "turn_left")
    assert feed(ch, *STRAIGHT, *LEFT) == "failed"


def test_mirror_setting_swaps_the_sides(monkeypatch):
    monkeypatch.setattr(L, "MIRROR_TURN", True)
    ch = check("turn_left", "blink")
    feed(ch, *STRAIGHT, *RIGHT)
    assert ch.step == 1


@pytest.mark.parametrize("eye", [.16, .22, .30, .40])
def test_blink_is_compared_with_your_own_eyes(eye):
    """Before, eyes that opened less than 0.25 could never pass a blink."""
    ch = check("blink", "turn_left")
    feed(ch, *[real(eye=eye)] * 7, real(eye=eye * .3), real(eye=eye))
    assert ch.step == 1


def test_blink_while_learning_the_normal_face_does_no_harm():
    ch = check("blink", "turn_left")
    feed(ch, real(), *[real(eye=.05)] * 3, *STRAIGHT, *BLINK)
    assert ch.step == 1


def test_leaving_the_picture_fails():
    ch = check("turn_left", "blink")
    feed(ch, *STRAIGHT, *LEFT)
    assert feed(ch, *[None] * 5) == "running"              # lost for a moment is fine
    assert feed(ch, *[None] * 20) == "failed" and "left the picture" in ch.reason


def test_slow_camera_gap_also_counts_as_leaving():
    ch = check("turn_left", "blink")
    feed(ch, *STRAIGHT)
    ch.clock.t += 1
    assert feed(ch, real()) == "failed"


def test_face_cut_off_at_the_edge_is_not_used():
    ch = check("turn_left", "blink")
    feed(ch, *STRAIGHT, *[real(turn=28) + [.44, 0, 0]] * 10)
    assert ch.step == 0 and "whole face" in ch.instruction


def test_time_runs_out_per_action():
    ch = check("turn_left", "blink")
    feed(ch, *STRAIGHT)
    assert feed(ch, *[real()] * 260) == "failed" and "Time is up" in ch.reason


def test_no_face_at_all_fails():
    ch = check("turn_left", "blink")
    ch.clock.t = L.FACE_WAIT + 1
    assert ch.update(None, SHAPE) == "failed" and ch.normal is None


def test_never_the_same_check_twice_even_after_a_restart():
    picks = [L.pick_challenge() for _ in range(200)]
    assert all(a != b for a, b in zip(picks, picks[1:])) and set(picks) == set(L.CHALLENGES)
    assert L.LAST_CHALLENGE_FILE.read_text() == "+".join(picks[-1])


def test_numbers_line_for_the_log():
    ch = check("turn_left", "blink")
    feed(ch, *STRAIGHT, *LEFT)
    assert "turn_left+blink" in ch.numbers() and "turn 2" in ch.numbers()


# ---------- a person does the actions, then holds up a photo ----------
def person(seed):
    v = np.random.default_rng(seed).normal(size=512)
    return v / np.linalg.norm(v)


OWNER, OTHER = person(1), person(2)


@pytest.fixture
def session(monkeypatch):
    """Here a "picture" is just the numbers of the person in it."""
    monkeypatch.setattr(match_model, "embed_faces", lambda crops: np.stack(crops))
    return CameraSession()


def test_same_person_all_the_time_is_fine(session):
    session.proofs = [("turn_left", OWNER), ("blink", OWNER)]
    assert session._check_same_person([OWNER] * 7) == [True] * 7


@pytest.mark.parametrize("proofs", [(OTHER, OTHER), (OWNER, OTHER), (OTHER, OWNER)])
def test_swapping_to_a_photo_is_refused(session, proofs):
    session.proofs = list(zip(("turn_left", "blink"), proofs))
    with pytest.raises(LivenessError, match="same person"):
        session._check_same_person([OWNER] * 7)


def test_one_bad_picture_is_left_out(session):
    session.proofs = [("turn_left", OWNER), ("blink", OWNER)]
    assert session._check_same_person([OWNER, OWNER, OTHER, OWNER, OWNER]) == [True, True, False, True, True]


@pytest.fixture
def film(monkeypatch):
    """The whole camera part of a check, fed with made-up landmarks instead of a webcam."""
    def play(frames, steps):
        frames, clock = iter(frames), Clock()
        monkeypatch.setattr(face_backend, "warm_up", lambda cap: None)
        monkeypatch.setattr(face_backend, "read_frame", lambda cap: np.zeros(SHAPE, np.uint8))

        def see(frame):
            clock.t += .05
            return next(frames)
        monkeypatch.setattr(face_backend, "get_landmarks", see)
        monkeypatch.setattr(match_model, "align", lambda f, lm: OWNER)
        monkeypatch.setattr(face_backend, "LivenessChallenge", lambda: L.LivenessChallenge(steps, clock=clock))
        s = CameraSession()
        s.cap = type("Cap", (), {"release": lambda self: None})()
        return s
    return play


def test_camera_check_keeps_a_picture_of_each_action(film):
    s = film(STRAIGHT + LEFT + BLINK, ("turn_left", "blink"))
    assert s.liveness_check() is True
    assert [name for name, _ in s.proofs] == ["turn_left", "blink"]
    assert "passed" in face_backend.LIVENESS_LOG.read_text()


def test_camera_check_fails_for_a_photo(film):
    s = film([photo()] * 7 + [photo(turn=40, roll=20)] * 400, ("turn_left", "blink"))
    with pytest.raises(LivenessError, match="Time is up"):
        s.liveness_check()
    assert s.cap is None


def test_empty_chair_is_not_a_failed_try(film):
    s = film([None] * 400, ("turn_left", "blink"))
    with pytest.raises(AuthError) as err:
        s.liveness_check()
    assert not isinstance(err.value, LivenessError)


def test_get_embedding_refuses_a_photo_held_up_after_the_movements(film, monkeypatch):
    s = film([], ("turn_left", "blink"))
    s.proofs = [("turn_left", OTHER), ("blink", OTHER)]
    monkeypatch.setattr(match_model, "embed_faces", lambda crops: np.stack(crops))
    monkeypatch.setattr(s, "_wait_for_neutral_steady", lambda cap: None)
    monkeypatch.setattr(face_backend, "is_neutral_pose", lambda lm, shape: True)
    monkeypatch.setattr(face_backend, "aligned_crop", lambda f, lm: f)
    monkeypatch.setattr(face_backend, "analyze_frame", lambda f: {"ok": True, "reason": "ok", "landmarks": real()})
    with pytest.raises(LivenessError, match="same person"):
        s.get_embedding()
    assert s.cap is None


def _workflow(liveness, embedding):
    from app.workflow import FaceBackend, Workflow
    from storage.db import Database
    state = {"live": lambda: True, "emb": lambda: [0.1]}
    wf = Workflow(Database(":memory:"), FaceBackend(
        lambda: state["emb"](), lambda: state["live"](),
        lambda e: (b"k" * 32, b"h", b"s"), lambda e, h, s: b"k" * 32))
    wf.register("sam")
    state["live"], state["emb"] = liveness, embedding
    return wf


def _raise(exc):
    def run():
        raise exc
    return run


@pytest.mark.parametrize("live, emb", [
    (_raise(LivenessError("Liveness check: photo")), lambda: [0.1]),
    (lambda: True, _raise(LivenessError("Liveness check: face changed")))])
def test_three_photo_tries_lock_the_account(live, emb, tmp_path):
    from app.workflow import LockedOutError
    wf = _workflow(live, emb)
    f = tmp_path / "a.txt"
    f.write_text("x")
    for _ in range(3):
        with pytest.raises(AuthError, match="Liveness"):
            wf.lock("sam", f)
    with pytest.raises(LockedOutError):
        wf.lock("sam", f)
    assert f.read_text() == "x"


def test_empty_chair_never_locks_the_account(tmp_path):
    wf = _workflow(_raise(AuthError("No face seen - look at the camera")), lambda: [0.1])
    f = tmp_path / "a.txt"
    f.write_text("x")
    for _ in range(5):
        with pytest.raises(AuthError, match="No face"):
            wf.lock("sam", f)
