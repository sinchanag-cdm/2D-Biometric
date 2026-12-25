"""The real FaceBackend for app/workflow.py: webcam + liveness + embeddings + face key.

The workflow calls liveness_check() and then get_embedding(). Both use the SAME open
camera, one straight after the other, so the person who did the blink/head turn is
the person whose face is checked.

on_frame(frame, text) is called for every camera frame, so the UI can show a preview
and the instruction ("Blink your eyes", "Hold still ...").
"""
import threading
import time

import numpy as np

from app.workflow import AuthError, FaceBackend
from face import detect, embed, face_key, fuzzy
from face.camera import open_camera, read_frame
from face.detect import aligned_crop, analyze_frame, get_landmarks
from liveness.liveness import (
    LivenessChallenge,
    mouth_open_ratio,
    pitch_ratio,
    warm_up,
    yaw_ratio,
)

# Neutral-pose bounds before capturing the 7 verification/enrollment frames
NEUTRAL_YAW_MIN = 0.38
NEUTRAL_YAW_MAX = 0.62
NEUTRAL_PITCH_MIN = 0.28
NEUTRAL_PITCH_MAX = 0.65
NEUTRAL_MOUTH_MAX = 0.25
STEADY_SECONDS = 0.5
STEADY_MAX_MOVE = 0.03
NOSE_TIP = 1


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
    """Best-effort pre-warm of MediaPipe, galois BCH encode/decode, DeepFace/TF, and FaceNet."""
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
        embed.embed_crop(np.zeros((detect.FACE_SIZE, detect.FACE_SIZE, 3), dtype=np.uint8))
    except Exception:
        pass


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

    def _emit(self, frame, text: str, reason: str | None = None) -> None:
        if reason is not None:
            try:
                self.on_frame(frame, text, reason)
                return
            except TypeError:
                pass
        self.on_frame(frame, text)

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
        self._emit(None, "Getting ready ...")
        warm_up(cap)                      # load MediaPipe before the timer starts
        ch = LivenessChallenge()
        self.last_challenge = ch.challenge
        while ch.status == "running":
            frame = read_frame(cap)
            ch.update(get_landmarks(frame), frame.shape)
            self._emit(frame, f"{ch.instruction}  ({ch.time_left():.0f}s)")
        if ch.status != "passed":
            self.close()
        return ch.status == "passed"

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
        """Embeddings of several good frames, as a 2-D array (one row per frame)."""
        cap = self._camera()
        crops, start = [], None
        try:
            self._wait_for_neutral_steady(cap)
            start = self.clock()
            while len(crops) < self.frames_needed and self.clock() - start < self.timeout:
                frame = read_frame(cap)
                info = analyze_frame(frame)
                lm = info["landmarks"]
                if info["ok"] and lm is not None and is_neutral_pose(lm, frame.shape):
                    crops.append(aligned_crop(frame, lm))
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
        return np.stack(embed.embed_crops(crops))


def make_backend(session: CameraSession) -> FaceBackend:
    return FaceBackend(
        get_embedding=session.get_embedding,
        liveness_check=session.liveness_check,
        enroll_key=face_key.enroll_key,
        reproduce_key=face_key.reproduce_key,
    )
