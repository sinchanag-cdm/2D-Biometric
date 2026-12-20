"""ui/screens/enrol_screen.py - enrolment screen (Member 4).

Flow: the user presses Start -> random liveness challenge -> if passed, 10 face frames
are captured -> they are handed to enrol_fn (Member 3's face enrolment, saved by Member 2).

Member 2 can put this frame inside the main app:
    EnrolScreen(parent, enrol_fn=my_enrol_function).pack(fill="both", expand=True)

enrol_fn(frames) must return (ok: bool, message: str).
If no enrol_fn is given, a stub is used so the screen can be demonstrated on its own.
"""
import customtkinter as ctk

from liveness.challenges import FAIL_MESSAGES
from ui.screens.camera_view import CameraView

ENROL_FRAMES = 10


def _default_enrol(frames):
    """Use Member 3's enrol() when it exists; otherwise a demo stub."""
    try:
        from face.fuzzy import enrol  # Member 3: enrol(frames) -> (helper_data, key)
    except ImportError:
        return True, (f"Liveness passed and {len(frames)} face frames captured.\n"
                      "(Face enrolment module not connected yet - demo mode.)")
    helper_data, key = enrol(frames)
    return key is not None, "Face enrolled." if key is not None else "Enrolment failed - try again."


class EnrolScreen(ctk.CTkFrame):
    def __init__(self, master, enrol_fn=None, on_finished=None, **kwargs):
        super().__init__(master, **kwargs)
        self.enrol_fn = enrol_fn or _default_enrol
        self.on_finished = on_finished

        ctk.CTkLabel(self, text="Enrol your face", font=ctk.CTkFont(size=22, weight="bold")).pack(pady=(6, 0))
        ctk.CTkLabel(self, text="Sit in good light, look at the camera, then follow the prompts and arrows.\n"
                                "Small movements are enough.", justify="center").pack(pady=(0, 6))

        # Button and result first, so they stay visible on small screens
        self.button = ctk.CTkButton(self, text="Start enrolment", width=200, height=38, command=self.start)
        self.button.pack(pady=(2, 4))
        self.result = ctk.CTkLabel(self, text="", font=ctk.CTkFont(size=14), justify="center")
        self.result.pack(pady=(0, 2))

        self.camera = CameraView(self)
        self.camera.pack(padx=10, pady=4)

    def start(self):
        self.button.configure(state="disabled", text="Enrolling...")
        self.result.configure(text="")
        self.camera.start(self._done, self._error, capture_after=ENROL_FRAMES)

    def _done(self, result):
        if not result.passed:
            self._show(False, f"Liveness check failed: {FAIL_MESSAGES.get(result.reason, result.reason)}")
            return
        frames = result.frames[-ENROL_FRAMES:]
        ok, message = self.enrol_fn(frames)
        self._show(ok, message)
        if ok and self.on_finished:
            self.on_finished()

    def _error(self, message):
        self._show(False, "Could not use the webcam. Close other apps using it and try again.")

    def _show(self, ok, text):
        self.result.configure(text=text, text_color="#2e9e44" if ok else "#d9534f")
        self.button.configure(state="normal", text="Enrol again" if ok else "Try again")
