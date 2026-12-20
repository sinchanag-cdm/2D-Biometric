"""ui/screens/camera_view.py - live camera panel that runs one liveness attempt (Member 4).

Used by enrol_screen.py and unlock_screen.py. Shows the mirrored camera picture with
the prompt and arrow drawn on it, a big prompt label, a step progress bar and the
seconds left. The camera work happens in ChallengeWorker so the window never freezes.
"""
import queue

import cv2
import customtkinter as ctk
from PIL import Image

from ui.screens.challenge_worker import ChallengeWorker

VIDEO_SIZE = (440, 330)  # fits on a 1366x768 laptop screen
POLL_MS = 30


class CameraView(ctk.CTkFrame):
    def __init__(self, master, **kwargs):
        super().__init__(master, **kwargs)
        self._worker = None
        self._queue = queue.Queue()
        self._on_done = None
        self._on_error = None
        self._polling = False

        self.video = ctk.CTkLabel(self, text="Camera is off", width=VIDEO_SIZE[0],
                                  height=VIDEO_SIZE[1], fg_color=("gray85", "gray20"), corner_radius=8)
        self.video.pack(padx=10, pady=(10, 6))

        self.prompt = ctk.CTkLabel(self, text="", font=ctk.CTkFont(size=22, weight="bold"))
        self.prompt.pack(pady=(4, 2))

        row = ctk.CTkFrame(self, fg_color="transparent")
        row.pack(fill="x", padx=10, pady=(2, 10))
        self.progress = ctk.CTkProgressBar(row)
        self.progress.set(0)
        self.progress.pack(side="left", fill="x", expand=True, padx=(0, 10))
        self.timer = ctk.CTkLabel(row, text="", width=70)
        self.timer.pack(side="right")

    # ----- public ----------------------------------------------------------------

    def start(self, on_done, on_error=None, capture_after=0, actions=None):
        """Start one liveness attempt. on_done(result) is called when it finishes."""
        self.stop()
        self._queue = queue.Queue()
        self._on_done, self._on_error = on_done, on_error
        self.progress.set(0)
        self.prompt.configure(text="Look straight at the camera", text_color=("gray10", "gray95"))
        self._worker = ChallengeWorker(self._queue, actions=actions, capture_after=capture_after)
        self._worker.start()
        if not self._polling:
            self._polling = True
            self.after(POLL_MS, self._poll)

    def stop(self):
        if self._worker is not None:
            self._worker.stop()
            self._worker = None

    def destroy(self):
        self.stop()
        super().destroy()

    # ----- internal --------------------------------------------------------------

    def _poll(self):
        latest = None
        finished = None
        try:
            while True:
                msg = self._queue.get_nowait()
                if msg[0] == "frame":
                    latest = msg
                else:
                    finished = msg
        except queue.Empty:
            pass

        if latest is not None:
            self._show(latest[1], latest[2])

        if finished is not None:
            self._polling = False
            self._worker = None
            if finished[0] == "done":
                if self._on_done:
                    self._on_done(finished[1])
            else:
                self.prompt.configure(text="Camera problem", text_color="#d9534f")
                self.video.configure(image=None, text=finished[1])
                if self._on_error:
                    self._on_error(finished[1])
            return
        self.after(POLL_MS, self._poll)

    def _show(self, bgr, st):
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        img = ctk.CTkImage(light_image=Image.fromarray(rgb), size=VIDEO_SIZE)
        self.video.configure(image=img, text="")
        self.video._img_ref = img  # keep a reference so the picture isn't garbage-collected
        if st is None:
            self.prompt.configure(text="Hold still...")
            return
        colour = {"passed": "#2e9e44", "failed": "#d9534f"}.get(st.state, ("gray10", "gray95"))
        self.prompt.configure(text=st.prompt, text_color=colour)
        done_steps = st.step if st.state != "passed" else st.total
        self.progress.set(done_steps / max(1, st.total))
        self.timer.configure(text=f"{st.seconds_left:.1f} s" if st.seconds_left is not None else "")
