"""tests/test_challenges.py - liveness tests with simulated face numbers (Member 4).

No camera needed. Run from the repo root:   python -m pytest tests/test_challenges.py -v
"""
import pytest

from liveness import challenges as ch
from liveness import detectors as det

FPS = 15
NEUTRAL = {"eye": 0.30, "mouth": 0.02, "yaw": 0.50, "pitch": 0.50}
LEFT = dict(NEUTRAL, yaw=0.70)
RIGHT = dict(NEUTRAL, yaw=0.30)
UP = dict(NEUTRAL, pitch=0.40)
DOWN = dict(NEUTRAL, pitch=0.60)
MOUTH = dict(NEUTRAL, mouth=0.50)
CLOSED_EYES = dict(NEUTRAL, eye=0.10)
BASE = det.Baseline(**NEUTRAL)


class Clock:
    """Feeds frames into a session at a fixed frame rate with a fake clock."""

    def __init__(self, session):
        self.s, self.t = session, 0.0

    def feed(self, metrics, seconds):
        st = None
        for _ in range(max(1, int(seconds * FPS))):
            st = self.s.update(metrics, now=self.t, frame=None)
            self.t += 1 / FPS
            if st.done:
                break
        return st

    def blink(self):
        self.feed(CLOSED_EYES, 0.15)
        return self.feed(NEUTRAL, 0.3)


def calibrated(actions):
    clock = Clock(ch.ChallengeSession(actions))
    st = clock.feed(NEUTRAL, ch.CALIBRATION_SECONDS + 0.4)
    assert st.state == "action"
    return clock


# ----- random picking ----------------------------------------------------------

def test_pick_has_2_or_3_different_actions():
    for _ in range(200):
        seq = ch.pick_challenges()
        assert 2 <= len(seq) <= 3
        assert len(set(seq)) == len(seq)
        assert all(a in det.ACTIONS for a in seq)


def test_pick_never_repeats_the_same_sequence_twice_in_a_row():
    prev = ch.pick_challenges(2)
    for _ in range(200):
        cur = ch.pick_challenges(2)
        assert cur != prev
        prev = cur


# ----- detectors -----------------------------------------------------------------

def test_blink_detector_counts_two_blinks():
    d = det.BlinkDetector(BASE)
    seq = [NEUTRAL, CLOSED_EYES, CLOSED_EYES, NEUTRAL, NEUTRAL, CLOSED_EYES, NEUTRAL]
    results = [d.update(m) for m in seq]
    assert results[-1] is True
    assert d.count == 2


def test_eyes_closed_too_long_is_not_a_blink():
    d = det.BlinkDetector(BASE)
    for _ in range(det.BLINK_MAX_CLOSED_FRAMES + 5):
        d.update(CLOSED_EYES)
    d.update(NEUTRAL)
    assert d.count == 0


@pytest.mark.parametrize("action,metrics", [
    ("turn_left", LEFT), ("turn_right", RIGHT), ("look_up", UP),
    ("look_down", DOWN), ("open_mouth", MOUTH),
])
def test_pose_needs_to_be_held(action, metrics):
    d = det.PoseDetector(action, BASE)
    assert [d.update(metrics) for _ in range(det.HOLD_FRAMES)][-1] is True
    d2 = det.PoseDetector(action, BASE)
    d2.update(metrics)
    assert d2.update(NEUTRAL) is False  # one frame is not enough


def test_baseline_ignores_a_blink_during_calibration():
    samples = [NEUTRAL] * 9 + [CLOSED_EYES]
    assert det.Baseline.from_samples(samples).eye == pytest.approx(0.30)


# ----- full sessions --------------------------------------------------------------

def test_real_user_passes_blink_then_turn_left():
    c = calibrated(["blink", "turn_left"])
    c.blink()
    st = c.blink()
    assert st.state == "action" and st.step == 1
    st = c.feed(LEFT, 0.5)
    assert st.passed


def test_three_steps_with_return_to_neutral():
    c = calibrated(["turn_left", "open_mouth", "turn_right"])
    assert c.feed(LEFT, 0.5).state == "neutral"
    assert c.feed(NEUTRAL, 0.2).state == "action"
    assert c.feed(MOUTH, 0.5).state == "neutral"
    c.feed(NEUTRAL, 0.2)
    assert c.feed(RIGHT, 0.5).passed


def test_printed_photo_times_out():
    c = calibrated(["blink", "turn_left"])
    st = c.feed(NEUTRAL, ch.TIME_PER_STEP + 1)
    assert st.state == "failed" and st.reason == "timeout"


def test_wrong_direction_fails():
    c = calibrated(["turn_left", "blink"])
    st = c.feed(RIGHT, 0.5)
    assert st.state == "failed" and st.reason == "wrong_action"


def test_video_doing_every_action_fails():
    """A replayed video that cycles through all actions hits a wrong one first."""
    c = calibrated(["look_down", "turn_left"])
    st = c.feed(UP, 0.5)
    assert st.state == "failed" and st.reason == "wrong_action"


def test_open_mouth_does_not_trigger_look_up():
    c = calibrated(["open_mouth", "blink"])
    st = c.feed(dict(MOUTH, pitch=0.40), 0.5)  # chin drops, pitch changes too
    assert st.state == "neutral" and st.step == 1


def test_face_lost_fails():
    c = calibrated(["blink", "turn_left"])
    st = c.feed(None, ch.MAX_FACE_LOST_SECONDS + 0.5)
    assert st.state == "failed" and st.reason == "face_lost"


def test_short_face_loss_is_allowed():
    c = calibrated(["turn_left", "blink"])
    c.feed(None, 0.3)
    assert c.feed(LEFT, 0.5).state == "neutral"


def test_no_face_at_start_fails_calibration():
    c = Clock(ch.ChallengeSession(["blink", "turn_left"]))
    st = c.feed(None, 2)
    assert st.state == "failed" and st.reason == "calibration"


def test_not_returning_to_neutral_fails():
    c = calibrated(["turn_left", "blink"])
    c.feed(LEFT, 0.5)
    st = c.feed(LEFT, ch.NEUTRAL_TIMEOUT + 1)
    assert st.state == "failed" and st.reason == "not_neutral"


def test_cancel():
    s = ch.ChallengeSession(["blink", "turn_left"])
    s.cancel()
    assert s.status().state == "failed" and s.result().reason == "cancelled"


def test_slow_slouch_between_steps_is_fine():
    """Pitch drifts a little after calibration; the next step should still start."""
    c = calibrated(["turn_left", "look_up"])
    assert c.feed(LEFT, 0.3).state == "neutral"
    drift = dict(NEUTRAL, pitch=0.54)            # 0.04 off from calibration, below the 0.05 threshold
    assert c.feed(drift, 0.3).state == "action"
    assert c.feed(dict(drift, pitch=0.48), 0.5).passed   # looks up 0.06 from the NEW straight position


def test_logging_label(tmp_path):
    r = ch.ChallengeResult(False, "timeout", ["blink", "turn_left"], detail="timed out on blink")
    ch._log(r, tmp_path / "log.txt", label="photo")
    assert "photo" in (tmp_path / "log.txt").read_text()
