"""M7 - Liveness: is a real head in front of the camera, or a picture of one? (Member 4)

Every face check asks for TWO actions, in a random order:

  1. Move your head: turn left, turn right, tilt up or tilt down (random).
  2. Do something with your face: blink, open your mouth wide or smile wide (random).

That makes 24 different checks (4 head moves x 3 face actions x 2 orders). One that was used
in the last 12 checks is not given again, so the next person always gets a different one.

Why a photo fails
  Head turn   Your nose sticks out and your ears lie further back, so when a real head turns,
              the nose moves much more than the cheeks. A photo is flat: however you turn,
              tilt or rotate it, all its points move together like points on a sheet of
              paper. That sheet movement can be calculated exactly (a homography). What
              is left over is the DEPTH. Flat photo: about 0.00 to 0.05. Real head turned
              20 degrees or more: about 0.07 to 0.11.
  Head tilt   The same, looking up or down. Measured on 7 pictures of a real face, tilted in
              3D by 16 degrees or more: 0.040 to 0.114. The same pictures as a flat photo,
              tilted up to 50 degrees: 0.005 to 0.032.
  Blink       The eyes must close to 60% of YOUR normal opening or less, and open again
  Mouth       while the head stays still. Tilting a photo makes the eyes look narrower too,
              so a face that changes its height at that moment is not counted.
  Smile       The mouth must get clearly wider than YOUR normal mouth, with a still head.

It also fails when the face leaves the picture (that is the moment to swap a person for a
photo), and when the head is turned to the wrong side or at the wrong time.
app/face_backend.py then checks that the person who did the actions is the person whose
pictures are compared.

What this can NOT stop with a normal 2D webcam: a video of you that happens to show the
right actions in the right order, or a good 3D mask.

Uses the landmarks from face.detect (MediaPipe is loaded once).
Test on your camera:  python -m liveness.liveness   (one random check each run)
"""
import random
import time
from pathlib import Path

import cv2
import numpy as np

STEP_TIME = 12.0       # seconds for each action, counted from when you look straight
FACE_WAIT = 15.0       # seconds to wait for a face to appear before giving up
LOST_TIME = 0.7        # face away for longer than this = start again
NORMAL_FRAMES = 5      # pictures of your normal, straight face to compare with
HOLD_FRAMES = 3        # a turn must be seen in this many pictures one after the other

TURN_DEGREES = 20      # how far the head must turn
TURN_DEPTH = 0.065     # how much of the movement a flat sheet can not explain ...
NOSE_DEPTH = 0.095     # ... and the same for the nose alone (both relative to the eye distance)
TILT_DEGREES = 13      # how far the head must tilt up or down ...
TILT_DEPTH = 0.038     # ... with this much depth (a flat photo gave at most 0.032) ...
TILT_NOSE = 0.060      # ... this much at the nose (a flat photo gave at most 0.029) ...
TILT_NOSE_MOVE = 0.06  # ... and the nose this much closer to the eyes (up) or the chin (down)
WRONG_TURN = 18        # turned this far when something else was asked = failed
STRAIGHT = 9           # within this many degrees of your normal face = looking straight
RELAXED = 6            # within this many degrees: good enough for a picture to recognise you
STILL = 12             # a blink or open mouth counts only within this many degrees ...
STILL_SHAPE = 0.10     # ... and if the face kept its height and width within 10%

EYE_CLOSED = 0.60      # eye opening below 60% of your normal = closed
EYE_OPEN = 0.80        # above 80% of your normal = open again
MIN_EYE = 0.12         # eyes more closed than this from the start can't be used for a blink
MOUTH_OPEN = 0.35      # mouth height / mouth width above this = mouth open
MOUTH_CHANGE = 0.25    # and at least this much more than your normal mouth
SMILE_WIDER = 1.15     # mouth at least 15% wider than your normal mouth = a wide smile
EDGE = 0.01            # the whole face must be inside the picture, this far from the edge
MIRROR_TURN = False    # set True if "turn left" is detected the wrong way round on your camera

