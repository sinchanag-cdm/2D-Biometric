"""M7 - Random-challenge liveness (Member 4).

A printed photo cannot blink or move on request, and a replayed video does not
know which challenge will be asked. So every unlock asks for one random action out
of 8: blink, turn left, turn right, look up, look down, nod, open mouth, smile.

  blink       Eye Aspect Ratio (EAR): eye height / eye width. Open ~0.3, closed ~0.1.
              A blink is open -> closed -> open.
  head turn   Where the nose sits between the two outer eye corners: ~0.5 when looking
              straight. Turning moves it left or right of the starting position.
  look up/down, nod
              Where the nose sits between the eye line and the chin. Looking up moves it
              towards the eyes, looking down towards the chin. A nod is down, then back.
  open mouth  Mouth height / mouth width (Mouth Aspect Ratio).
  smile       Mouth width / face width grows by at least 10%.
  All movements are compared with YOUR face in the first 3 frames, so they work for
  any face shape.

Uses the landmarks from face.detect.get_landmarks() (MediaPipe is loaded once).
Test on your camera:  python -m liveness.liveness   (one random challenge each run)
"""
import random
import time
from pathlib import Path

import numpy as np

TIMEOUT = 12.0         # seconds to complete the challenge, counted from when your face is seen
FACE_WAIT = 15.0       # seconds to wait for a face to appear before giving up
EAR_CLOSED = 0.20      # eye aspect ratio below this = eye closed
EAR_OPEN = 0.25        # eye aspect ratio above this = eye open
YAW_DELTA = 0.12       # how far the nose must move sideways for a head turn
PITCH_DELTA = 0.10     # how far the nose must move up/down (relative to the face) for look up/down/nod
MOUTH_OPEN = 0.35      # mouth height / mouth width above this = mouth open
SMILE_GROWTH = 1.10    # a smile makes the mouth at least 10% wider than at the start
MIRROR_TURN = False    # set True if "turn left" is detected the wrong way round on your camera

LEFT_EYE = [33, 160, 158, 133, 153, 144]       # eye on the left of the image
RIGHT_EYE = [362, 385, 387, 263, 373, 380]     # eye on the right of the image
NOSE_TIP, LEFT_OUTER, RIGHT_OUTER = 1, 33, 263
CHIN = 152
LIP_TOP, LIP_BOTTOM = 13, 14             # inner lips, middle
MOUTH_LEFT, MOUTH_RIGHT = 61, 291        # mouth corners
CHEEK_LEFT, CHEEK_RIGHT = 234, 454       # sides of the face (to measure face width)

CHALLENGES = {
    "blink": "Blink your eyes",
    "turn_left": "Turn your head to your LEFT",
    "turn_right": "Turn your head to your RIGHT",
    "look_up": "Look UP (tilt your head up)",
    "look_down": "Look DOWN (tilt your head down)",
    "nod": "NOD your head (down, then up)",
    "open_mouth": "OPEN your mouth wide",
    "smile": "SMILE (a big smile)",
}


def _pixels(landmarks, shape):
    h, w = shape[:2]
    return np.asarray(landmarks)[:, :2] * np.array([w, h])


def eye_aspect_ratio(landmarks, shape) -> float:
    pts = _pixels(landmarks, shape)

    def ear(idx):
        p1, p2, p3, p4, p5, p6 = (pts[i] for i in idx)
        vertical = np.linalg.norm(p2 - p6) + np.linalg.norm(p3 - p5)
        return vertical / (2.0 * np.linalg.norm(p1 - p4) + 1e-6)

    return float((ear(LEFT_EYE) + ear(RIGHT_EYE)) / 2)


def yaw_ratio(landmarks, shape) -> float:
    pts = _pixels(landmarks, shape)
    left, right, nose = pts[LEFT_OUTER], pts[RIGHT_OUTER], pts[NOSE_TIP]
    return float((nose[0] - left[0]) / (right[0] - left[0] + 1e-6))


def pitch_ratio(landmarks, shape) -> float:
    """Where the nose sits between the eye line and the chin: smaller = looking up."""
    pts = _pixels(landmarks, shape)
    eye_y = (pts[LEFT_OUTER][1] + pts[RIGHT_OUTER][1]) / 2
    return float((pts[NOSE_TIP][1] - eye_y) / (pts[CHIN][1] - eye_y + 1e-6))


def mouth_open_ratio(landmarks, shape) -> float:
    """Mouth height / mouth width: about 0 when closed, 0.4+ when wide open."""
    pts = _pixels(landmarks, shape)
    return float(np.linalg.norm(pts[LIP_TOP] - pts[LIP_BOTTOM])
                 / (np.linalg.norm(pts[MOUTH_LEFT] - pts[MOUTH_RIGHT]) + 1e-6))


def smile_ratio(landmarks, shape) -> float:
    """Mouth width / face width. A smile pulls the mouth corners apart."""
    pts = _pixels(landmarks, shape)
    return float(np.linalg.norm(pts[MOUTH_LEFT] - pts[MOUTH_RIGHT])
                 / (np.linalg.norm(pts[CHEEK_LEFT] - pts[CHEEK_RIGHT]) + 1e-6))


# The last challenge is saved in data/, so the next person (or the next time the
# app starts) never gets the same one again.
LAST_CHALLENGE_FILE = Path("data") / "last_challenge.txt"


