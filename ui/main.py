"""FaceLock desktop app (CustomTkinter).

Start it:                 python -m ui.main
Open one locked file:     python ui/main.py --open "C:\\path\\file.pdf.locked"
                          (this is what Windows runs when you double-click a .locked file,
                          after turning it on in Settings or with
                          python -m app.windows_integration)

Screens
  My vault    every locked file/folder, with Open / Unlock / Backup code buttons,
              plus "Lock a file" and "Lock a folder"
  New user    register a face (shows the one-time-password secret and backup codes once)
  Passwords   password generator
  Activity    the audit log
  Settings    turn double-click-to-open on or off

How "Open" works: after the face check, a PRIVATE COPY is decrypted into data/open/ and
opened in its normal program (Acrobat, Word, Explorer ...). The .locked file stays
locked. When you press "Done - lock it again" (or close FaceLock), any changes are
locked back into the .locked file and the private copy is deleted.

Face work runs in a background thread; it sends frames and results through a queue,
and the window reads the queue every 30 ms. Tkinter is only touched by the main thread.
"""
import os
import queue
import sys
import threading
import traceback
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))      # so "python ui/main.py" works too (double-click)
os.chdir(ROOT)                     # data/ and models/ are relative to the project folder

import customtkinter as ctk        # noqa: E402
import cv2                         # noqa: E402
from PIL import Image              # noqa: E402

from app import windows_integration                         # noqa: E402
from app.face_backend import CameraSession, make_backend   # noqa: E402
from app.workflow import AuthError, Workflow                # noqa: E402
from crypto.folder_lock import is_locked_folder             # noqa: E402
from face import face_key                                    # noqa: E402
from otp.passwords import generate_password, password_strength  # noqa: E402
from storage.db import Database                              # noqa: E402
from storage.logs import Logger                              # noqa: E402

PREVIEW_SIZE = (480, 360)
LAST_USER_FILE = Path("data") / "last_user.txt"
GREEN, RED, GREY = ("green4", "#4cd964"), ("red3", "#ff6b6b"), ("gray40", "gray60")
EXPECTED_ERRORS = (AuthError, ValueError, FileExistsError, OSError)


def open_in_windows(path: Path):
    """Open a file or folder in its normal program."""
    if sys.platform.startswith("win"):
        os.startfile(str(path))
    else:
        import subprocess
        subprocess.Popen(["xdg-open", str(path)])


class FaceCheckWindow(ctk.CTkToplevel):
    """Small pop-up with the camera preview and the instruction during a face check."""

    def __init__(self, master, title):
        super().__init__(master)
        self.title(title)
        self.resizable(False, False)
        self.hint = ctk.CTkLabel(self, text="Starting camera ...",
                                 font=ctk.CTkFont(size=18, weight="bold"))
        self.hint.pack(padx=20, pady=(16, 8))
        self.preview = ctk.CTkLabel(self, text="", width=PREVIEW_SIZE[0], height=PREVIEW_SIZE[1],
                                    fg_color=("gray85", "gray20"))
        self.preview.pack(padx=20, pady=(0, 20))
        self.transient(master)
        self.after(100, self.lift)
        self.protocol("WM_DELETE_WINDOW", lambda: None)   # closes by itself when done

    def show(self, frame, text):
        self.hint.configure(text=text)
        if frame is not None:
            rgb = cv2.cvtColor(cv2.flip(frame, 1), cv2.COLOR_BGR2RGB)   # mirror view
            img = ctk.CTkImage(Image.fromarray(rgb), size=PREVIEW_SIZE)
            self.preview.configure(image=img)
            self.preview.image = img


