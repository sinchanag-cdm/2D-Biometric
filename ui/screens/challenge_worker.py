"""ui/screens/challenge_worker.py - runs the camera and liveness check in the background (Member 4).

The screens can't run a camera loop themselves, because that would freeze the window.
This worker thread reads the camera, finds the face, runs the ChallengeSession and puts
messages in a queue. The screen reads the queue about 30 times a second.

Messages put in the queue:
    ("frame", image_bgr, status_or_None)   picture to show (already mirrored, with prompt and arrow)
    ("done", ChallengeResult)              the attempt finished (passed or failed)
    ("error", message)                     something went wrong (e.g. no webcam)

No tkinter in this file, so it can be tested without a window.
"""
import threading
import time

import cv2

from liveness.challenges import ChallengeSession, _draw


class ChallengeWorker(threading.Thread):
    def __init__(self, out_queue, actions=None, capture_after=0,
                 frame_source=None, landmark_fn=None):
        """
        out_queue:     queue.Queue the screen reads
        actions:       fixed actions (for testing); None = random 2-3 actions
        capture_after: after passing, also capture this many face frames (used by enrolment)
        frame_source / landmark_fn: only for tests; normally the webcam and face.detect are used
        """
        super().__init__(daemon=True)
        self.q = out_queue
        self.session = ChallengeSession(actions)
        self.capture_after = capture_after
        self.frame_source = frame_source
        self.landmark_fn = landmark_fn
        self._stop_event = threading.Event()

    def stop(self):
        self._stop_event.set()

    def run(self):
        release = None
        try:
            from liveness.metrics import all_metrics
            if self.frame_source is None:
                from face.camera import open_camera, read_frame
                cap = open_camera()
                release = cap.release
                source = lambda: read_frame(cap)  # noqa: E731
            else:
                source = self.frame_source
            if self.landmark_fn is None:
                from face.detect import get_landmarks
                landmarks = get_landmarks
            else:
                landmarks = self.landmark_fn

            st = None
            while not self._stop_event.is_set():
                frame = source()
                lm = landmarks(frame)
                metrics = all_metrics(lm, frame.shape) if lm is not None else None
                st = self.session.update(metrics, frame=frame)
                self.q.put(("frame", _draw(frame, st), st))
                if st.done:
                    break
            if st is None or not st.done:
                self.session.cancel()
            result = self.session.result()

            if result.passed and self.capture_after:
                result.frames.extend(self._capture(source, landmarks))

            self.q.put(("done", result))
        except Exception as e:  # show the problem on screen instead of crashing silently
            self.q.put(("error", f"{type(e).__name__}: {e}"))
        finally:
            if release is not None:
                release()

    def _capture(self, source, landmarks, timeout=8.0, gap=0.15):
        """Capture extra frames with exactly one face, for enrolment."""
        frames = []
        deadline = time.monotonic() + timeout
        n = self.capture_after
        while len(frames) < n and time.monotonic() < deadline and not self._stop_event.is_set():
            frame = source()
            if landmarks(frame) is not None:
                frames.append(frame.copy())
            view = cv2.flip(frame, 1)
            cv2.putText(view, f"Hold still - capturing {len(frames)}/{n}", (10, 35),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 255, 255), 2)
            self.q.put(("frame", view, None))
            time.sleep(gap)
        return frames