def pick_challenge() -> str:
    """ONE random challenge, never the same as the one given last time."""
    path = Path(LAST_CHALLENGE_FILE)
    last = path.read_text().strip() if path.exists() else None
    options = [c for c in CHALLENGES if c != last]
    choice = random.SystemRandom().choice(options)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(choice)
    except OSError:
        pass                    # not being able to save must never block an unlock
    return choice


def warm_up(cap):
    """Load MediaPipe BEFORE a challenge starts. The first detection takes a few
    seconds, and that time must not be taken from the user's challenge time."""
    from face import detect
    from face.camera import read_frame
    detect.get_landmarks(read_frame(cap))


class LivenessChallenge:
    """Feed it landmarks frame by frame with update(); read .status and .instruction.

    status: "running", "passed" or "failed".
    """

    def __init__(self, challenge: str | None = None, timeout: float = TIMEOUT,
                 clock=time.monotonic):
        self.challenge = challenge or pick_challenge()
        self.instruction = CHALLENGES[self.challenge]
        self.timeout = timeout
        self.clock = clock
        self.created = clock()
        self.start = None          # the timer starts when the face is first seen
        self.status = "running"
        self.reason = ""
        self._baseline = []
        self._eye_was_open = False
        self._eye_closed = False
        self._nod_down = False

    def time_left(self) -> float:
        if self.start is None:
            return self.timeout
        return max(0.0, self.timeout - (self.clock() - self.start))

    def update(self, landmarks, shape) -> str:
        if self.status != "running":
            return self.status
        if self.start is None:
            if landmarks is None:
                if self.clock() - self.created > FACE_WAIT:
                    self.status, self.reason = "failed", "No face seen - look at the camera"
                return self.status
            self.start = self.clock()
        if self.time_left() <= 0:
            self.status, self.reason = "failed", "Time is up - please try again"
            return self.status
        if landmarks is None:
            return self.status          # face lost for a moment; the timer keeps running

        if self.challenge == "blink":
            ear = eye_aspect_ratio(landmarks, shape)
            if ear > EAR_OPEN:
                if self._eye_closed and self._eye_was_open:
                    self.status = "passed"
                self._eye_was_open = True
            elif ear < EAR_CLOSED and self._eye_was_open:
                self._eye_closed = True
            return self.status

        # every other challenge compares with YOUR normal face (the first 3 frames)
        measure = {
            "turn_left": yaw_ratio, "turn_right": yaw_ratio,
            "look_up": pitch_ratio, "look_down": pitch_ratio, "nod": pitch_ratio,
            "open_mouth": mouth_open_ratio, "smile": smile_ratio,
        }[self.challenge]
        value = measure(landmarks, shape)
        if len(self._baseline) < 3:
            self._baseline.append(value)
            return self.status
        base = float(np.median(self._baseline))
        moved = value - base

        if self.challenge in ("turn_left", "turn_right"):
            # In the raw (unmirrored) camera image, turning to YOUR left moves the nose right.
            if MIRROR_TURN:
                moved = -moved
            if self.challenge == "turn_left" and moved > YAW_DELTA:
                self.status = "passed"
            elif self.challenge == "turn_right" and moved < -YAW_DELTA:
                self.status = "passed"
        elif self.challenge == "look_up" and moved < -PITCH_DELTA:
            self.status = "passed"
        elif self.challenge == "look_down" and moved > PITCH_DELTA:
            self.status = "passed"
        elif self.challenge == "nod":
            if moved > PITCH_DELTA:
                self._nod_down = True                       # head went down ...
            elif self._nod_down and moved < PITCH_DELTA / 3:
                self.status = "passed"                      # ... and came back up
        elif self.challenge == "open_mouth" and value > MOUTH_OPEN and moved > 0.2:
            self.status = "passed"
        elif self.challenge == "smile" and value > base * SMILE_GROWTH:
            self.status = "passed"
        return self.status


def run_challenge(cap, challenge: str | None = None, on_frame=None):
    """Run one challenge on an open camera. Returns (passed, frames_seen).

    on_frame(frame, challenge) is called for every frame, for a preview window.
    """
    from face import detect
    from face.camera import read_frame

    warm_up(cap)
    ch = LivenessChallenge(challenge)
    frames = []
    while ch.status == "running":
        frame = read_frame(cap)
        frames.append(frame)
        ch.update(detect.get_landmarks(frame), frame.shape)
        if on_frame:
            on_frame(frame, ch)
    return ch.status == "passed", frames


if __name__ == "__main__":
    # Test on your camera: ONE random challenge, like the app does for each person.
    # Run it again for the next person: they get a different challenge.
    import cv2
    from face.camera import open_camera

    def show(frame, ch):
        view = cv2.flip(frame, 1)       # mirror, so it feels like a mirror
        cv2.putText(view, f"{ch.instruction}  ({ch.time_left():.0f}s)", (10, 30),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 200, 255), 2)
        cv2.imshow("liveness test", view)
        cv2.waitKey(1)

    cam = open_camera()
    try:
        ok, _ = run_challenge(cam, on_frame=show)
        print("PASSED" if ok else "FAILED")
    finally:
        cam.release()
        cv2.destroyAllWindows()
