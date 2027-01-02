"""The real FaceBackend for app/workflow.py: webcam + liveness + embeddings + face key.

The workflow calls liveness_check() and then get_embedding(). Both use the SAME open
camera, one straight after the other. The pictures used to recognise the person are taken
during the movements, in the moments they look straight, so nobody has to sit still
afterwards. Pictures are also kept from the moments the person
turned their head and blinked. If those show somebody else than the pictures used for the
match, a person did the movements and then held up a photo: the check fails.

on_frame(frame, text) is called for every camera frame, so the UI can show a preview
and the instruction ("Blink your eyes", "Hold still ...").
"""
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import numpy as np

from app.workflow import AuthError, FaceBackend, LivenessError
from face import detect, embed, face_key, fuzzy, looks, match_model
from face.camera import open_camera, read_frame
from face.detect import aligned_crop, analyze_frame, get_landmarks
from liveness.liveness import (
    FACE_ACTIONS,
    LivenessChallenge,
    mouth_open_ratio,
    pitch_ratio,
    warm_up,
    yaw_ratio,
    pick_challenge,
)

# Neutral-pose bounds before capturing the 7 verification/enrollment frames
NEUTRAL_YAW_MIN = 0.38
NEUTRAL_YAW_MAX = 0.62
NEUTRAL_PITCH_MIN = 0.28
NEUTRAL_PITCH_MAX = 0.65
NEUTRAL_MOUTH_MAX = 0.25
STEADY_SECONDS = 0.5
STEADY_MAX_MOVE = 0.03
ENOUGH = 5                 # pictures taken during the movements: with this many no more are needed
PICTURE_EVERY = 0.15       # seconds between two of them, so that they are not all the same
PICTURE_MAX_MOVE = 0.012   # the nose may move only this much since the frame before (no blur)
DRAW_ON = 3                # pictures on which glasses and other hair are drawn, see face/looks.py
SHOW_WRONG = 1.6           # seconds to read why a movement didn't count
NOSE_TIP = 1

# Is it the same person all the time? Similarity between two single pictures of ONE face check.
SAME_PERSON = 0.40
LIVENESS_LOG = Path("data") / "liveness.log"


def write_log(line):
    """data/liveness.log: why a check passed or failed. Numbers only, never a picture."""
    try:
        LIVENESS_LOG.parent.mkdir(parents=True, exist_ok=True)
        if LIVENESS_LOG.exists() and LIVENESS_LOG.stat().st_size > 200_000:
            LIVENESS_LOG.unlink()
        with LIVENESS_LOG.open("a", encoding="utf-8") as out:
            out.write(f"{datetime.now():%d %b %H:%M:%S}  {line}\n")
    except OSError:
        pass


def is_neutral_pose(landmarks, frame_shape) -> bool:
    """Return True when the face is facing forward with the mouth closed."""
    if landmarks is None:
        return False
    yaw = yaw_ratio(landmarks, frame_shape)
    pitch = pitch_ratio(landmarks, frame_shape)
    mouth = mouth_open_ratio(landmarks, frame_shape)
    return (
        NEUTRAL_YAW_MIN <= yaw <= NEUTRAL_YAW_MAX
        and NEUTRAL_PITCH_MIN <= pitch <= NEUTRAL_PITCH_MAX
        and mouth < NEUTRAL_MOUTH_MAX
    )

_warmup_lock = threading.Lock()
_warmup_thread = None


def warmup_real_backend() -> None:
    """Best-effort pre-warm of MediaPipe, the code table and the face model.

    FaceNet is not loaded here: only accounts of earlier versions need it, until their new scan."""
    start = time.perf_counter()
    try:
        with detect._lock:
            detect._get_landmarker()
    except Exception:
        pass
    try:
        fuzzy.warmup()
    except Exception:
        pass
    try:
        match_model.warm_up()
    except Exception:
        pass
    write_log(f"face models ready after {time.perf_counter() - start:.1f}s")


def start_warmup_async() -> threading.Thread:
    """Start warmup_real_backend() once in a daemon thread; never blocks the UI."""
    global _warmup_thread
    with _warmup_lock:
        if _warmup_thread is None or not _warmup_thread.is_alive():
            _warmup_thread = threading.Thread(
                target=warmup_real_backend,
                name="facevault-warmup",
                daemon=True,
            )
            _warmup_thread.start()
        return _warmup_thread


