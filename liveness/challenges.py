"""liveness/challenges.py - random-challenge liveness check (Member 4).

Main functions:
    pick_challenges(n=None)        -> list of 2 or 3 random actions (secure random, never repeated back to back)
    ChallengeSession               -> frame-by-frame logic; the UI screens (Phase 5) use this
    run_challenge()                -> True / False   (the function agreed in docs/interfaces.md)
    run_challenge_detailed()       -> ChallengeResult with the reason and sample frames

How one attempt works:
    1. Calibrate: the user looks straight ahead for about 1.5 s; this becomes their baseline.
    2. For each random action: wait until the user faces the camera again,
       then show the prompt and give them TIME_PER_STEP seconds to do it.
    3. Fail if: time runs out, the face disappears, or the user does a DIFFERENT
       action (this stops a replayed video that cycles through every action).

Live test from the repo root:   python -m liveness.challenges
"""
import secrets
import time
from dataclasses import dataclass, field

from liveness import detectors as det

TIME_PER_STEP = 5.0             # seconds allowed for each action
CALIBRATION_SECONDS = 1.5       # how long to measure the straight-ahead baseline
CALIBRATION_TIMEOUT = 5.0       # give up if no usable face during this time
NEUTRAL_TIMEOUT = 4.0           # time to come back to straight-ahead between actions
MAX_FACE_LOST_SECONDS = 1.5     # the face may vanish for this long (fast turns), no longer
MIN_STEPS, MAX_STEPS = 2, 3
STRICT_WRONG_ACTION = True      # fail when the user does a different action than asked

KEEP_FRAMES = 6                 # frames saved during the actions, for the identity check
FRAME_SAMPLE_INTERVAL = 0.3     # seconds between saved frames

PROMPTS = {
    "blink": "Blink twice",
    "turn_left": "Turn your head a little LEFT",
    "turn_right": "Turn your head a little RIGHT",
    "look_up": "Look UP",
    "look_down": "Look DOWN",
    "open_mouth": "Open your mouth wide",
}

FAIL_MESSAGES = {
    "timeout": "Too slow - please try again",
    "face_lost": "Face lost - stay in front of the camera",
    "wrong_action": "Wrong action - please try again",
    "calibration": "Could not see your face clearly - check the light",
    "not_neutral": "Please look straight at the camera",
    "identity_mismatch": "Face does not match",
    "cancelled": "Cancelled",
}

# Opening the mouth moves the chin, which shifts the pitch number, and looking
# up/down can part the lips. These pairs are not treated as "wrong action".
_WATCH_EXCLUDE = {
    "open_mouth": {"look_up", "look_down"},
    "look_up": {"open_mouth"},
    "look_down": {"open_mouth"},
}

_rng = secrets.SystemRandom()
_last_sequence = None


def pick_challenges(n=None):
    """Pick n different random actions (n is 2 or 3 if not given).

    Uses the secrets module, so the order can't be predicted, and never
    returns the same sequence twice in a row.
    """
    global _last_sequence
    if n is None:
        n = secrets.choice(range(MIN_STEPS, MAX_STEPS + 1))
    if not 1 <= n <= len(det.ACTIONS):
        raise ValueError(f"n must be between 1 and {len(det.ACTIONS)}")
    while True:
        seq = _rng.sample(det.ACTIONS, n)
        if seq != _last_sequence or n == len(det.ACTIONS) == 1:
            break
    _last_sequence = seq
    return seq


@dataclass
class Status:
    """What the screen should show right now."""
    state: str                 # calibrate, neutral, action, passed, failed
    prompt: str
    step: int                  # actions finished so far
    total: int
    seconds_left: float = None
    progress: str = ""
    reason: str = ""
    action: str = ""           # the action being asked for right now (used to draw an arrow)

    @property
    def done(self):
        return self.state in ("passed", "failed")

    @property
    def passed(self):
        return self.state == "passed"


@dataclass
class ChallengeResult:
    passed: bool
    reason: str
    actions: list
    frames: list = field(default_factory=list)
    detail: str = ""           # e.g. "did turn_left instead of turn_right" (for testing and the report)