LEFT_EYE = [33, 160, 158, 133, 153, 144]       # eye on the left of the image
RIGHT_EYE = [362, 385, 387, 263, 373, 380]     # eye on the right of the image
NOSE_TIP, LEFT_OUTER, RIGHT_OUTER = 1, 33, 263
FOREHEAD, NOSE_BASE, CHIN = 10, 2, 152
LIP_TOP, LIP_BOTTOM = 13, 14             # inner lips, middle
MOUTH_LEFT, MOUTH_RIGHT = 61, 291        # mouth corners
NOSE = [1, 4, 5]
# points that do not move when you blink, talk or smile: nose, eye corners, brows, forehead, ears
FIRM = [1, 2, 4, 5, 6, 8, 9, 10, 33, 46, 48, 50, 54, 67, 70, 98, 105, 107, 109, 116, 123, 127,
        129, 133, 151, 168, 193, 195, 197, 234, 263, 276, 278, 280, 284, 297, 300, 327, 334,
        336, 338, 345, 352, 356, 358, 362, 417, 454]
NOSE_ROWS = [FIRM.index(i) for i in NOSE]

INSTRUCTIONS = {
    "turn_left": "Turn your head to your LEFT",
    "turn_right": "Turn your head to your RIGHT",
    "tilt_up": "Tilt your head UP",
    "tilt_down": "Tilt your head DOWN",
    "blink": "Look straight and BLINK your eyes",
    "open_mouth": "Look straight and OPEN your mouth wide",
    "smile": "Look straight and SMILE wide",
}
TURNS, TILTS = ("turn_left", "turn_right"), ("tilt_up", "tilt_down")
FACE_ACTIONS = ("blink", "open_mouth", "smile")
CHALLENGES = [pair for head in TURNS + TILTS for action in FACE_ACTIONS
              for pair in ((head, action), (action, head))]
NOT_AGAIN = 12         # a check is not repeated within this many checks


def _pixels(landmarks, shape):
    h, w = shape[:2]
    return np.asarray(landmarks, dtype=np.float64)[:, :2] * np.array([w, h])


def eye_aspect_ratio(landmarks, shape) -> float:
    """Eye height / eye width: about 0.2 to 0.35 when open, near 0 when closed."""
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


def mouth_width(landmarks, shape) -> float:
    """Mouth corner to mouth corner / eye to eye. Grows when you smile."""
    pts = _pixels(landmarks, shape)
    return float(np.linalg.norm(pts[MOUTH_LEFT] - pts[MOUTH_RIGHT])
                 / (np.linalg.norm(pts[LEFT_OUTER] - pts[RIGHT_OUTER]) + 1e-6))


def face_shape(landmarks, shape) -> float:
    """Forehead to nose / eye to eye. Tilting or turning a photo changes this number."""
    pts = _pixels(landmarks, shape)
    return float(np.linalg.norm(pts[FOREHEAD] - pts[NOSE_BASE])
                 / (np.linalg.norm(pts[LEFT_OUTER] - pts[RIGHT_OUTER]) + 1e-6))


def head_angles(landmarks, shape):
    """(turn, tilt) in degrees. Same numbers as face.detect.head_angles()."""
    h, w = shape[:2]
    pts = np.asarray(landmarks, dtype=np.float64) * [w, h, w]
    across, down = pts[RIGHT_OUTER] - pts[LEFT_OUTER], pts[152] - pts[FOREHEAD]
    return (float(np.degrees(np.arctan2(across[2], across[0]))),
            float(np.degrees(np.arctan2(down[2], down[1]))))


