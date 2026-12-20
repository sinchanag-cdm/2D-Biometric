"""liveness/detectors.py - action detectors for liveness (Member 4).

Every detector works on the numbers from liveness/metrics.py:
    {"eye": ..., "mouth": ..., "yaw": ..., "pitch": ...}

and compares them with a Baseline: the user's own values while looking
straight at the camera, measured at the start of every challenge. Comparing
with the user's own baseline (instead of fixed numbers) is what makes the
checks work for different faces, glasses and cameras.

This file has no camera or MediaPipe code, so it can be tested with fake numbers.

Actions:  blink, turn_left, turn_right, look_up, look_down, open_mouth
"""
import statistics
from dataclasses import dataclass

# ---------------------------------------------------------------------------
# Thresholds. Tune these with your numbers from:  python -m liveness.metrics
# Later the team can move them into config.py.
# ---------------------------------------------------------------------------
BLINK_CLOSED_RATIO = 0.70       # eye counts as closed below 70% of your normal open value
BLINK_OPEN_RATIO = 0.85         # ... and open again above 85% of it
BLINK_MAX_CLOSED_FRAMES = 15    # eyes shut longer than this is not a blink
BLINKS_REQUIRED = 2             # "blink twice"

YAW_DELTA = 0.12                # how far yaw must move from straight-ahead to count as a turn
PITCH_DELTA = 0.05              # how far pitch must move to count as looking up/down
MOUTH_OPEN_DELTA = 0.20         # how much the mouth ratio must rise above your closed value
HOLD_FRAMES = 3                 # a pose must be held this many frames in a row

# "Back to neutral" between two actions just means "not doing any action":
# every movement is below this fraction of its threshold.
NEUTRAL_FRACTION = 0.9
NEUTRAL_FRAMES = 3              # ...for this many frames in a row

# A different action counts as "wrong" only if it is this much bigger than
# normal, so small natural head movements don't fail a real user.
WRONG_ACTION_SCALE = 1.5

# The webcam image is not mirrored, so turning to YOUR left makes yaw go UP.
# If the metrics viewer shows the opposite on your laptop, set FLIP_YAW = True.
FLIP_YAW = False
# Looking UP should make pitch go DOWN. If it's the opposite, set FLIP_PITCH = True.
FLIP_PITCH = False

MIN_BASELINE_FRAMES = 8

POSE_ACTIONS = ("turn_left", "turn_right", "look_up", "look_down", "open_mouth")
ACTIONS = ("blink",) + POSE_ACTIONS


@dataclass
class Baseline:
    """The user's own values while looking straight at the camera."""
    eye: float
    mouth: float
    yaw: float
    pitch: float

    @classmethod
    def from_samples(cls, samples):
        """Median of several frames, so one blink during calibration doesn't spoil it."""
        if len(samples) < MIN_BASELINE_FRAMES:
            raise ValueError(f"Need at least {MIN_BASELINE_FRAMES} frames, got {len(samples)}")
        return cls(*(statistics.median([s[k] for s in samples])
                     for k in ("eye", "mouth", "yaw", "pitch")))


def left_amount(m, base):
    """Positive when the head turns to the user's left."""
    d = m["yaw"] - base.yaw
    return -d if FLIP_YAW else d


def up_amount(m, base):
    """Positive when the user looks up."""
    d = base.pitch - m["pitch"]
    return -d if FLIP_PITCH else d


def is_neutral(m, base):
    """True when the user is not doing any action (head roughly straight, mouth closed)."""
    return (abs(left_amount(m, base)) < YAW_DELTA * NEUTRAL_FRACTION
            and abs(up_amount(m, base)) < PITCH_DELTA * NEUTRAL_FRACTION
            and (m["mouth"] - base.mouth) < MOUTH_OPEN_DELTA * NEUTRAL_FRACTION)


def recentre(base, neutral_samples):
    """New baseline with yaw and pitch taken from the latest straight-ahead frames.

    People slowly lean or slouch during an attempt, so before each action the
    "straight" head position is measured again. Eye and mouth values are kept.
    """
    return Baseline(
        eye=base.eye,
        mouth=base.mouth,
        yaw=statistics.median([s["yaw"] for s in neutral_samples]),
        pitch=statistics.median([s["pitch"] for s in neutral_samples]),
    )


class BlinkDetector:
    """Counts blinks: the eye ratio drops below the closed level, then comes back up."""
    action = "blink"

    def __init__(self, base, required=BLINKS_REQUIRED):
        self.base = base
        self.required = required
        self.count = 0
        self.closed_frames = 0

    def update(self, m):
        """Feed one frame's metrics. Returns True once enough blinks are counted."""
        eye = m["eye"]
        if eye < self.base.eye * BLINK_CLOSED_RATIO:
            self.closed_frames += 1
        elif eye > self.base.eye * BLINK_OPEN_RATIO:
            if 0 < self.closed_frames <= BLINK_MAX_CLOSED_FRAMES:
                self.count += 1
            self.closed_frames = 0
        return self.count >= self.required

    def progress(self):
        return f"{self.count}/{self.required}"


class PoseDetector:
    """Detects a held pose: head turn, look up/down, or open mouth."""

    def __init__(self, action, base, scale=1.0):
        if action not in POSE_ACTIONS:
            raise ValueError(f"Unknown pose action: {action}")
        self.action = action
        self.base = base
        self.scale = scale
        self.held = 0

    def _measure(self, m):
        """Return (how far the user has moved in this direction, how far is needed)."""
        if self.action == "turn_left":
            return left_amount(m, self.base), YAW_DELTA
        if self.action == "turn_right":
            return -left_amount(m, self.base), YAW_DELTA
        if self.action == "look_up":
            return up_amount(m, self.base), PITCH_DELTA
        if self.action == "look_down":
            return -up_amount(m, self.base), PITCH_DELTA
        return m["mouth"] - self.base.mouth, MOUTH_OPEN_DELTA  # open_mouth

    def update(self, m):
        """Feed one frame's metrics. Returns True once the pose is held long enough."""
        value, needed = self._measure(m)
        if value >= needed * self.scale:
            self.held += 1
        else:
            self.held = 0
        return self.held >= HOLD_FRAMES

    def progress(self):
        return f"{min(self.held, HOLD_FRAMES)}/{HOLD_FRAMES}"


def make_detector(action, base, scale=1.0):
    """Create the right detector for an action name."""
    if action == "blink":
        return BlinkDetector(base)
    return PoseDetector(action, base, scale)