class ChallengeSession:
    """Runs one liveness attempt, one frame at a time.

    Call update(metrics, frame=frame) for every camera frame, where metrics is
    liveness.metrics.all_metrics(...) or None if no single face was found.
    It returns a Status saying what to show. Stop when status.done is True.
    """

    def __init__(self, actions=None, time_per_step=TIME_PER_STEP):
        self.actions = list(actions) if actions else pick_challenges()
        for a in self.actions:
            if a not in det.ACTIONS:
                raise ValueError(f"Unknown action: {a}")
        self.time_per_step = time_per_step
        self.state = "calibrate"
        self.step = 0
        self.reason = ""
        self.detail = ""
        self.base = None
        self.frames = []
        self._samples = []
        self._neutral_run = []
        self._phase_start = None
        self._last_face = None
        self._last_kept = None
        self._detector = None
        self._watchers = []

    # ----- public -----------------------------------------------------------

    def update(self, metrics, now=None, frame=None):
        now = time.monotonic() if now is None else now
        if self.state in ("passed", "failed"):
            return self.status(now)
        if self._phase_start is None:
            self._phase_start = now
            self._last_face = now

        if metrics is None:
            self._neutral_run = []
            if now - self._last_face > MAX_FACE_LOST_SECONDS:
                return self._fail("calibration" if self.state == "calibrate" else "face_lost", now)
            return self._check_timeouts(now)
        self._last_face = now

        if self.state == "calibrate":
            self._samples.append(metrics)
            elapsed = now - self._phase_start
            if elapsed >= CALIBRATION_SECONDS and len(self._samples) >= det.MIN_BASELINE_FRAMES:
                self.base = det.Baseline.from_samples(self._samples)
                self._start_neutral(now)
        elif self.state == "neutral":
            if det.is_neutral(metrics, self.base):
                self._neutral_run.append(metrics)
                if len(self._neutral_run) >= det.NEUTRAL_FRAMES:
                    self.base = det.recentre(self.base, self._neutral_run)
                    self._start_action(now)
            else:
                self._neutral_run = []
        elif self.state == "action":
            self._keep_frame(frame, now)
            target_done = self._detector.update(metrics)
            wrong = [w.action for w in self._watchers if w.update(metrics)]
            if target_done:
                self.step += 1
                if self.step == len(self.actions):
                    self.state = "passed"
                else:
                    self._start_neutral(now)
                return self.status(now)
            if STRICT_WRONG_ACTION and wrong:
                self.detail = f"did {wrong[0]} instead of {self.actions[self.step]}"
                return self._fail("wrong_action", now)
        return self._check_timeouts(now)

    def cancel(self):
        self.state, self.reason = "failed", "cancelled"

    def status(self, now=None):
        now = time.monotonic() if now is None else now
        total = len(self.actions)
        if self.state == "passed":
            return Status("passed", "Liveness check passed", self.step, total)
        if self.state == "failed":
            return Status("failed", FAIL_MESSAGES.get(self.reason, self.reason),
                          self.step, total, reason=self.reason)
        if self.state == "action":
            left = max(0.0, self.time_per_step - (now - self._phase_start))
            action = self.actions[self.step]
            return Status("action", PROMPTS[action], self.step, total,
                          seconds_left=left, progress=self._detector.progress(), action=action)
        if self.state == "neutral":
            return Status("neutral", "Look straight at the camera", self.step, total)
        return Status("calibrate", "Look straight at the camera", self.step, total)

    def result(self):
        detail = self.detail
        if self.state == "failed" and not detail and self.step < len(self.actions):
            detail = f"failed during step {self.step + 1} ({self.actions[self.step]})"
        return ChallengeResult(self.state == "passed", self.reason, list(self.actions),
                               list(self.frames), detail)

    # ----- internal ---------------------------------------------------------

    def _start_neutral(self, now):
        self.state = "neutral"
        self._phase_start = now
        self._neutral_run = []

    def _start_action(self, now):
        action = self.actions[self.step]
        self.state = "action"
        self._phase_start = now
        self._detector = det.make_detector(action, self.base)
        skip = {action} | _WATCH_EXCLUDE.get(action, set())
        self._watchers = [det.PoseDetector(a, self.base, scale=det.WRONG_ACTION_SCALE)
                          for a in det.POSE_ACTIONS if a not in skip]

    def _check_timeouts(self, now):
        elapsed = now - self._phase_start
        if self.state == "calibrate" and elapsed > CALIBRATION_TIMEOUT:
            return self._fail("calibration", now)
        if self.state == "neutral" and elapsed > NEUTRAL_TIMEOUT:
            return self._fail("not_neutral", now)
        if self.state == "action" and elapsed > self.time_per_step:
            self.detail = (f"timed out on {self.actions[self.step]} "
                           f"(progress {self._detector.progress()})")
            return self._fail("timeout", now)
        return self.status(now)

    def _keep_frame(self, frame, now):
        if frame is None or len(self.frames) >= KEEP_FRAMES:
            return
        if self._last_kept is None or now - self._last_kept >= FRAME_SAMPLE_INTERVAL:
            self.frames.append(frame.copy() if hasattr(frame, "copy") else frame)
            self._last_kept = now

    def _fail(self, reason, now):
        self.state, self.reason = "failed", reason
        return self.status(now)