def depth_seen(normal, landmarks, shape):
    """(all, nose): how badly a FLAT SHEET explains the movement from `normal` to now.

    The best possible sheet movement (shift, zoom, rotate, turn, tilt: a homography) is
    calculated and taken away. What remains is caused by depth, relative to the eye distance.
    """
    before, now = _pixels(normal, shape)[FIRM], _pixels(landmarks, shape)[FIRM]
    sheet, _ = cv2.findHomography(before, now, 0)
    if sheet is None:
        return 0.0, 0.0
    left = np.linalg.norm(cv2.perspectiveTransform(before[None], sheet)[0] - now, axis=1)
    eyes = np.linalg.norm(now[FIRM.index(LEFT_OUTER)] - now[FIRM.index(RIGHT_OUTER)]) + 1e-6
    return float(np.sqrt((left ** 2).mean()) / eyes), float(left[NOSE_ROWS].mean() / eyes)


# The last checks are saved in data/, so the next person (or the next time the
# app starts) never gets the same one again.
LAST_CHALLENGE_FILE = Path("data") / "last_challenge.txt"


def pick_challenge(head_only: bool = False, without=()):
    """Two actions in a random order, different from the checks given just before.

    head_only: one head movement, for the shorter check. A head movement shows depth, so a photo fails.
    without: face actions that the camera couldn't see before, for example a blink behind glasses.
    One of the others is asked instead. The head movement always stays."""
    path = Path(LAST_CHALLENGE_FILE)
    try:
        recent = path.read_text().split()[-NOT_AGAIN:]
    except OSError:
        recent = []
    fresh = [(move,) for move in TURNS + TILTS] if head_only else [
        c for c in CHALLENGES if "+".join(c) not in recent]
    if not head_only and set(FACE_ACTIONS) - set(without):
        fresh = [c for c in fresh if not set(c) & set(without)] or [
            c for c in CHALLENGES if not set(c) & set(without)]
    if recent:                  # and no action of the last check, so it also looks different
        before = recent[-1].split("+")
        fresh = [c for c in fresh if not set(c) & set(before)] or fresh
    choice = random.SystemRandom().choice(fresh)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join([*recent, "+".join(choice)][-NOT_AGAIN:]))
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

    status: "running", "passed" or "failed" (then .reason says why).
    .proof: set to the name of an action for the one frame in which it was completed, so
    the caller can keep that picture and check later who was in it.
    """

    def __init__(self, steps=None, step_time: float = STEP_TIME, clock=time.monotonic):
        self.steps = tuple(steps or pick_challenge())
        self.step_time = step_time
        self.clock = clock
        self.created = self.step_start = self.last_seen = clock()
        self.step = 0
        self.status, self.reason, self.proof = "running", "", None
        self.normal = None             # landmarks of your straight face
        self.best = {"turn": 0.0, "depth": 0.0, "nose": 0.0, "eye": 1.0, "mouth": 0.0,
                     "tilt": 0.0, "smile": 1.0}   # for the log
        self._first, self._seen = [], False
        self._ready = False            # looking straight, so the next action may start
        self._held = 0
        self._closed = False
        self._hint = "Look straight at the camera"

    @property
    def challenge(self) -> str:
        return "+".join(self.steps)

    @property
    def instruction(self) -> str:
        return self._hint

    def time_left(self) -> float:
        return max(0.0, self.step_time - (self.clock() - self.step_start))

    def _fail(self, reason):
        self.status, self.reason = "failed", reason
        return self.status

    def update(self, landmarks, shape) -> str:
        self.proof = None
        if self.status != "running":
            return self.status
        now = self.clock()
        if landmarks is None:
            if not self._seen:
                if now - self.created > FACE_WAIT:
                    return self._fail("No face seen - look at the camera")
            elif self.normal is None:
                self._first = []                               # nothing was proved yet
            elif now - self.last_seen > LOST_TIME:
                return self._fail("Your face left the picture, or there were two faces")
            self._held = 0
            if self._seen and self.time_left() <= 0:
                return self._fail("Time is up - please try again")
            return self.status
        if not self._seen:
            self._seen, self.step_start = True, now            # the timer starts now
        elif self.normal is not None and now - self.last_seen > LOST_TIME:
            return self._fail("Your face left the picture, or there were two faces")
        self.last_seen = now
        if self.time_left() <= 0:
            return self._fail("Time is up - please try again")

        xy = np.asarray(landmarks)[:, :2]
        if xy.min() < EDGE or xy.max() > 1 - EDGE:             # cut-off faces give wild numbers
            self._held = 0
            self._hint = "Move so that your whole face is in the picture"
            return self.status

        if self.normal is None:
            self._learn_normal(landmarks, shape)
            return self.status

        turn, tilt = head_angles(landmarks, shape)
        turn, tilt = turn - self._turn, tilt - self._tilt      # + = to your left
        if MIRROR_TURN:
            turn = -turn
        straight = abs(turn) < STRAIGHT and abs(tilt) < STILL
        if not self._ready:
            self._hint = "Look straight at the camera"
            if straight:
                self._ready, self.step_start = True, now
            return self.status

        want = self.steps[self.step]
        self._hint = INSTRUCTIONS[want]
        done = (self._turned(want, turn, tilt, landmarks, shape) if want in TURNS
                else self._tilted(want, turn, tilt, landmarks, shape) if want in TILTS
                else self._face_action(want, turn, tilt, landmarks, shape))
        if self.status == "running" and done:
            self.proof = want
            self.step += 1
            self._held, self._closed, self._ready, self.step_start = 0, False, False, now
            if self.step == len(self.steps):
                self.status = "passed"
        return self.status

    def relaxed(self, landmarks, shape) -> bool:
        """Is this your normal, straight face: eyes open, no smile? Such a picture can be used to
        recognise you, so the camera doesn't have to take them afterwards."""
        if self.normal is None or landmarks is None:
            return False
        turn, tilt = head_angles(landmarks, shape)
        return (abs(turn - self._turn) < RELAXED and abs(tilt - self._tilt) < RELAXED
                and eye_aspect_ratio(landmarks, shape) > EYE_OPEN * self._eye
                and mouth_width(landmarks, shape) < 1.07 * self._width)

    def _learn_normal(self, landmarks, shape):
        """The first pictures, if they look alike, are your normal face."""
        turn, _tilt = head_angles(landmarks, shape)
        self._hint = "Look straight at the camera"
        if abs(turn) > 15:
            self._first = []
            return
        self._first = (self._first + [np.asarray(landmarks, dtype=np.float64)])[-NORMAL_FRAMES:]
        if len(self._first) < NORMAL_FRAMES:
            return
        angles = np.array([head_angles(x, shape) for x in self._first])
        if np.ptp(angles, axis=0).max() > 6:
            return                                             # still moving
        eyes = [eye_aspect_ratio(x, shape) for x in self._first]
        if min(eyes) < 0.7 * max(eyes):
            return                                             # a blink just now is not your normal eye
        self.normal = np.median(self._first, axis=0)
        self._turn, self._tilt = np.median(angles, axis=0)
        self._eye = float(np.median(eyes))
        self._mouth = mouth_open_ratio(self.normal, shape)
        self._width = mouth_width(self.normal, shape)
        self._nose = pitch_ratio(self.normal, shape)
        self._shape = face_shape(self.normal, shape)
        if self._eye < MIN_EYE and "blink" in self.steps:
            self.normal, self._first = None, []
            self._hint = "Open your eyes and look straight at the camera"

    def _turned(self, want, turn, tilt, landmarks, shape):
        side = turn if want == "turn_left" else -turn
        if side < -WRONG_TURN:
            return self._fail("That was the other side - please try again")
        depth, nose = depth_seen(self.normal, landmarks, shape)
        if side > self.best["turn"]:
            self.best.update(turn=side, depth=depth, nose=nose)
        real = (side >= TURN_DEGREES and abs(tilt) < TURN_DEGREES
                and depth >= TURN_DEPTH and nose >= NOSE_DEPTH)
        self._held = self._held + 1 if real else 0
        if not real and side > STRAIGHT:
            self._hint = INSTRUCTIONS[want] + ", a bit more"
        return self._held >= HOLD_FRAMES

    def _tilted(self, want, turn, tilt, landmarks, shape):
        sign = 1 if want == "tilt_down" else -1                # tilt is + when looking down
        side = sign * tilt
        if side < -WRONG_TURN or abs(turn) > TURN_DEGREES:
            return self._fail("That was the wrong direction - please try again")
        depth, nose = depth_seen(self.normal, landmarks, shape)
        moved = sign * (pitch_ratio(landmarks, shape) - self._nose)
        if side > self.best["tilt"]:
            self.best.update(tilt=side, depth=depth, nose=nose)
        real = (side >= TILT_DEGREES and depth >= TILT_DEPTH and nose >= TILT_NOSE
                and moved >= TILT_NOSE_MOVE)
        self._held = self._held + 1 if real else 0
        if not real and side > STRAIGHT / 2:
            self._hint = INSTRUCTIONS[want] + ", a bit more"
        return self._held >= HOLD_FRAMES

    def _face_action(self, want, turn, tilt, landmarks, shape):
        if abs(turn) > WRONG_TURN:
            return self._fail("Your head turned when it should not - please try again")
        shape_change = abs(face_shape(landmarks, shape) / self._shape - 1)
        if abs(turn) > STILL or abs(tilt) > STILL or shape_change > STILL_SHAPE:
            self._held, self._closed = 0, False
            return False
        if want == "blink":
            eye = eye_aspect_ratio(landmarks, shape) / self._eye
            self.best["eye"] = min(self.best["eye"], eye)
            if eye < EYE_CLOSED:
                self._closed = True
            return self._closed and eye > EYE_OPEN
        if want == "smile":
            wider = mouth_width(landmarks, shape) / self._width
            self.best["smile"] = max(self.best["smile"], wider)
            self._held = self._held + 1 if wider >= SMILE_WIDER else 0
            return self._held >= HOLD_FRAMES
        mouth = mouth_open_ratio(landmarks, shape)
        self.best["mouth"] = max(self.best["mouth"], mouth)
        opened = mouth > MOUTH_OPEN and mouth - self._mouth > MOUTH_CHANGE
        self._held = self._held + 1 if opened else 0
        return self._held >= 2

    def numbers(self) -> str:
        """Measured values for data/liveness.log. No picture, nothing that shows a face."""
        b = self.best
        return (f"{self.challenge}  {self.status} {self.reason}  turn {b['turn']:.0f}  depth {b['depth']:.3f}  "
                f"nose {b['nose']:.3f}  eye {b['eye']:.2f}  mouth {b['mouth']:.2f}  "
                f"tilt {b['tilt']:.0f}  smile {b['smile']:.2f}")


def run_challenge(cap, challenge=None, on_frame=None):
    """Run one check on an open camera. Returns (LivenessChallenge, frames_seen)."""
    from face import detect
    from face.camera import read_frame

    warm_up(cap)
    ch = LivenessChallenge(challenge)
    frames = 0
    while ch.status == "running":
        frame = read_frame(cap)
        frames += 1
        ch.update(detect.get_landmarks(frame), frame.shape)
        if on_frame:
            on_frame(frame, ch)
    return ch, frames


if __name__ == "__main__":
    # Test on your camera: one random check, like the app does. Try it with a photo too.
    from face.camera import open_camera

    def show(frame, ch):
        view = cv2.flip(frame, 1)       # mirror, so it feels like a mirror
        cv2.putText(view, f"{ch.instruction}  ({ch.time_left():.0f}s)", (10, 30),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 200, 255), 2)
        cv2.imshow("liveness test", view)
        cv2.waitKey(1)

    cam = open_camera()
    try:
        result, _ = run_challenge(cam, on_frame=show)
        print("PASSED" if result.status == "passed" else f"FAILED: {result.reason}")
        print(result.numbers())
    finally:
        cam.release()
        cv2.destroyAllWindows()