class CameraSession:
    def __init__(
        self,
        on_frame=None,
        frames_needed: int = 7,
        timeout: float = 10.0,
        settle_timeout: float = 10.0,
        steady_seconds: float = STEADY_SECONDS,
        clock=time.monotonic,
    ):
        self.on_frame = on_frame or (lambda frame, text: None)
        self.frames_needed = frames_needed
        self.timeout = timeout
        self.settle_timeout = settle_timeout
        self.steady_seconds = steady_seconds
        self.clock = clock
        self.cap = None
        self.last_challenge = None
        self.one_movement = False
        self.registering = False
        self.unseen = set()       # face actions that were not seen in this check
        self._forget()
        self._worker = ThreadPoolExecutor(1, thread_name_prefix="same-person")
        self.timing = {}

    def _emit(self, frame, text: str, reason: str | None = None) -> None:
        if reason is not None:
            try:
                self.on_frame(frame, text, reason)
                return
            except TypeError:
                pass
        self.on_frame(frame, text)

    def prepare(self, purpose: str) -> None:
        """What the next check is for, see FaceBackend. More pictures are kept when registering."""
        self.one_movement = purpose == "open"
        self.unseen = set()
        self.registering = purpose == "register"
        self.frames_needed = 7 if purpose == "register" else ENOUGH

    def _forget(self):
        self.proofs = []          # (movement, numbers of the face that did it), see _check_same_person
        self.crops = []           # pictures to recognise the person ...
        self.faces = []           # ... and the numbers of the same faces, for _check_same_person
        self.aligned = []         # ... and the same faces for face/looks.py, in memory only
        self.drawn = []           # {style: numbers} of the first DRAW_ON of them, when registering

    def _numbers(self, frame, landmarks):
        """Calculate who is in this picture, on the side, while the camera goes on."""
        face = match_model.align(frame, landmarks)

        def _work():
            start = time.perf_counter()
            row = match_model.embed_faces([face])[0]
            self.timing["one face"] = time.perf_counter() - start
            return row
        return self._worker.submit(_work)

    def _keep(self, frame, landmarks, crops, faces) -> None:
        """One more picture to recognise the person."""
        crops.append(aligned_crop(frame, landmarks))
        faces.append(self._numbers(frame, landmarks))
        face = match_model.align(frame, landmarks)
        self.aligned.append(face)
        if self.registering and len(self.drawn) < DRAW_ON:       # calculated while the camera goes on
            self.drawn.append({style: self._worker.submit(lambda s=style: match_model.embed_faces([looks.draw(face, s)])[0])
                               for style in looks.STYLES})

    def _camera(self):
        if self.cap is None:
            start = time.perf_counter()
            self.cap = open_camera()
            self.timing["camera"] = time.perf_counter() - start
        return self.cap

    def close(self):
        if self.cap is not None:
            self.cap.release()
            self.cap = None

    def liveness_check(self) -> bool:
        self.timing = {}
        if self.cap is None:
            self._emit(None, "Getting ready ...")
        cap = self._camera()
        warm_up(cap)                      # load MediaPipe before the timer starts
        start, frames, nose, taken, looking = time.perf_counter(), 0, None, 0.0, 0.0
        steps = (pick_challenge(head_only=True) if self.one_movement
                 else pick_challenge(without=self.unseen) if self.unseen else None)
        ch = LivenessChallenge(steps) if steps else LivenessChallenge()
        self.last_challenge = ch.challenge
        self._forget()
        while ch.status == "running":
            frame = read_frame(cap)
            seen = time.perf_counter()
            landmarks = get_landmarks(frame)
            looking += time.perf_counter() - seen
            ch.update(landmarks, frame.shape)
            if ch.proof:
                self.proofs.append((ch.proof, self._numbers(frame, landmarks)))
            frames += 1
            last, nose = nose, None if landmarks is None else landmarks[NOSE_TIP, :2]
            if (last is not None and nose is not None and len(self.crops) < self.frames_needed
                    and self.clock() - taken >= PICTURE_EVERY
                    and np.linalg.norm(nose - last) <= PICTURE_MAX_MOVE
                    and ch.relaxed(landmarks, frame.shape) and is_neutral_pose(landmarks, frame.shape)
                    and analyze_frame(frame, landmarks)["ok"]):
                taken = self.clock()
                self._keep(frame, landmarks, self.crops, self.faces)
            self._emit(frame, f"{ch.instruction}  ({ch.time_left():.0f}s)")
        seconds = time.perf_counter() - start
        write_log(f"{ch.numbers()}  time: camera {self.timing.get('camera', 0):.1f}s  movements {seconds:.1f}s  "
                  f"{frames / max(seconds, 0.01):.0f} pictures a second, {1000 * looking / max(frames, 1):.0f} ms each  {len(self.crops)} kept")
        if ch.status == "failed" and ch.reason.startswith("Time is up"):
            self.unseen |= {ch.steps[ch.step]} & set(FACE_ACTIONS)
        if ch.status != "passed":         # the camera stays on: try_again() or close() comes next
            if ch.normal is None:         # nobody sat there, so it is not a failed try
                raise AuthError(ch.reason)
            raise LivenessError(f"Liveness check: {ch.reason}")
        return True

    def try_again(self, reason: str, left: int) -> None:
        """Say why the movement didn't count. The next liveness_check() asks for other ones."""
        cap, end = self._camera(), self.clock() + SHOW_WRONG
        reason = reason.removeprefix("Liveness check: ").replace(" - please try again", "")
        while self.clock() < end:
            self._emit(read_frame(cap), f"Not quite|{reason}|{left}")

    def _check_same_person(self, faces) -> list:
        """Which pictures show the person who did the movements (True/False per picture).

        Each picture is compared with the picture of EVERY movement, so there is no moment
        to swap in a photo."""
        who = np.stack([numbers.result() for _name, numbers in self.proofs])
        scores = np.stack([numbers.result() for numbers in faces]) @ who.T       # one row per picture
        keep = scores.min(axis=1) >= SAME_PERSON              # one bad picture may be left out
        write_log(f"same person: {keep.sum()} of {len(faces)} pictures  " + "  ".join(
            f"{name} {low:.2f} to {high:.2f}" for (name, _), low, high
            in zip(self.proofs, scores.min(axis=0), scores.max(axis=0))))
        if keep.sum() < max(3, 0.6 * len(faces)):
            raise LivenessError("Liveness check: the face changed - the same person must do all of it")
        return keep.tolist()

    def _wait_for_neutral_steady(self, cap) -> None:
        """Wait until the user faces forward with mouth closed and holds steady."""
        wait_start = self.clock()
        steady_since = None
        prev_nose = None

        while self.clock() - wait_start < self.settle_timeout:
            frame = read_frame(cap)
            info = analyze_frame(frame)
            lm = info.get("landmarks")
            ready = bool(info["ok"] and is_neutral_pose(lm, frame.shape))

            if ready:
                nose = lm[NOSE_TIP, :2]
                moved = float(np.linalg.norm(nose - prev_nose)) if prev_nose is not None else 0.0
                if prev_nose is None or moved <= STEADY_MAX_MOVE:
                    if steady_since is None:
                        steady_since = self.clock()
                else:
                    steady_since = self.clock()
                prev_nose = nose
                if self.clock() - steady_since >= self.steady_seconds:
                    self._emit(frame, "Look straight at the camera", reason="ok")
                    return
            else:
                steady_since = None
                prev_nose = None

            self._emit(frame, "Look straight at the camera", reason=info.get("reason"))

        raise AuthError(
            "Timed out waiting to face forward with mouth closed. "
            "Look straight at the camera and hold steady, then try again."
        )

    def get_embedding(self):
        """The numbers of several good frames, as face_key.Faces (one row per frame)."""
        cap = self._camera()
        crops, faces, begin = list(self.crops), list(self.faces), time.perf_counter()
        try:
            if len(crops) < ENOUGH:
                self._wait_for_neutral_steady(cap)
            start = self.clock()
            goal = self.frames_needed if len(crops) < ENOUGH else len(crops)
            while len(crops) < goal and self.clock() - start < self.timeout:
                frame = read_frame(cap)
                info = analyze_frame(frame)
                lm = info["landmarks"]
                if info["ok"] and lm is not None and is_neutral_pose(lm, frame.shape):
                    self._keep(frame, lm, crops, faces)
                self._emit(
                    frame,
                    f"Hold still, look at the camera ({len(crops)}/{self.frames_needed})",
                    reason=info.get("reason"),
                )
        finally:
            self.close()
        if len(crops) < 3:
            raise AuthError("No clear face seen - check the light and look at the camera")
        self._emit(None, "Checking your face ...")
        aligned, drawn = list(self.aligned), list(self.drawn) + [None] * (len(faces) - len(self.drawn))
        if self.proofs:
            keep = self._check_same_person(faces)
            crops = [c for c, same in zip(crops, keep) if same]
            faces = [f for f, same in zip(faces, keep) if same]
            aligned = [a for a, same in zip(aligned, keep) if same]
            drawn = [d for d, same in zip(drawn, keep) if same]

        def _drawn(style):
            ready = [d[style].result() for d in drawn if d]
            return np.stack(ready) if ready else match_model.embed_faces([looks.draw(a, style) for a in aligned[:DRAW_ON]])
        rows = face_key.Faces(np.stack([f.result() for f in faces]), lambda: embed.embed_crops(crops), _drawn)
        write_log(f"recognising took {time.perf_counter() - begin:.1f}s  ({max(0, len(faces) - len(self.faces))} more pictures, "
                  f"{1000 * self.timing.get('one face', 0):.0f} ms per face)")
        return rows


def make_backend(session: CameraSession) -> FaceBackend:
    return FaceBackend(
        get_embedding=session.get_embedding,
        liveness_check=session.liveness_check,
        enroll_key=face_key.enroll_key,
        reproduce_key=face_key.reproduce_key,
        store_face=face_key.store_face,
        add_look=face_key.add_look,
        needs_new_scan=face_key.needs_new_scan,
        has_drawn_looks=face_key.has_drawn_looks,
        draw_looks=face_key.draw_looks,
        try_again=session.try_again,
        prepare=session.prepare,
    )
