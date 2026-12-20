"""The real FaceBackend for app/workflow.py: webcam + liveness + embeddings + face key.

The workflow calls liveness_check() and then get_embedding(). Both use the SAME open
camera, one straight after the other, so the person who did the blink/head turn is
the person whose face is checked.

on_frame(frame, text) is called for every camera frame, so the UI can show a preview
and the instruction ("Blink your eyes", "Hold still ...").
"""
import time

import numpy as np

from app.workflow import AuthError, FaceBackend
from face import embed, face_key
from face.camera import open_camera, read_frame
from face.detect import get_face_crop
from liveness.liveness import LivenessChallenge, warm_up
from face.detect import get_landmarks


class CameraSession:
    def __init__(self, on_frame=None, frames_needed: int = 7, timeout: float = 10.0):
        self.on_frame = on_frame or (lambda frame, text: None)
        self.frames_needed = frames_needed
        self.timeout = timeout
        self.cap = None
        self.last_challenge = None

    def _camera(self):
        if self.cap is None:
            self.cap = open_camera()
        return self.cap

    def close(self):
        if self.cap is not None:
            self.cap.release()
            self.cap = None

    def liveness_check(self) -> bool:
        cap = self._camera()
        self.on_frame(None, "Getting ready ...")
        warm_up(cap)                      # load MediaPipe before the timer starts
        ch = LivenessChallenge()
        self.last_challenge = ch.challenge
        while ch.status == "running":
            frame = read_frame(cap)
            ch.update(get_landmarks(frame), frame.shape)
            self.on_frame(frame, f"{ch.instruction}  ({ch.time_left():.0f}s)")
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
        crops, start = [], time.monotonic()
        try:
            while len(crops) < self.frames_needed and time.monotonic() - start < self.timeout:
                frame = read_frame(cap)
                crop = get_face_crop(frame)
                if crop is not None:
                    crops.append(crop)
                self.on_frame(frame, f"Hold still, look at the camera ({len(crops)}/{self.frames_needed})")
        finally:
            self.close()
        if len(crops) < 3:
            raise AuthError("No clear face seen - check the light and look at the camera")
        self.on_frame(None, "Checking your face ...")
        return np.stack(embed.embed_crops(crops))


def make_backend(session: CameraSession) -> FaceBackend:
    return FaceBackend(
        get_embedding=session.get_embedding,
        liveness_check=session.liveness_check,
        enroll_key=face_key.enroll_key,
        reproduce_key=face_key.reproduce_key,
    )