class FaceLockApp(ctk.CTk):
    def __init__(self, open_path=None):
        super().__init__()
        self.title("FaceLock")
        self.geometry("1040x680")
        self.minsize(900, 600)
        ctk.set_appearance_mode("system")
        self.db = Database()                 # main-thread connection
        self.events = queue.Queue()
        self.busy = False
        self.popup = None
        self.opened = {}                     # str(locked_path) -> OpenedItem

        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        side = ctk.CTkFrame(self, width=190, corner_radius=0)
        side.grid(row=0, column=0, sticky="ns")
        ctk.CTkLabel(side, text="🔒 FaceLock", font=ctk.CTkFont(size=24, weight="bold")).pack(
            pady=(24, 20), padx=16)

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.grid(row=0, column=1, sticky="nsew", padx=18, pady=18)
        body.grid_columnconfigure(0, weight=1)
        body.grid_rowconfigure(0, weight=1)

        self.pages, self.nav = {}, {}
        for name, label, builder in [
            ("vault", "🗂  My vault", self._page_vault),
            ("register", "👤  New user", self._page_register),
            ("passwords", "🔑  Passwords", self._page_passwords),
            ("logs", "📜  Activity", self._page_logs),
            ("settings", "⚙  Settings", self._page_settings),
        ]:
            frame = ctk.CTkFrame(body)
            frame.grid(row=0, column=0, sticky="nsew")
            builder(frame)
            self.pages[name] = frame
            btn = ctk.CTkButton(side, text=label, anchor="w", height=38,
                                fg_color="transparent", text_color=("gray10", "gray90"),
                                hover_color=("gray75", "gray25"),
                                command=lambda n=name: self.show(n))
            btn.pack(fill="x", padx=10, pady=3)
            self.nav[name] = btn

        self.status = ctk.CTkLabel(side, text="Loading face model ...", wraplength=170,
                                   text_color=GREY)
        self.status.pack(side="bottom", pady=14, padx=10)

        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.show("vault" if self.db.list_users() else "register")
        threading.Thread(target=self._warm_up, daemon=True).start()
        self.after(30, self._poll)
        if open_path:
            self.after(400, lambda: self.open_item(Path(open_path)))

    # ================================================================ helpers
    def show(self, name):
        for n, b in self.nav.items():
            b.configure(fg_color=("gray75", "gray25") if n == name else "transparent")
        self.pages[name].tkraise()
        if name == "vault":
            self._refresh_users()
            self.refresh_vault()
        elif name == "logs":
            self._refresh_logs()

    def toast(self, text, ok=True):
        self.message.configure(text=text, text_color=GREEN if ok else RED)

    def _warm_up(self):
        try:
            import numpy as np
            from face import detect, embed
            detect._get_landmarker()               # load MediaPipe now, not at first unlock
            embed.embed_crop(np.full((160, 160, 3), 128, dtype=np.uint8))
            self.events.put(("status", "✔ Ready"))
        except Exception as exc:                   # shown, not hidden
            self.events.put(("status", f"Face model problem: {exc}"))

    def current_user(self):
        user = self.user_menu.get().strip()
        if not user or user.startswith("("):
            self.toast("Register your face first (New user).", ok=False)
            return None
        LAST_USER_FILE.parent.mkdir(parents=True, exist_ok=True)
        LAST_USER_FILE.write_text(user)
        return user

    def _refresh_users(self):
        users = self.db.list_users()
        self.user_menu.configure(values=users or ["(no users yet)"])
        last = LAST_USER_FILE.read_text().strip() if LAST_USER_FILE.exists() else ""
        self.user_menu.set(last if last in users else (users[0] if users else "(no users yet)"))

    def face_task(self, title, frames_needed, task, on_done):
        """Run task(workflow) in a thread, with a camera pop-up. on_done(result, error)."""
        if self.busy:
            self.toast("Please wait - a face check is already running.", ok=False)
            return
        self.busy = True
        self.popup = FaceCheckWindow(self, title)

        def worker():
            session = CameraSession(on_frame=lambda f, t: self.events.put(("frame", f, t)),
                                    frames_needed=frames_needed)
            db = Database()                       # sqlite objects stay in their own thread
            try:
                result = task(Workflow(db, make_backend(session)))
                self.events.put(("done", on_done, result, None))
            except EXPECTED_ERRORS as exc:
                self.events.put(("done", on_done, None, str(exc)))
            except Exception as exc:
                self.events.put(("done", on_done, None, f"Unexpected error: {exc}"))
            finally:
                session.close()
                db.close()

        threading.Thread(target=worker, daemon=True).start()

    def _poll(self):
        try:
            while True:
                event = self.events.get_nowait()
                if event[0] == "status":
                    self.status.configure(text=event[1])
                elif event[0] == "frame" and self.popup is not None:
                    self.popup.show(event[1], event[2])
                elif event[0] == "done":
                    _, on_done, result, error = event
                    self.busy = False
                    if self.popup is not None:
                        self.popup.destroy()
                        self.popup = None
                    on_done(result, error)
        except queue.Empty:
            pass
        self.after(30, self._poll)

    def _face_error(self, err):
        score = face_key.last_result.get("score")
        lower = err.lower()
        extra = ""
        if score is not None and ("recogn" in lower or "mismatch" in lower):
            extra = f"  (similarity {score})"
        self.toast(f"✖ {err}{extra}", ok=False)

    # ================================================================ My vault
    def _page_vault(self, page):
        top = ctk.CTkFrame(page, fg_color="transparent")
        top.pack(fill="x", padx=16, pady=(16, 6))
        ctk.CTkLabel(top, text="My vault", font=ctk.CTkFont(size=24, weight="bold")).pack(side="left")
        self.user_menu = ctk.CTkOptionMenu(top, values=["(no users yet)"], width=170,
                                           command=lambda _: self.refresh_vault())
        self.user_menu.pack(side="right")
        ctk.CTkLabel(top, text="User:").pack(side="right", padx=6)

        actions = ctk.CTkFrame(page, fg_color="transparent")
        actions.pack(fill="x", padx=16, pady=6)
        ctk.CTkButton(actions, text="🔒  Lock a file", height=44, width=170,
                      font=ctk.CTkFont(size=15, weight="bold"),
                      command=lambda: self.lock_item(folder=False)).pack(side="left", padx=(0, 8))
        ctk.CTkButton(actions, text="📁  Lock a folder", height=44, width=170,
                      font=ctk.CTkFont(size=15, weight="bold"),
                      command=lambda: self.lock_item(folder=True)).pack(side="left", padx=8)
        ctk.CTkButton(actions, text="📂  Open a .locked file ...", height=44, width=200,
                      fg_color=("gray55", "gray30"),
                      command=self._browse_locked).pack(side="left", padx=8)
        self.keep_original = ctk.CTkCheckBox(actions, text="Keep an unlocked copy too")
        self.keep_original.pack(side="left", padx=12)

        self.message = ctk.CTkLabel(page, text="", wraplength=760, justify="left",
                                    font=ctk.CTkFont(size=14))
        self.message.pack(fill="x", padx=18, pady=(4, 4))

        self.vault_list = ctk.CTkScrollableFrame(page, label_text="Locked files and folders")
        self.vault_list.pack(fill="both", expand=True, padx=16, pady=(4, 16))
        self.vault_list.grid_columnconfigure(1, weight=1)

    def refresh_vault(self):
        for w in self.vault_list.winfo_children():
            w.destroy()
        user = self.user_menu.get()
        row = self.db.get_user(user) if user else None
        items = self.db.list_locked_files(row["id"]) if row else []
        if not items:
            ctk.CTkLabel(self.vault_list, text="Nothing locked yet. Use  🔒 Lock a file  or  "
                         "📁 Lock a folder  above.", text_color=GREY).grid(row=0, column=0, pady=30)
            return
        for i, f in enumerate(items):
            locked = Path(f["locked_path"])
            folder = is_locked_folder(locked)
            is_open = str(locked) in self.opened
            exists = locked.exists()
            when = datetime.fromtimestamp(f["created_at"]).strftime("%d %b %Y, %I:%M %p")
            state = "🟢 Open now" if is_open else ("🔒 Locked" if exists else "⚠ File not found")

            ctk.CTkLabel(self.vault_list, text="📁" if folder else "📄",
                         font=ctk.CTkFont(size=26)).grid(row=i, column=0, padx=(8, 4), pady=6)
            info = ctk.CTkFrame(self.vault_list, fg_color="transparent")
            info.grid(row=i, column=1, sticky="w")
            ctk.CTkLabel(info, text=f["original_name"], font=ctk.CTkFont(size=15, weight="bold"),
                         anchor="w").pack(anchor="w")
            ctk.CTkLabel(info, text=f"{state}  ·  locked {when}  ·  {locked.parent}",
                         text_color=GREY, anchor="w").pack(anchor="w")

            btns = ctk.CTkFrame(self.vault_list, fg_color="transparent")
            btns.grid(row=i, column=2, padx=8, sticky="e")
            if is_open:
                ctk.CTkButton(btns, text="✔ Done - lock it again", width=170,
                              fg_color=("green4", "green4"),
                              command=lambda p=locked: self.close_item(p)).pack(side="left", padx=3)
                ctk.CTkButton(btns, text="Show", width=60, fg_color=("gray55", "gray30"),
                              command=lambda p=locked: open_in_windows(self.opened[str(p)].opened_path)
                              ).pack(side="left", padx=3)
            elif exists:
                ctk.CTkButton(btns, text="👁 Open", width=90,
                              command=lambda p=locked: self.open_item(p)).pack(side="left", padx=3)
                ctk.CTkButton(btns, text="🔓 Unlock", width=90, fg_color=("gray55", "gray30"),
                              command=lambda p=locked: self.restore_item(p)).pack(side="left", padx=3)
                ctk.CTkButton(btns, text="🔑 Code", width=70, fg_color=("gray55", "gray30"),
                              command=lambda p=locked: self.restore_with_code(p)).pack(side="left", padx=3)
            else:
                ctk.CTkButton(btns, text="Remove from list", width=130, fg_color=("gray55", "gray30"),
                              command=lambda p=locked: self._forget(p)).pack(side="left", padx=3)

    def _forget(self, locked):
        self.db.remove_locked_file(str(locked))
        self.refresh_vault()

    # ---------------------------------------------------------------- lock
    def lock_item(self, folder: bool):
        user = self.current_user()
        if not user:
            return
        path = filedialog.askdirectory(title="Choose a folder to lock") if folder else \
            filedialog.askopenfilename(title="Choose a file to lock")
        if not path:
            return
        if path.endswith(".locked"):
            return self.toast("That file is already locked.", ok=False)
        keep = bool(self.keep_original.get())

        def done(locked, err):
            if err:
                return self._face_error(err)
            self.toast(f"✔ Locked {Path(path).name}. Double-click it or press Open to use it.")
            self.refresh_vault()

        self.face_task("Lock - face check", 7,
                       lambda wf: wf.lock(user, path, delete_original=not keep), done)

    # ---------------------------------------------------------------- open / close
    def _browse_locked(self):
        path = filedialog.askopenfilename(title="Choose a locked file",
                                          filetypes=[("FaceLock files", "*.locked")])
        if path:
            self.open_item(Path(path))

    def _owner_of(self, locked: Path):
        row = self.db.find_locked_file(str(locked))
        if row is not None:
            owner = self.db.get_user_by_id(row["user_id"])
            if owner is not None:
                self.user_menu.set(owner["username"])
        return self.current_user()

    def open_item(self, locked: Path):
        self.show("vault")
        if str(locked) in self.opened:
            return open_in_windows(self.opened[str(locked)].opened_path)
        if not locked.exists():
            return self.toast(f"File not found: {locked}", ok=False)
        user = self._owner_of(locked)
        if not user:
            return

        def done(item, err):
            if err:
                return self._face_error(err)
            self.opened[str(locked)] = item
            open_in_windows(item.opened_path)
            self.toast(f"✔ {item.opened_path.name} is open. When you finish, press "
                       "\"Done - lock it again\" (changes are saved).")
            self.refresh_vault()

        self.face_task(f"Open {locked.name} - face check", 7,
                       lambda wf: wf.open_locked(user, locked), done)

    def close_item(self, locked: Path) -> bool:
        item = self.opened.get(str(locked))
        if item is None:
            return True
        try:
            Workflow(self.db, None).close_opened(item, save=True)
        except PermissionError:
            self.toast(f"Close {item.opened_path.name} in the other program first, then try again.",
                       ok=False)
            return False
        except OSError as exc:
            self.toast(f"Could not lock it again: {exc}", ok=False)
            return False
        del self.opened[str(locked)]
        self.toast(f"✔ {locked.name} is locked again.")
        self.refresh_vault()
        return True

    # ---------------------------------------------------------------- unlock for good
    def _restore_target(self, locked: Path) -> Path:
        if is_locked_folder(locked):
            return locked.parent
        out = locked.with_name(locked.name[: -len(".locked")])
        return out.with_name("unlocked_" + out.name) if out.exists() else out

    def restore_item(self, locked: Path):
        user = self.current_user()
        if not user or not messagebox.askyesno(
                "Unlock for good?", f"This removes the lock from\n{locked.name}\n\n"
                "Use Open instead if you only want to look at it."):
            return

        def done(out, err):
            if err:
                return self._face_error(err)
            self.toast(f"✔ Unlocked for good: {out}")
            self.refresh_vault()

        target = self._restore_target(locked)
        self.face_task("Unlock - face check", 7, lambda wf: wf.restore(user, locked, target), done)

    def restore_with_code(self, locked: Path):
        user = self.current_user()
        if not user:
            return
        code = ctk.CTkInputDialog(title="Backup code",
                                  text="Face not working? Type one backup code.\n"
                                       "It unlocks this file for good and is then used up.").get_input()
        if not code:
            return
        try:
            wf = Workflow(self.db, None)
            out = wf.restore_with_code(user, code, locked, self._restore_target(locked))
            self.toast(f"✔ Unlocked with a backup code: {out}  ({wf.codes_left(user)} codes left)")
        except EXPECTED_ERRORS as exc:
            self.toast(f"✖ {exc}", ok=False)
        self.refresh_vault()

    # ================================================================ New user
    def _page_register(self, page):
        ctk.CTkLabel(page, text="New user", font=ctk.CTkFont(size=24, weight="bold")).pack(pady=(20, 6))
        ctk.CTkLabel(page, text="Sit in good light, look straight at the camera, and do what it asks.",
                     text_color=GREY).pack()
        name = ctk.CTkEntry(page, placeholder_text="Your name", width=280, height=38)
        name.pack(pady=14)
        result = ctk.CTkTextbox(page, width=640, height=250, font=ctk.CTkFont(family="Consolas", size=14))

        def done(res, err):
            result.delete("1.0", "end")
            if err:
                result.insert("end", f"✖ {err}")
                return
            (uid, secret), codes = res
            LAST_USER_FILE.parent.mkdir(parents=True, exist_ok=True)
            LAST_USER_FILE.write_text(name.get().strip())
            result.insert("end", "✔ Registered!  Write these down on paper NOW - they are shown only once.\n\n"
                          "Backup codes (each one unlocks a file once if your face stops working):\n")
            for i in range(0, len(codes), 4):
                result.insert("end", "    " + "    ".join(codes[i:i + 4]) + "\n")
            result.insert("end", f"\nOne-time-password secret:\n    {secret}\n")
            self._refresh_users()

        def start():
            user = name.get().strip()
            if not user:
                result.delete("1.0", "end")
                result.insert("end", "Please type your name first.")
                return
            self.face_task("Register - face check", 15,
                           lambda wf: (wf.register(user), wf.last_backup_codes), done)

        ctk.CTkButton(page, text="📷  Register my face", height=44, width=240,
                      font=ctk.CTkFont(size=15, weight="bold"), command=start).pack(pady=6)
        result.pack(pady=14)

    # ================================================================ Passwords
    def _page_passwords(self, page):
        ctk.CTkLabel(page, text="Password generator", font=ctk.CTkFont(size=24, weight="bold")).pack(pady=(20, 10))
        length = ctk.IntVar(value=16)
        length_label = ctk.CTkLabel(page, text="Length: 16")
        length_label.pack()
        ctk.CTkSlider(page, from_=8, to=40, number_of_steps=32, variable=length, width=320,
                      command=lambda v: length_label.configure(text=f"Length: {int(v)}")).pack(pady=4)
        symbols = ctk.CTkCheckBox(page, text="Include symbols")
        symbols.select()
        symbols.pack(pady=4)
        out = ctk.CTkEntry(page, width=440, height=40, font=ctk.CTkFont(family="Consolas", size=17))
        out.pack(pady=10)
        strength = ctk.CTkLabel(page, text="")
        strength.pack()

        def gen():
            pw = generate_password(int(length.get()), symbols=bool(symbols.get()))
            out.delete(0, "end")
            out.insert(0, pw)
            strength.configure(text=f"Strength: {password_strength(pw)}")

        def copy():
            self.clipboard_clear()
            self.clipboard_append(out.get())
            strength.configure(text="Copied to clipboard")

        row = ctk.CTkFrame(page, fg_color="transparent")
        row.pack(pady=6)
        ctk.CTkButton(row, text="Generate", command=gen).pack(side="left", padx=4)
        ctk.CTkButton(row, text="Copy", command=copy).pack(side="left", padx=4)
        gen()

    # ================================================================ Activity
    def _page_logs(self, page):
        ctk.CTkLabel(page, text="Activity", font=ctk.CTkFont(size=24, weight="bold")).pack(pady=(20, 6))
        ctk.CTkButton(page, text="Refresh", command=self._refresh_logs).pack(pady=4)
        self.log_box = ctk.CTkTextbox(page, font=ctk.CTkFont(family="Consolas", size=13))
        self.log_box.pack(pady=8, padx=16, fill="both", expand=True)

    def _refresh_logs(self):
        names = {}
        self.log_box.delete("1.0", "end")
        for e in Logger(self.db).recent(300):
            uid = e["user_id"]
            if uid not in names:
                row = self.db.get_user_by_id(uid) if uid else None
                names[uid] = row["username"] if row else "-"
            self.log_box.insert("end", f"{e['time']}   {names[uid]:<12} {e['event']:<14} {e['detail']}\n")

    # ================================================================ Settings
    def _page_settings(self, page):
        ctk.CTkLabel(page, text="Settings", font=ctk.CTkFont(size=24, weight="bold")).pack(pady=(20, 10))
        box = ctk.CTkFrame(page)
        box.pack(padx=20, pady=10, fill="x")
        ctk.CTkLabel(box, text="Double-click to open", font=ctk.CTkFont(size=16, weight="bold")).pack(
            anchor="w", padx=16, pady=(12, 2))
        ctk.CTkLabel(box, justify="left", text_color=GREY, text=(
            "When this is on, double-clicking a .locked file on your desktop or in File Explorer\n"
            "opens FaceLock, checks your face, and then opens the file.")).pack(anchor="w", padx=16)
        state = ctk.CTkLabel(box, text="")
        state.pack(anchor="w", padx=16, pady=6)

        def update():
            on = windows_integration.is_registered()
            state.configure(text="Currently: ON ✔" if on else "Currently: OFF",
                            text_color=GREEN if on else GREY)

        def turn(on):
            if not sys.platform.startswith("win"):
                return state.configure(text="Only available on Windows", text_color=RED)
            if on:
                windows_integration.register()
            else:
                windows_integration.unregister()
            update()

        row = ctk.CTkFrame(box, fg_color="transparent")
        row.pack(anchor="w", padx=16, pady=(0, 14))
        ctk.CTkButton(row, text="Turn on", command=lambda: turn(True)).pack(side="left", padx=(0, 6))
        ctk.CTkButton(row, text="Turn off", fg_color=("gray55", "gray30"),
                      command=lambda: turn(False)).pack(side="left")
        update()

    # ================================================================ closing
    def _on_close(self):
        for locked in list(self.opened):
            if not self.close_item(Path(locked)):
                messagebox.showwarning(
                    "Still open", "A file you opened is still in use.\n"
                    "Close it in the other program, then close FaceLock again,\n"
                    "so it can be locked again.")
                return
        self.db.close()
        self.destroy()


def main():
    open_path = None
    if "--open" in sys.argv:
        i = sys.argv.index("--open")
        open_path = sys.argv[i + 1] if i + 1 < len(sys.argv) else None
    try:
        FaceLockApp(open_path).mainloop()
    except Exception:
        # with pythonw (double-click) there is no console, so keep the error in a file
        Path("data").mkdir(exist_ok=True)
        Path("data/ui_error.log").write_text(traceback.format_exc())
        raise


if __name__ == "__main__":
    main()
