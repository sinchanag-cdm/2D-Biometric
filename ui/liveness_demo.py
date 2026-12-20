"""ui/liveness_demo.py - stand-alone window with the enrol and unlock screens (Member 4).

Lets you demonstrate and test the screens before the team's main app (ui/app.py)
is ready. Run from the repo root:   python -m ui.liveness_demo
(or double-click run_screens.bat)
"""
import customtkinter as ctk

from ui.screens.enrol_screen import EnrolScreen
from ui.screens.unlock_screen import UnlockScreen


def main():
    ctk.set_appearance_mode("system")
    app = ctk.CTk()
    app.title("FaceLock - liveness screens")
    app.geometry("600x700+20+0")   # fits a 1366x768 screen
    app.minsize(560, 600)

    tabs = ctk.CTkTabview(app)
    tabs.pack(fill="both", expand=True, padx=10, pady=10)
    enrol_tab = tabs.add("Enrol")
    unlock_tab = tabs.add("Unlock")

    enrol = EnrolScreen(enrol_tab, on_finished=lambda: tabs.set("Unlock"))
    enrol.pack(fill="both", expand=True)
    unlock = UnlockScreen(unlock_tab, folder_name="Demo folder")
    unlock.pack(fill="both", expand=True)

    def on_close():
        enrol.camera.stop()
        unlock.camera.stop()
        app.destroy()

    app.protocol("WM_DELETE_WINDOW", on_close)
    app.mainloop()


if __name__ == "__main__":
    main()