# ---------------------------------------------------------------------------
# Camera version (for testing on its own, and for anything without a UI)
# ---------------------------------------------------------------------------

def _draw(frame, st):
    import cv2
    view = cv2.flip(frame, 1)  # mirror only the picture shown, like a mirror; detection uses the original
    colour = {"passed": (0, 200, 0), "failed": (0, 0, 255)}.get(st.state, (255, 255, 255))
    cv2.putText(view, st.prompt, (10, 35), cv2.FONT_HERSHEY_SIMPLEX, 0.9, colour, 2)
    info = f"step {min(st.step + 1, st.total)}/{st.total}"
    if st.seconds_left is not None:
        info += f"   {st.seconds_left:.1f}s   {st.progress}"
    cv2.putText(view, info, (10, 70), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 0), 2)
    # Arrow showing which way to move. The picture is mirrored, so YOUR right is the screen's right.
    h, w = view.shape[:2]
    cx, cy, L = w // 2, h // 2, min(w, h) // 4
    ends = {"turn_left": (cx - L, cy), "turn_right": (cx + L, cy),
            "look_up": (cx, cy - L), "look_down": (cx, cy + L)}
    if st.state == "action" and st.action in ends:
        cv2.arrowedLine(view, (cx, cy), ends[st.action], (0, 255, 255), 8, tipLength=0.3)
    return view


def run_challenge_detailed(actions=None, show_window=True, cap=None, identity_check=None):
    """Run one full attempt with the webcam.

    cap:            an already open camera (optional); otherwise one is opened and released.
    identity_check: optional function(frames) -> True/False from Member 3's face code,
                    so the person doing the actions is proven to be the enrolled person.
    """
    import cv2
    from face.camera import open_camera, read_frame
    from face.detect import get_landmarks
    from liveness.metrics import all_metrics

    session = ChallengeSession(actions)
    own_camera = cap is None
    if own_camera:
        cap = open_camera()
    try:
        while True:
            frame = read_frame(cap)
            lm = get_landmarks(frame)
            metrics = all_metrics(lm, frame.shape) if lm is not None else None
            st = session.update(metrics, frame=frame)
            if show_window:
                cv2.imshow("FaceLock liveness (press q to cancel)", _draw(frame, st))
                if cv2.waitKey(1) & 0xFF == ord("q"):
                    session.cancel()
                    st = session.status()
            if st.done:
                if show_window:
                    cv2.imshow("FaceLock liveness (press q to cancel)", _draw(frame, st))
                    cv2.waitKey(1500)
                break
    finally:
        if own_camera:
            cap.release()
        if show_window:
            cv2.destroyAllWindows()

    result = session.result()
    if result.passed and identity_check is not None and not identity_check(result.frames):
        result.passed, result.reason = False, "identity_mismatch"
    return result


def run_challenge(**kwargs):
    """Agreed interface: True if a live person completed every random action."""
    return run_challenge_detailed(**kwargs).passed


def _log(result, path=None, label="real"):
    """Append one line per attempt to data/liveness_log.txt (for testing and the report)."""
    from datetime import datetime
    from pathlib import Path
    path = path or Path(__file__).resolve().parent.parent / "data" / "liveness_log.txt"
    path.parent.mkdir(exist_ok=True)
    outcome = "PASS" if result.passed else f"FAIL {result.reason}"
    line = (f"{datetime.now():%Y-%m-%d %H:%M:%S}  {label:<6} {outcome:<22} "
            f"{','.join(result.actions):<35} {result.detail}")
    with open(path, "a", encoding="utf-8") as f:
        f.write(line.rstrip() + "\n")


if __name__ == "__main__":
    import sys
    label = sys.argv[1] if len(sys.argv) > 1 else "real"   # "real" or "photo" (for spoof trials)
    r = run_challenge_detailed()
    print("Actions:", ", ".join(r.actions))
    print("PASSED" if r.passed else f"FAILED: {FAIL_MESSAGES.get(r.reason, r.reason)}  {r.detail}")
    _log(r, label=label)
