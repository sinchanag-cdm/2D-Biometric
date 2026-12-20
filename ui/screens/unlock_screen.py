"""ui/screens/unlock_screen.py - unlock screen (Member 4).

Flow: the user presses Unlock -> random liveness challenge -> the frames saved during the
actions go to unlock_fn, which checks the face and unlocks (Member 1's controller with
Member 3's face code). After MAX_ATTEMPTS failures the button is disabled for a while and
the user is offered the password option (Member 2's screen).

Member 2 can put this frame inside the main app:
    UnlockScreen(parent, folder_name="Project files", unlock_fn=..., on_use_password=...).pack(...)

unlock_fn(frames) must return (ok: bool, message: str).
Without unlock_fn a demo stub is used, so the screen works on its own.
"""
import customtkinter as ctk

from liveness.challenges import FAIL_MESSAGES
from ui.screens.camera_view import CameraView

MAX_ATTEMPTS = 3
LOCKOUT_SECONDS = 30


def _default_unlock(frames):
    return True, (f"Liveness passed ({len(frames)} frames kept for the face check).\n"
                  "(Face check and folder unlock are not connected yet - demo mode.)")


class UnlockScreen(ctk.CTkFrame):
    def __init__(self, master, folder_name="Locked folder", unlock_fn=None,
                 on_use_password=None, on_unlocked=None, **kwargs):
        super().__init__(master, **kwargs)
        self.unlock_fn = unlock_fn or _default_unlock
        self.on_use_password = on_use_password
        self.on_unlocked = on_unlocked
        self.failures = 0

        ctk.CTkLabel(self, text=f"Unlock: {folder_name}",
                     font=ctk.CTkFont(size=22, weight="bold")).pack(pady=(6, 0))
        ctk.CTkLabel(self, text="Look at the camera and follow the prompts and arrows.").pack(pady=(0, 6))

        # Buttons and result first, so they stay visible on small screens
        row = ctk.CTkFrame(self, fg_color="transparent")
        row.pack(pady=(2, 4))
        self.button = ctk.CTkButton(row, text="Unlock with face", width=180, height=38, command=self.start)
        self.button.pack(side="left", padx=6)
        self.password_button = ctk.CTkButton(row, text="Use password instead", width=180, height=38,
                                             fg_color="gray40", hover_color="gray30",
                                             command=self._use_password)
        self.password_button.pack(side="left", padx=6)

        self.result = ctk.CTkLabel(self, text="", font=ctk.CTkFont(size=14), justify="center")
        self.result.pack(pady=(0, 2))

        self.camera = CameraView(self)
        self.camera.pack(padx=10, pady=4)

    def start(self):
        self.button.configure(state="disabled", text="Checking...")
        self.result.configure(text="")
        self.camera.start(self._done, self._error)

    def _done(self, result):
        if result.passed:
            ok, message = self.unlock_fn(result.frames)
        else:
            ok, message = False, f"Liveness check failed: {FAIL_MESSAGES.get(result.reason, result.reason)}"
        if ok:
            self.failures = 0
            self.result.configure(text=message, text_color="#2e9e44")
            self.button.configure(state="normal", text="Unlock with face")
            if self.on_unlocked:
                self.on_unlocked()
            return
        self.failures += 1
        left = MAX_ATTEMPTS - self.failures
        if left > 0:
            self.result.configure(text=f"{message}\n{left} attempt(s) left.", text_color="#d9534f")
            self.button.configure(state="normal", text="Try again")
        else:
            self.result.configure(text=f"{message}\nToo many attempts - wait {LOCKOUT_SECONDS} s "
                                       "or use your password.", text_color="#d9534f")
            self._countdown(LOCKOUT_SECONDS)

    def _countdown(self, seconds):
        if seconds <= 0:
            self.failures = 0
            self.button.configure(state="normal", text="Unlock with face")
            return
        self.button.configure(state="disabled", text=f"Locked ({seconds} s)")
        self.after(1000, self._countdown, seconds - 1)

    def _error(self, message):
        self.result.configure(text="Could not use the webcam. Close other apps using it and try again.",
                              text_color="#d9534f")
        self.button.configure(state="normal", text="Try again")

    def _use_password(self):
        if self.on_use_password:
            self.on_use_password()
        else:
            self.result.configure(text="The password screen is part of Member 2's app.",
                                  text_color=("gray20", "gray80"))
