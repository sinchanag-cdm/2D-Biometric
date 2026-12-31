"""The real FaceBackend for app/workflow.py: webcam + liveness + embeddings + face key.

The workflow calls liveness_check() and then get_embedding(). Both use the SAME open
camera, one straight after the other, so the person who did the blink/head turn is
the person whose face is checked.

on_frame(frame, text) is called for every camera frame, so the UI can show a preview
and the instruction ("Blink your eyes", "Hold still ...").
"""
import threading
import time
from collections import Counter

import numpy as np

from app.workflow import AuthError, FaceBackend
from face import embed, face_key, match_model
from face.camera import open_camera, read_frame
from face.detect import aligned_crop, analyze_frame, get_landmarks
from liveness.liveness import LivenessChallenge, warm_up


class Cancelled(AuthError):
    """The user pressed Cancel. Not counted as a failed try."""


class FaceModel:
    """Loads everything slow ONCE, in the background, while the app starts.

    Before, part of this happened inside the first registration, after the camera had
    closed, so the window stood still on "Checking your face ..." and looked frozen.
    """

    def __init__(self):
        self.ready = threading.Event()
        self.error = None

    def load(self):
        try:
            from face import detect, fuzzy
            detect._get_landmarker()                    # MediaPipe
            match_model.warm_up()                       # the face model
            if face_key.FACE_MODE != "template":
                fuzzy.warm_up()                         # only needed for the fuzzy key
        except Exception as exc:                        # shown to the user, not hidden
            self.error = str(exc)
        self.ready.set()


# The pictures of one check are spread out. They used to be taken within 0.2 seconds, so one
# blink or one glance away spoiled all of them together.
PICTURE_GAP = 0.25


class CameraSession:
    def __init__(self, on_frame=None, frames_needed: int = 5, timeout: float = 15.0,
                 model: FaceModel | None = None):
        self.on_frame = on_frame or (lambda frame, text: None)
        self.frames_needed = frames_needed
        self.timeout = timeout
        self.model = model
        self.cap = None
        self.last_challenge = None
        self.pictures = []                # what each used picture looked like (no image)
        self.old_crops = []               # the same pictures, cut for the old model
        self.timings = {}                 # step -> seconds, to see where time goes

    def _camera(self):
        if self.cap is None:
            start = time.monotonic()
            self.cap = open_camera()
            self.timings["open camera"] = time.monotonic() - start
        return self.cap

    def close(self):
        if self.cap is not None:
            self.cap.release()
            self.cap = None

    def _wait_for_model(self, cap):
        """Only matters just after starting the app. Keeps the picture moving meanwhile."""
        if self.model is None:
            return
        start = time.monotonic()
        while not self.model.ready.is_set():
            waited = time.monotonic() - start
            self.on_frame(read_frame(cap), f"Loading the face model, first time only ({waited:.0f}s)")
        if self.model.error:
            raise AuthError(f"The face model could not be loaded: {self.model.error}")
        self.timings["wait for face model"] = time.monotonic() - start

    def liveness_check(self) -> bool:
        self.on_frame(None, "Starting camera ...")
        cap = self._camera()
        self._wait_for_model(cap)
        start = time.monotonic()
        warm_up(cap)                      # load MediaPipe before the timer starts
        ch = LivenessChallenge()
        self.last_challenge = ch.challenge
        while ch.status == "running":
            frame = read_frame(cap)
            ch.update(get_landmarks(frame), frame.shape)
            self.on_frame(frame, f"{ch.instruction}  ({ch.time_left():.0f}s)")
        self.timings["challenge"] = time.monotonic() - start
        if ch.status != "passed":
            self.close()
        return ch.status == "passed"

    def get_embedding(self):
        """Embeddings of several good frames, as a 2-D array (one row per frame)."""
        cap = self._camera()
        # after a smile / open mouth / head turn, give 1.5 s to look straight again
        settle = time.monotonic() + 1.5
        while time.monotonic() < settle:
            self.on_frame(read_frame(cap), "Now look straight at the camera")
        crops, problems, start, last = [], Counter(), time.monotonic(), 0.0
        self.pictures, self.old_crops = [], []
        try:
            while len(crops) < self.frames_needed and time.monotonic() - start < self.timeout:
                frame = read_frame(cap)
                info = analyze_frame(frame)
                if info["ok"]:
                    if time.monotonic() - last >= PICTURE_GAP:
                        last = time.monotonic()
                        crops.append(match_model.align(frame, info["landmarks"]))
                        self.old_crops.append(aligned_crop(frame, info["landmarks"]))
                        self.pictures.append({k: info[k] for k in
                                              ("turn", "tilt", "brightness", "sharpness")})
                    text = f"Hold still, look at the camera ({len(crops)}/{self.frames_needed})"
                else:                     # say what is wrong instead of standing still
                    problems[info["message"]] += 1
                    text = info["message"]
                self.on_frame(frame, text)
        finally:
            self.close()
        self.timings["take pictures"] = time.monotonic() - start
        if len(crops) < 3:
            why = problems.most_common(1)[0][0] if problems else "No face found"
            raise AuthError(f"No clear picture of your face. {why}")
        self.on_frame(None, "Checking your face ...")
        start = time.monotonic()
        result = match_model.embed_faces(crops)
        self.timings["compare face"] = time.monotonic() - start
        return result

    def old_embedding(self):
        """The pictures just taken, as the OLD model sees them (only to register again)."""
        self.on_frame(None, "Comparing with your old registration, up to a minute ...")
        return embed.embed_for_match(self.old_crops)


def make_backend(session: CameraSession) -> FaceBackend:
    return FaceBackend(
        get_embedding=session.get_embedding,
        liveness_check=session.liveness_check,
        enroll_key=face_key.enroll_key,
        reproduce_key=face_key.reproduce_key,
        old_embedding=session.old_embedding,
        is_old=face_key.is_old,
        prove_old=face_key.prove_old,
        store_face=face_key.store_face,
    )
