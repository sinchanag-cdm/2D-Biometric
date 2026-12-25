import numpy as np

from liveness.liveness import LEFT_EYE, RIGHT_EYE, LivenessChallenge, eye_aspect_ratio, yaw_ratio

SHAPE = (480, 640, 3)


def fake_face(eye_open=0.3, nose_x=0.5, nose_y=0.45, mouth_open=0.0, mouth_w=0.10):
    """478 landmarks with just the points liveness uses set to sensible places.
    nose_y: nose between eye line (0) and chin (1). mouth_w: mouth width (of frame width)."""
    lm = np.full((478, 3), 0.5)
    for eye, cx in ((LEFT_EYE, 0.40), (RIGHT_EYE, 0.60)):
        w = 0.06                                      # eye width (of frame width)
        half_h = eye_open * w * 640 / 480 / 2         # so EAR comes out as eye_open
        p1, p2, p3, p4, p5, p6 = eye
        lm[p1, :2] = (cx - w / 2, 0.4)
        lm[p4, :2] = (cx + w / 2, 0.4)
        for top, bottom, x in ((p2, p6, cx - w / 6), (p3, p5, cx + w / 6)):
            lm[top, :2] = (x, 0.4 - half_h)
            lm[bottom, :2] = (x, 0.4 + half_h)
    lm[152, :2] = (0.5, 0.7)                          # chin
    lm[1, :2] = (0.37 + nose_x * 0.26, 0.4 + nose_y * 0.3)   # nose
    lm[234, :2] = (0.30, 0.5)                         # face sides
    lm[454, :2] = (0.70, 0.5)
    lm[61, :2] = (0.5 - mouth_w / 2, 0.6)             # mouth corners
    lm[291, :2] = (0.5 + mouth_w / 2, 0.6)
    gap = mouth_open * mouth_w * 640 / 480            # so mouth ratio comes out as mouth_open
    lm[13, :2] = (0.5, 0.6 - gap / 2)
    lm[14, :2] = (0.5, 0.6 + gap / 2)
    return lm


def start(name, **normal):
    ch = LivenessChallenge(name, clock=Clock())
    for _ in range(3):
        ch.update(fake_face(**normal), SHAPE)          # your normal face
    return ch


class Clock:
    t = 0.0

    def __call__(self):
        return self.t


def test_ear_and_yaw_values():
    assert abs(eye_aspect_ratio(fake_face(0.3), SHAPE) - 0.3) < 0.01
    assert abs(yaw_ratio(fake_face(nose_x=0.5), SHAPE) - 0.5) < 0.01


def test_blink_passes_only_after_open_closed_open():
    ch = LivenessChallenge("blink", clock=Clock())
    assert ch.update(fake_face(0.3), SHAPE) == "running"
    assert ch.update(fake_face(0.1), SHAPE) == "running"
    assert ch.update(fake_face(0.3), SHAPE) == "passed"


def test_closed_eyes_photo_does_not_pass():
    ch = LivenessChallenge("blink", clock=Clock())
    for _ in range(20):
        ch.update(fake_face(0.3), SHAPE)       # a photo never blinks
    assert ch.status == "running"


def test_turn_left_and_wrong_direction():
    ch = LivenessChallenge("turn_left", clock=Clock())
    for _ in range(3):
        ch.update(fake_face(nose_x=0.5), SHAPE)
    assert ch.update(fake_face(nose_x=0.3), SHAPE) == "running"    # wrong way
    assert ch.update(fake_face(nose_x=0.7), SHAPE) == "passed"


def test_turn_right():
    ch = LivenessChallenge("turn_right", clock=Clock())
    for _ in range(3):
        ch.update(fake_face(nose_x=0.5), SHAPE)
    assert ch.update(fake_face(nose_x=0.3), SHAPE) == "passed"


def test_timeout_fails():
    clock = Clock()
    ch = LivenessChallenge("blink", timeout=5, clock=clock)
    ch.update(fake_face(), SHAPE)                  # face seen: timer starts
    clock.t = 6
    assert ch.update(fake_face(), SHAPE) == "failed"


def test_timer_waits_for_the_face():
    clock = Clock()
    ch = LivenessChallenge("blink", timeout=5, clock=clock)
    clock.t = 4
    ch.update(None, SHAPE)                         # no face yet: time not counted
    assert ch.time_left() == 5
    clock.t = 6
    ch.update(fake_face(0.3), SHAPE)               # face appears at t=6
    clock.t = 10
    ch.update(fake_face(0.1), SHAPE)
    assert ch.update(fake_face(0.3), SHAPE) == "passed"


def test_no_face_at_all_fails():
    from liveness import liveness
    clock = Clock()
    ch = LivenessChallenge("blink", clock=clock)
    clock.t = liveness.FACE_WAIT + 1
    assert ch.update(None, SHAPE) == "failed"


def test_never_same_challenge_twice_in_a_row():
    picks = [LivenessChallenge().challenge for _ in range(50)]
    assert all(a != b for a, b in zip(picks, picks[1:]))


def test_challenge_is_random_and_uses_all_eight():
    from liveness.liveness import CHALLENGES
    seen = {LivenessChallenge().challenge for _ in range(200)}
    assert seen == set(CHALLENGES) and len(seen) == 8


def test_look_up_and_down():
    ch = start("look_up")
    assert ch.update(fake_face(nose_y=0.55), SHAPE) == "running"    # down is wrong way
    assert ch.update(fake_face(nose_y=0.30), SHAPE) == "passed"
    ch = start("look_down")
    assert ch.update(fake_face(nose_y=0.30), SHAPE) == "running"
    assert ch.update(fake_face(nose_y=0.60), SHAPE) == "passed"


def test_nod_needs_down_then_back_up():
    ch = start("nod")
    assert ch.update(fake_face(nose_y=0.45), SHAPE) == "running"    # not moved yet
    assert ch.update(fake_face(nose_y=0.60), SHAPE) == "running"    # down ...
    assert ch.update(fake_face(nose_y=0.46), SHAPE) == "passed"     # ... and back


def test_open_mouth():
    ch = start("open_mouth")
    assert ch.update(fake_face(mouth_open=0.15), SHAPE) == "running"  # just talking
    assert ch.update(fake_face(mouth_open=0.50), SHAPE) == "passed"


def test_smile():
    ch = start("smile")
    assert ch.update(fake_face(mouth_w=0.104), SHAPE) == "running"    # tiny change
    assert ch.update(fake_face(mouth_w=0.12), SHAPE) == "passed"


def test_still_photo_passes_nothing():
    from liveness.liveness import CHALLENGES
    for name in CHALLENGES:
        ch = start(name)
        for _ in range(30):
            ch.update(fake_face(), SHAPE)
        assert ch.status == "running", name



def test_no_repeat_even_after_app_restart(tmp_path, monkeypatch):
    from liveness import liveness
    first = liveness.pick_challenge()
    assert liveness.LAST_CHALLENGE_FILE.read_text() == first
    for _ in range(20):                       # each call is like a new person
        nxt = liveness.pick_challenge()
        assert nxt != first
        first = nxt
