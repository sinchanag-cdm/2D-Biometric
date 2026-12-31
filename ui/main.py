"""FaceLock desktop app (CustomTkinter).

Start it:                 python -m ui.main
Open one locked file:     python ui/main.py --open "C:\\path\\file.pdf.locked"
                          (this is what Windows runs when you double-click a .locked file,
                          after turning it on in Settings or with
                          python -m app.windows_integration)

Screens
  My vault    every locked file/folder, with Open / Unlock / Backup code buttons,
              plus "Lock a file" and "Lock a folder"
  New user    register a face (shows the 8 backup codes once)
  Passwords   password generator
  Activity    the audit log
  Settings    light/dark look, and double-click-to-open on or off

Colors, fonts and the small reusable widgets live in ui/theme.py.

How "Open" works: after the face check, a PRIVATE COPY is decrypted into data/open/ and
opened in its normal program (Acrobat, Word, Explorer ...). The .locked file stays
locked. When you close it in the other program, FaceLock locks it again by itself, with
no click (see "automatic re-lock" below and app/viewer_watch.py). Any
changes are locked back into the .locked file and the private copy is deleted.

Face work runs in a background thread; it sends frames and results through a queue,
and the window reads the queue every 30 ms. Tkinter is only touched by the main thread.
"""
import gc
import os
import queue
import signal
import sys
import threading
import time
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

from app import viewer_watch, windows_integration           # noqa: E402
from app.face_backend import CameraSession, Cancelled, FaceModel, make_backend   # noqa: E402
from app.workflow import AuthError, Workflow                # noqa: E402
from crypto.folder_lock import is_locked_folder             # noqa: E402
from face import face_key                                    # noqa: E402
from otp.passwords import generate_password, password_strength  # noqa: E402
from storage.db import Database                              # noqa: E402
from storage.logs import Logger                              # noqa: E402
from ui import theme as T                                    # noqa: E402

PREVIEW_SIZE = (480, 360)
LAST_USER_FILE = Path("data") / "last_user.txt"
GREEN, RED, GREY = T.GREEN, T.RED, T.GREY
EXPECTED_ERRORS = (AuthError, ValueError, FileExistsError, OSError)


def open_in_windows(path: Path):
    """Open a file or folder in its normal program."""
    if sys.platform.startswith("win"):
        os.startfile(str(path))
    else:
        import subprocess
        subprocess.Popen(["xdg-open", str(path)])


def short_path(path, limit=48):
    text = str(path)
    return text if len(text) <= limit else "…" + text[-(limit - 1):]


class FaceCheckWindow(ctk.CTkToplevel):
    """Pop-up with the camera preview and the instruction during a face check."""

    def __init__(self, master, title, on_cancel):
        super().__init__(master, fg_color=T.BG)
        self.title(title)
        self.resizable(False, False)
        ctk.CTkLabel(self, text=title, font=T.font(13, "bold"), text_color=T.MUTED).pack(
            padx=24, pady=(18, 0))
        self.hint = ctk.CTkLabel(self, text="Starting camera ...", font=T.font(20, "bold"),
                                 text_color=T.TEXT)
        self.hint.pack(padx=24, pady=(4, 12))
        frame = T.card(self, corner_radius=18)
        frame.pack(padx=24, pady=(0, 10))
        self.preview = ctk.CTkLabel(frame, text="", width=PREVIEW_SIZE[0], height=PREVIEW_SIZE[1],
                                    fg_color=T.CARD_ALT, corner_radius=14)
        self.preview.pack(padx=8, pady=8)
        ctk.CTkLabel(self, text="Look straight at the camera. A light in front of you works best.",
                     font=T.font(12), text_color=T.MUTED).pack(padx=24, pady=(0, 8))
        T.button(self, "Cancel", kind="ghost", width=110, command=on_cancel).pack(pady=(0, 16))
        self.transient(master)
        self.after(100, self.lift)
        self.protocol("WM_DELETE_WINDOW", on_cancel)

    def show(self, frame, text):
        self.hint.configure(text=text)
        if frame is not None:
            rgb = cv2.cvtColor(cv2.flip(frame, 1), cv2.COLOR_BGR2RGB)   # mirror view
            img = ctk.CTkImage(Image.fromarray(rgb), size=PREVIEW_SIZE)
            self.preview.configure(image=img)
            self.preview.image = img


class FaceLockApp(ctk.CTk):
    def __init__(self, open_path=None):
        ctk.set_appearance_mode(T.load_appearance())
        super().__init__(fg_color=T.BG)
        self.title(f"{T.APP_NAME} - {T.TAGLINE}")
        self.geometry("1180x740")
        self.minsize(1000, 700)
        self.db = Database()                 # main-thread connection
        self.events = queue.Queue()
        self.busy = False
        self.popup = None
        self.face_model = FaceModel()
        self.latest_frame = None             # (picture, text), only the newest is shown
        self.opened = {}                     # str(locked_path) -> OpenedItem
        self.held = []                       # (item, watch state): locked again, but a program
                                             # still holds the copy
        self.watch = {}                      # str(locked_path) -> auto re-lock state
        self.countdown_labels = {}           # str(locked_path) -> label in the vault list
        self.category = "All"                # which file type the vault shows

        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self._build_sidebar()

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.grid(row=0, column=1, sticky="nsew")
        body.grid_columnconfigure(0, weight=1)
        body.grid_rowconfigure(0, weight=1)

        self.pages = {}
        for name, builder in [
            ("vault", self._page_vault),
            ("register", self._page_register),
            ("passwords", self._page_passwords),
            ("logs", self._page_logs),
            ("settings", self._page_settings),
        ]:
            frame = ctk.CTkFrame(body, fg_color=T.BG, corner_radius=0)
            frame.grid(row=0, column=0, sticky="nsew")
            builder(frame)
            self.pages[name] = frame

        self._bind_shortcuts()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.show("vault" if self.db.list_users() else "register")
        gc.disable()                                   # see _clean_memory()
        self.after(30_000, self._clean_memory)
        threading.Thread(target=self._warm_up, daemon=True).start()
        self.after(30, self._poll)
        left = Workflow.clean_leftovers()
        if left:
            self.after(600, lambda: self.toast(
                f"{len(left)} unlocked file(s) from an earlier run are still in data\\open. Save what "
                "you need from there, then delete them.", ok=False))
        self.after(500, self._auto_relock)
        if open_path:
            self.after(400, lambda: self.open_item(Path(open_path)))

    # ================================================================ sidebar
    def _build_sidebar(self):
        side = ctk.CTkFrame(self, width=236, corner_radius=0, fg_color=T.SIDEBAR)
        side.grid(row=0, column=0, sticky="ns")
        side.pack_propagate(False)

        brand = ctk.CTkFrame(side, fg_color="transparent")
        brand.pack(fill="x", padx=20, pady=(20, 14))
        ctk.CTkLabel(brand, text="🔒", width=40, height=40, corner_radius=12,
                     fg_color=T.PRIMARY[1], text_color="#FFFFFF",
                     font=T.font(19)).pack(side="left")
        names = ctk.CTkFrame(brand, fg_color="transparent")
        names.pack(side="left", padx=12)
        ctk.CTkLabel(names, text=T.APP_NAME, font=T.font(20, "bold"), text_color="#FFFFFF",
                     anchor="w").pack(anchor="w")
        ctk.CTkLabel(names, text=T.TAGLINE, font=T.font(11), text_color=T.SIDEBAR_MUTED,
                     anchor="w").pack(anchor="w")

        # the one thing people do most, always one click away
        ctk.CTkButton(side, text="＋  Quick lock a file", height=42, corner_radius=12,
                      font=T.font(14, "bold"), fg_color=T.PRIMARY[1], hover_color=T.PRIMARY[0],
                      text_color="#FFFFFF", command=lambda: self.lock_item(folder=False)
                      ).pack(fill="x", padx=16, pady=(0, 12))

        self.nav, self.nav_counts = {}, {}

        def group(title):
            ctk.CTkLabel(side, text=title, font=T.font(10, "bold"), text_color=T.SIDEBAR_MUTED,
                         anchor="w").pack(fill="x", padx=24, pady=(6, 2))

        def item(key, label, command, small=False):
            row = ctk.CTkFrame(side, fg_color="transparent", height=32 if small else 38)
            row.pack(fill="x", padx=(0, 14), pady=0 if small else 1)
            bar = ctk.CTkFrame(row, width=4, height=20, corner_radius=2, fg_color=T.SIDEBAR)
            bar.pack(side="left", padx=(0, 10 if not small else 22))
            btn = ctk.CTkButton(row, text=label, anchor="w", height=32 if small else 38,
                                corner_radius=10, font=T.font(13 if small else 14),
                                fg_color="transparent", text_color=T.SIDEBAR_TEXT,
                                hover_color=T.SIDEBAR_HOVER, command=command)
            btn.pack(side="left", fill="x", expand=True)
            if small:
                count = ctk.CTkLabel(btn, text="", font=T.font(11, "bold"), width=24, height=18,
                                     corner_radius=9, fg_color=T.SIDEBAR_ACTIVE,
                                     text_color=T.SIDEBAR_MUTED)
                count.place(relx=1.0, rely=0.5, x=-10, anchor="e")
                count.bind("<Button-1>", lambda _e: command())
                self.nav_counts[key] = count
            self.nav[key] = (btn, bar, small)

        group("VAULT")
        item("cat:All", "🗂   My vault", lambda: self.show_category("All"))
        for cat, icon, _exts in T.CATEGORIES:
            item(f"cat:{cat}", f"{icon}   {cat}", lambda c=cat: self.show_category(c), small=True)
        item("logs", "📜   Activity", lambda: self.show("logs"))
        group("MORE")
        item("passwords", "🔑   Password generator", lambda: self.show("passwords"))
        item("register", "👤   New user", lambda: self.show("register"))
        item("settings", "⚙   Settings", lambda: self.show("settings"))

        # bottom: face model status
        bottom = ctk.CTkFrame(side, fg_color=T.SIDEBAR_ACTIVE, corner_radius=12)
        bottom.pack(side="bottom", fill="x", padx=14, pady=14)
        top = ctk.CTkFrame(bottom, fg_color="transparent")
        top.pack(fill="x", padx=12, pady=(8, 0))
        self.status_dot = ctk.CTkLabel(top, text="●", text_color=T.WARNING[1], font=T.font(14))
        self.status_dot.pack(side="left")
        self.status_title = ctk.CTkLabel(top, text="Loading face model", text_color="#FFFFFF",
                                         font=T.font(12, "bold"))
        self.status_title.pack(side="left", padx=6)
        self.status = ctk.CTkLabel(bottom, text="This takes a few seconds ...", wraplength=180,
                                   justify="left", anchor="w", text_color=T.SIDEBAR_MUTED,
                                   font=T.font(11))
        self.status.pack(fill="x", padx=12, pady=(0, 8))

    def show_category(self, cat):
        self.category = cat
        self.show("vault")

    def _bind_shortcuts(self):
        self.bind("<Control-l>", lambda e: self.lock_item(folder=False))
        self.bind("<Control-L>", lambda e: self.lock_item(folder=True))     # Ctrl+Shift+L
        self.bind("<Control-o>", lambda e: (self._browse_locked(), "break")[1])
        self.bind("<Control-f>", lambda e: (self.show("vault"), self.search.focus_set()))

    def _set_status(self, text):
        ok = text.startswith("✔")
        self.status_dot.configure(text_color=T.SUCCESS[1] if ok else T.WARNING[1])
        self.status_title.configure(text="Face model ready" if ok else "Face model problem")
        short = text if len(text) <= 70 else text[:67] + "..."
        self.status.configure(text="Camera checks are ready to use." if ok else short)

    # ================================================================ helpers
    def show(self, name):
        key = f"cat:{self.category}" if name == "vault" else name
        for n, (btn, bar, small) in self.nav.items():
            active = n == key
            btn.configure(fg_color=T.SIDEBAR_ACTIVE if active else "transparent",
                          text_color="#FFFFFF" if active else T.SIDEBAR_TEXT,
                          font=T.font(13 if small else 14, "bold" if active else "normal"))
            bar.configure(fg_color=T.ACCENT if active else T.SIDEBAR)
        self.pages[name].tkraise()
        if name == "vault":
            self._refresh_users()
            self.refresh_vault()
        elif name == "logs":
            self._refresh_logs()
        elif name == "settings":
            self.refresh_pin()

    def toast(self, text, ok=True):
        self.message.configure(text=text, text_color=T.SUCCESS if ok else T.DANGER)
        self.banner.configure(fg_color=T.SUCCESS_SOFT if ok else T.DANGER_SOFT,
                              border_color=T.SUCCESS if ok else T.DANGER)
        if not self.banner.winfo_ismapped():
            self.banner.pack(fill="x", padx=28, pady=(0, 12), before=self.list_card)

    def _hide_toast(self):
        self.banner.pack_forget()

    def _warm_up(self):
        self.face_model.load()                     # all the slow parts, once
        self.events.put(("status", self.face_model.error or "✔ Ready"))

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
        self._update_avatar()

    def _update_avatar(self):
        user = self.user_menu.get().strip()
        self.avatar.configure(text=(user[:1].upper() if user and not user.startswith("(") else "?"))

    def ask_secret(self, title, text, hidden=True):
        """What the user typed, or None if they pressed Cancel."""
        dialog = ctk.CTkInputDialog(title=title, text=text)
        if hidden:                     # show dots; the field is made a moment after the window
            def dots():
                entry = getattr(dialog, "_entry", None)
                if entry is not None:
                    entry.configure(show="\u2022")
                else:
                    dialog.after(10, dots)
            dialog.after(10, dots)
        return dialog.get_input()

    def _helper_of(self, user):
        row = self.db.get_user(user)
        template = self.db.get_template(row["id"]) if row is not None else None
        return template["helper_data"] if template is not None else b""

    def face_task(self, title, frames_needed, task, on_done, user=None, again=False):
        """Run task(workflow) in a thread, with a camera pop-up. on_done(result, error).
        user: whose stored face is checked. Asks for their PIN first if they have one."""
        if self.busy:
            self.toast("Please wait - a face check is already running.", ok=False)
            return
        pin = None
        if user is not None and not again and face_key.is_old(self._helper_of(user)):
            if messagebox.askyesno("Register your face again", (
                    f"FaceLock has a stronger face check now. {user} was registered with the old "
                    "one, which could mix up brothers and sisters.\n\nRegister your face again now? "
                    "Your locked files stay as they are and will still open.")):
                self.register_again(user)
            return
        if user is not None and face_key.has_pin(self._helper_of(user)):
            pin = self.ask_secret("PIN", f"PIN of {user}")
            if not pin:
                return
        self.busy = True
        cancel = threading.Event()
        self.latest_frame = None
        self.popup = FaceCheckWindow(self, title, on_cancel=cancel.set)

        def on_frame(frame, text):
            if cancel.is_set():
                raise Cancelled("Cancelled")
            # Keep only the newest picture. They used to wait in line, and on a slower
            # laptop the preview fell further and further behind the camera.
            old = self.latest_frame
            if frame is None and old is not None:
                frame = old[0]
            self.latest_frame = (frame, text)

        def worker():
            session = CameraSession(on_frame=on_frame, frames_needed=frames_needed,
                                    model=self.face_model)
            db = Database()                       # sqlite objects stay in their own thread
            try:
                result = task(Workflow(db, make_backend(session), pin=pin))
                self.events.put(("done", on_done, result, None))
            except EXPECTED_ERRORS as exc:
                self.events.put(("done", on_done, None, str(exc)))
            except Exception as exc:
                self.events.put(("done", on_done, None, f"Unexpected error: {exc}"))
            finally:
                session.close()
                db.close()

        threading.Thread(target=worker, daemon=True).start()

    def _clean_memory(self):
        """Python may clean up old windows from any thread, but Tkinter crashes the whole
        app if that is not the main one. So the automatic cleaning is turned off and
        done here instead, in the main thread, while no face check is running."""
        if not self.busy:
            gc.collect()
        self.after(30_000, self._clean_memory)

    def _poll(self):
        try:
            while True:
                event = self.events.get_nowait()
                if event[0] == "status":
                    self._set_status(event[1])
                elif event[0] == "done":
                    _, on_done, result, error = event
                    self.busy = False
                    if self.popup is not None:
                        self.popup.destroy()
                        self.popup = None
                        gc.collect()
                    on_done(result, error)
        except queue.Empty:
            pass
        shown, self.latest_frame = self.latest_frame, None
        if shown is not None and self.popup is not None:
            self.popup.show(*shown)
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
        head = T.page_header(page, "Welcome", "What would you like to do today?")
        self.vault_title = head.title_label
        chip = T.card(head, corner_radius=22)
        chip.pack(side="right")
        self.avatar = ctk.CTkLabel(chip, text="?", width=32, height=32, corner_radius=16,
                                   fg_color=T.PRIMARY, text_color="#FFFFFF", font=T.font(14, "bold"))
        self.avatar.pack(side="left", padx=(6, 4), pady=6)
        self.user_menu = ctk.CTkOptionMenu(
            chip, values=["(no users yet)"], width=170, height=32, corner_radius=16,
            fg_color=T.CARD, button_color=T.CARD, button_hover_color=T.CARD_ALT,
            text_color=T.TEXT, font=T.font(13, "bold"), dropdown_font=T.font(13),
            command=lambda _: (self._update_avatar(), self.refresh_vault()))
        self.user_menu.pack(side="left", padx=(0, 8), pady=6)

        # the main actions, big and first
        actions = ctk.CTkFrame(page, fg_color="transparent")
        actions.pack(fill="x", padx=28, pady=(0, 6))
        for c in range(3):
            actions.grid_columnconfigure(c, weight=1, uniform="act")
        for c, (icon, title, text, cmd, color, soft, keys) in enumerate([
            ("🔒", "Lock a file", "Pick any file. Only your face opens it.",
             lambda: self.lock_item(folder=False), T.PRIMARY, T.PRIMARY_SOFT, "Ctrl+L"),
            ("📁", "Lock a folder", "Protect a whole folder in one go.",
             lambda: self.lock_item(folder=True), T.WARNING, T.WARNING_SOFT, "Ctrl+Shift+L"),
            ("📂", "Open a locked file", "Open a .locked file from anywhere on this PC.",
             self._browse_locked, T.SUCCESS, T.SUCCESS_SOFT, "Ctrl+O"),
        ]):
            T.action_card(actions, icon, title, text, cmd, color, soft, keys).grid(
                row=0, column=c, sticky="nsew", padx=(0 if c == 0 else 7, 0 if c == 2 else 7))

        opts = ctk.CTkFrame(page, fg_color="transparent")
        opts.pack(fill="x", padx=30, pady=(4, 12))
        self.keep_original = ctk.CTkCheckBox(opts, text="Keep an unlocked copy too when I lock",
                                             font=T.font(12), text_color=T.MUTED,
                                             fg_color=T.PRIMARY, hover_color=T.PRIMARY_HOVER,
                                             border_color=T.BORDER, corner_radius=6,
                                             checkbox_width=20, checkbox_height=20)
        self.keep_original.pack(side="left")
        self.summary = ctk.CTkLabel(opts, text="", font=T.font(12), text_color=T.MUTED)
        self.summary.pack(side="right")

        # message banner (hidden until there is something to say)
        self.banner = T.card(page, corner_radius=12)
        self.message = ctk.CTkLabel(self.banner, text="", wraplength=760, justify="left",
                                    anchor="w", font=T.font(13, "bold"))
        self.message.pack(side="left", fill="x", expand=True, padx=16, pady=10)
        ctk.CTkButton(self.banner, text="✕", width=28, height=28, corner_radius=14,
                      fg_color="transparent", hover_color=T.CARD_ALT, text_color=T.MUTED,
                      command=self._hide_toast).pack(side="right", padx=8)

        # the list, with search and filter
        self.list_card = T.card(page)
        self.list_card.pack(fill="both", expand=True, padx=28, pady=(0, 24))
        lhead = ctk.CTkFrame(self.list_card, fg_color="transparent")
        lhead.pack(fill="x", padx=18, pady=(14, 6))
        self.list_title = ctk.CTkLabel(lhead, text="Your locked items", font=T.font(15, "bold"),
                                       text_color=T.TEXT)
        self.list_title.pack(side="left")
        self.vault_filter = ctk.CTkSegmentedButton(
            lhead, values=["All", "Locked", "Open"], height=32, corner_radius=10,
            font=T.font(12, "bold"), fg_color=("#94A3B8", "#334155"),
            unselected_color=("#94A3B8", "#334155"), unselected_hover_color=("#64748B", "#475569"),
            text_color="#FFFFFF", selected_color=T.PRIMARY, selected_hover_color=T.PRIMARY_HOVER,
            command=lambda _: self.refresh_vault())
        self.vault_filter.set("All")
        self.vault_filter.pack(side="right")
        self.search = ctk.CTkEntry(lhead, width=240, height=32,
                                   corner_radius=10, placeholder_text="🔍  Search by name",
                                   border_color=T.BORDER, fg_color=T.CARD_ALT, text_color=T.TEXT,
                                   font=T.font(12))
        self.search.pack(side="right", padx=10)
        self.search.bind("<KeyRelease>", lambda _e: self.refresh_vault())
        ctk.CTkLabel(self.list_card, text="Open: use the file, it locks itself again afterwards.     "
                                          "Unlock: remove the lock for good.",
                     font=T.font(12), text_color=T.MUTED, anchor="w").pack(fill="x", padx=18, pady=(0, 6))
        self.vault_list = ctk.CTkScrollableFrame(self.list_card, fg_color="transparent")
        self.vault_list.pack(fill="both", expand=True, padx=8, pady=(0, 10))
        self.vault_list.grid_columnconfigure(0, weight=1)

    def refresh_vault(self):
        for w in self.vault_list.winfo_children():
            w.destroy()
        self.countdown_labels = {}
        for count in self.nav_counts.values():
            count.configure(text="", fg_color=T.SIDEBAR)
        user = self.user_menu.get()
        row = self.db.get_user(user) if user else None
        items = list(self.db.list_locked_files(row["id"])) if row else []

        name = user if row else ""
        self.vault_title.configure(text=f"{T.greeting()}, {name}" if name else "Welcome")
        open_now = sum(1 for f in items if f["locked_path"] in self.opened)
        try:
            codes = Workflow(self.db, None).codes_left(user) if row else 0
        except Exception:
            codes = "-"
        self.summary.configure(text=f"🔒 {len(items) - open_now} locked    "
                                    f"● {open_now} open now    🔑 {codes} backup codes left")

        if not items:
            empty = ctk.CTkFrame(self.vault_list, fg_color="transparent")
            empty.grid(row=0, column=0, pady=40)
            ctk.CTkLabel(empty, text="🛡", font=T.font(40), text_color=T.PRIMARY).pack()
            ctk.CTkLabel(empty, text="Your vault is empty", font=T.font(16, "bold"),
                         text_color=T.TEXT).pack(pady=(6, 2))
            ctk.CTkLabel(empty, text="Lock your first file and it will show up here.",
                         font=T.font(12), text_color=T.MUTED).pack()
            T.button(empty, "🔒  Lock my first file", width=200, height=40,
                     command=lambda: self.lock_item(folder=False)).pack(pady=14)
            return

        # open items first, then newest first; then search and filter
        items.sort(key=lambda f: (f["locked_path"] not in self.opened, -f["created_at"]))
        query = self.search.get().strip().lower()
        show = self.vault_filter.get()
        cats = {f["locked_path"]: T.category_of(f["original_name"],
                                                is_locked_folder(Path(f["locked_path"])))
                for f in items}
        for cat, _icon, _e in T.CATEGORIES:
            n = sum(1 for c in cats.values() if c == cat)
            self.nav_counts[f"cat:{cat}"].configure(
                text=str(n) if n else "", fg_color=T.SIDEBAR_ACTIVE if n else T.SIDEBAR)
        self.list_title.configure(text="Your locked items" if self.category == "All"
                                  else f"Your {self.category.lower()}")
        shown = [f for f in items
                 if (self.category == "All" or cats[f["locked_path"]] == self.category)
                 and (not query or query in f["original_name"].lower())
                 and (show == "All"
                      or (show == "Open") == (f["locked_path"] in self.opened))]
        if not shown:
            what = "Nothing matches. Try another name or filter." if query or show != "All" \
                else f"No {self.category.lower()} locked yet."
            ctk.CTkLabel(self.vault_list, text=what,
                         font=T.font(13), text_color=T.MUTED).grid(row=0, column=0, pady=40)
            return

        for i, f in enumerate(shown):
            locked = Path(f["locked_path"])
            folder = is_locked_folder(locked)
            is_open = str(locked) in self.opened
            exists = locked.exists()
            when = datetime.fromtimestamp(f["created_at"]).strftime("%d %b %Y, %I:%M %p")

            card = ctk.CTkFrame(self.vault_list, fg_color=T.SUCCESS_SOFT if is_open else T.CARD_ALT,
                                corner_radius=12, border_width=1,
                                border_color=T.SUCCESS if is_open else T.BORDER)
            card.grid(row=i, column=0, sticky="ew", padx=4, pady=4)
            card.grid_columnconfigure(0, minsize=76)
            card.grid_columnconfigure(1, weight=1)

            T.file_badge(card, f["original_name"], folder).grid(row=0, column=0, rowspan=2,
                                                                 padx=(12, 12), pady=12)
            title = ctk.CTkFrame(card, fg_color="transparent")
            title.grid(row=0, column=1, sticky="sw", pady=(12, 0))
            ctk.CTkLabel(title, text=f["original_name"], font=T.font(14, "bold"),
                         text_color=T.TEXT, anchor="w").pack(side="left")
            if is_open:
                T.pill(title, "● Open now", T.SUCCESS, T.CARD).pack(side="left", padx=8)
            elif exists:
                T.pill(title, "Locked", T.PRIMARY_SOFT_TEXT, T.PRIMARY_SOFT).pack(side="left", padx=8)
            else:
                T.pill(title, "File not found", T.WARNING, T.WARNING_SOFT).pack(side="left", padx=8)
            meta = ctk.CTkLabel(card, text=f"Locked {when}   ·   {short_path(locked.parent)}",
                                font=T.font(12), text_color=T.SUCCESS if is_open else T.MUTED,
                                anchor="w")
            meta.grid(row=1, column=1, sticky="nw", pady=(0, 12))
            if is_open:
                meta.configure(text=self.watch.get(str(locked), {}).get(
                    "text", "Locks again by itself when you close it"))
                self.countdown_labels[str(locked)] = meta

            btns = ctk.CTkFrame(card, fg_color="transparent")
            btns.grid(row=0, column=2, rowspan=2, padx=12, sticky="e")
            if is_open:
                T.button(btns, "Show", kind="ghost", width=64,
                         command=lambda p=locked: self._show_opened(p)).pack(side="left", padx=3)
            elif exists:
                T.button(btns, "Open", width=80,
                         command=lambda p=locked: self.open_item(p)).pack(side="left", padx=3)
                T.button(btns, "Unlock", kind="secondary", width=80,
                         command=lambda p=locked: self.restore_item(p)).pack(side="left", padx=3)
                T.button(btns, "Use code", kind="ghost", width=86,
                         command=lambda p=locked: self.restore_with_code(p)).pack(side="left", padx=3)
            else:
                T.button(btns, "Remove from list", kind="danger", width=140,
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

        self.face_task("Lock - face check", 5,
                       lambda wf: wf.lock(user, path, delete_original=not keep), done, user)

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
                self._update_avatar()
        return self.current_user()

    def open_item(self, locked: Path):
        self.show("vault")
        if str(locked) in self.opened:
            return self._show_opened(locked)
        if not locked.exists():
            return self.toast(f"File not found: {locked}", ok=False)
        user = self._owner_of(locked)
        if not user:
            return
        self._finish_held()                    # changes of the last time first
        if str(locked) in self.opened:
            return self._show_opened(locked)

        def done(item, err):
            if err:
                return self._face_error(err)
            self.opened[str(locked)] = item
            self._start_watch(locked)                  # before opening: see ViewerWatch
            self._show_opened(locked)
            self.toast(f"✔ {item.opened_path.name} is open. Just close it when you are done, "
                       "it locks again by itself.")
            self.refresh_vault()

        self.face_task(f"Open {locked.name} - face check", 5,
                       lambda wf: wf.open_locked(user, locked), done, user)

    def _show_opened(self, locked: Path):
        state = self.watch.get(str(locked))
        if state:
            state["viewer"].reopened()
            state["last"] = time.time()
        open_in_windows(self.opened[str(locked)].opened_path)

    def close_item(self, locked: Path, auto=False) -> bool:
        item = self.opened.get(str(locked))
        if item is None:
            return True
        try:
            Workflow(self.db, None).close_opened(item, save=True)
        except PermissionError:
            if not auto:
                self.toast(f"Close {item.opened_path.name} in the other program first, "
                           "then try again.", ok=False)
            return False
        except OSError as exc:
            if not auto:
                self.toast(f"Could not lock it again: {exc}", ok=False)
            return False
        del self.opened[str(locked)]
        self.watch.pop(str(locked), None)
        self.toast(f"🔒 {locked.name} was locked again automatically." if auto
                   else f"✔ {locked.name} is locked again.")
        self.refresh_vault()
        return True

    # ---------------------------------------------------------------- automatic re-lock
    next_held = 0
    stop_requested = False                     # Ctrl+C was pressed, see main()

    # Four times a second each opened file is checked. app/viewer_watch.py tells if you closed it
    # (its window is gone and no program uses it), and then it is locked again right away.
    # Only if that can't be seen, the time set in Settings is used: no changes for that
    # long -> locked again.
    AUTOLOCK_CHOICES = ["1 min", "3 min", "5 min", "10 min"]

    def _autolock_seconds(self):
        return int(self._autolock_choice().split()[0]) * 60

    def _autolock_choice(self):
        choice = T.load_pref("autolock", "3 min")          # older versions also had "Never"
        return choice if choice in self.AUTOLOCK_CHOICES else "3 min"

    @staticmethod
    def _files_in(path: Path):
        if path.is_dir():
            return [p for p in list(path.rglob("*"))[:300] if p.is_file()]
        return [path] if path.exists() else []

    def _last_change(self, path: Path) -> float:
        times = [p.stat().st_mtime for p in self._files_in(path)]
        return max(times) if times else 0.0

    def _names_in(self, path: Path):
        return [path.name] + ([p.name for p in self._files_in(path)] if path.is_dir() else [])

    def _start_watch(self, locked: Path):
        path = self.opened[str(locked)].opened_path
        self.watch[str(locked)] = {
            "viewer": viewer_watch.ViewerWatch(path, self._names_in(path),
                                               viewer_watch.list_windows()),
            "last": time.time(), "mtime": self._last_change(path), "retry": 0}

    def _auto_relock(self):
        if self.stop_requested:
            return self.quit()                 # main() locks what is open
        try:
            self._check_opened()
        except Exception:                      # one bad check must not stop the next ones
            traceback.print_exc()
        self.after(250, self._auto_relock)

    def _log_viewer(self, item, state, result):
        """data/auto_lock.log says why a file did or did not lock (no other window titles)."""
        line = f"{item.opened_path.suffix or 'folder'}  {result}: {state['viewer'].why}"
        if state.get("logged") != line:
            state["logged"] = line
            try:
                log = Path("data") / "auto_lock.log"
                if log.exists() and log.stat().st_size > 200_000:
                    log.unlink()
                with log.open("a", encoding="utf-8") as out:
                    out.write(f"{datetime.now():%d %b %H:%M:%S.%f}  {line}\n")
            except OSError:
                pass

    def _lock_held(self, locked: Path):
        """You closed the file, but a program without a window still holds it."""
        item = self.opened[str(locked)]
        try:
            Workflow(self.db, None).save_while_held(item)
        except (OSError, ValueError):
            return
        del self.opened[str(locked)]
        self.held.append((item, self.watch.pop(str(locked), None)))
        self.next_held = time.time() + 2
        self.toast(f"🔒 {locked.name} was locked again automatically.")
        self.refresh_vault()

    def _finish_held(self):
        windows = viewer_watch.list_windows() if self.held else []
        for entry in list(self.held):
            item, state = entry
            newer = str(item.locked_path) in self.opened      # opened again in the meantime
            if state and not newer and state["viewer"].showing(windows):
                # the program only swapped its window, so it is still open after all
                self.held.remove(entry)
                state["retry"] = 0
                self.opened[str(item.locked_path)] = item
                self.watch[str(item.locked_path)] = state
                self.refresh_vault()
                continue
            try:
                wf = Workflow(self.db, None)
                if newer:
                    item.saved = True                         # never save over the newer one
                wf.finish_held(item)
                self.held.remove(entry)
            except (OSError, ValueError):
                pass                                          # still in use, try again

    def _check_opened(self):
        if self.held and time.time() >= self.next_held:
            self.next_held = time.time() + 3
            self._finish_held()
        if not self.opened:
            return
        now, limit, windows = time.time(), self._autolock_seconds(), viewer_watch.list_windows()
        for key in list(self.opened):
            item, state = self.opened[key], self.watch.get(key)
            if state is None or now < state["retry"]:
                continue
            state["retry"] = now + 5           # used only if locking fails, see the end
            if item.saved:                     # only the leftover copy still has to go
                self.close_item(Path(key), auto=True)
                continue
            try:
                files = self._files_in(item.opened_path)
                mtime = self._last_change(item.opened_path)
            except OSError:
                state["retry"] = 0
                continue
            if mtime != state["mtime"]:
                state["mtime"], state["last"] = mtime, now
            if item.opened_path.is_dir():
                state["viewer"].set_names([item.opened_path.name] + [p.name for p in files])
            result = state["viewer"].check(
                windows, lambda: any(viewer_watch.file_is_busy(p) for p in files), now)
            self._log_viewer(item, state, result)
            if result == viewer_watch.HELD:
                self._lock_held(Path(key))
                if key not in self.opened:
                    continue
                text = "Still in use, trying to lock it again ..."
            elif result == viewer_watch.CLOSED:
                if not self.close_item(Path(key), auto=True):  # you closed it
                    self._lock_held(Path(key))
                if key not in self.opened:
                    continue
                text = "Still in use, trying to lock it again ..."
            elif result == viewer_watch.OPEN:
                state["last"] = now
                text = "Locks again by itself when you close it"
            elif now - state["last"] >= limit:
                if self.close_item(Path(key), auto=True):      # not used for a while
                    continue
                text = "Still in use, trying to lock it again ..."
            else:
                left = int(limit - (now - state["last"]))
                text = f"Locks again by itself in {left // 60}:{left % 60:02d} if not used"
            if not text.startswith("Still"):
                state["retry"] = now + 1 if item.opened_path.is_dir() else 0
            state["text"] = text
            label = self.countdown_labels.get(key)
            if label is not None and label.winfo_exists():
                label.configure(text=text)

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
        self.face_task("Unlock - face check", 5,
                       lambda wf: wf.restore(user, locked, target), done, user)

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

    # ---------------------------------------------------------------- your face and PIN
    def register_again(self, user=None):
        user = user or self.current_user()
        if not user:
            return
        code = self.ask_secret(f"Register {user} again", (
            "First show that it is really you.\nType one backup code (it is then used up).\n\n"
            "No code? Leave this empty and press Ok. Your face is then\ncompared with your old "
            "registration. Sit in good light."), hidden=False)
        if code is None:
            return
        code = code.strip() or None

        def done(_res, err):
            if err:
                return self._face_error(err)
            self.toast(f"\u2714 {user} is registered again. Your locked files still open."
                       + ("  A PIN was removed: turn it on again in Settings." if code and had_pin else ""))
            self.refresh_pin()

        had_pin = face_key.has_pin(self._helper_of(user))
        # with a code no PIN is asked: a forgotten PIN is one reason to use a code
        self.face_task("Register again - face check", 10, lambda wf: wf.replace_face(user, code), done,
                       None if code else user, again=True)

    def change_pin(self):
        user = self.current_user()
        if not user:
            return
        new = None
        if not face_key.has_pin(self._helper_of(user)):
            if face_key.is_old(self._helper_of(user)):
                return self.face_task("", 0, None, None, user)        # offers to register again
            new = self.ask_secret("New PIN", f"Choose a PIN, at least {face_key.MIN_PIN} characters.\n"
                                  "Nobody else should know it.")
            if new is None:
                return
            if len(new) < face_key.MIN_PIN:
                return self.toast(f"The PIN needs at least {face_key.MIN_PIN} characters.", ok=False)
            if self.ask_secret("New PIN", "Type the same PIN again.") != new:
                return self.toast("The two PINs were not the same. Nothing changed.", ok=False)

        def done(_res, err):
            if err:
                return self._face_error(err)
            self.toast("\u2714 FaceLock now asks for your face and your PIN." if new
                       else "\u2714 The PIN is off. Only your face is checked.")
            self.refresh_pin()

        self.face_task("PIN - face check", 10, lambda wf: wf.set_pin(user, new), done, user)

    def refresh_pin(self):
        user = self.user_menu.get().strip()
        on = face_key.has_pin(self._helper_of(user))
        self.pin_button.configure(text="Turn the PIN off" if on else "Turn on a PIN")
        self.pin_state.configure(text=f"{user}: PIN is {'on' if on else 'off'}")

    # ================================================================ New user
    def _page_register(self, page):
        T.page_header(page, "New user", "Register a face to get your own private key.")
        box = T.card(page)
        box.pack(fill="x", padx=28, pady=(0, 14))

        steps = ctk.CTkFrame(box, fg_color="transparent")
        steps.pack(fill="x", padx=20, pady=(18, 6))
        for c in range(3):
            steps.grid_columnconfigure(c, weight=1, uniform="step")
        for c, (title, text) in enumerate([
            ("Type your name", "Use the name you want to see in the vault."),
            ("Look at the camera", "Sit in good light and do what it asks."),
            ("Save your codes", "Write the backup codes on paper. Shown once."),
        ]):
            cell = ctk.CTkFrame(steps, fg_color="transparent")
            cell.grid(row=0, column=c, sticky="w")
            ctk.CTkLabel(cell, text=str(c + 1), width=30, height=30, corner_radius=15,
                         fg_color=T.PRIMARY_SOFT, text_color=T.PRIMARY_SOFT_TEXT,
                         font=T.font(13, "bold")).pack(side="left", anchor="n")
            words = ctk.CTkFrame(cell, fg_color="transparent")
            words.pack(side="left", padx=10)
            ctk.CTkLabel(words, text=title, font=T.font(13, "bold"), text_color=T.TEXT,
                         anchor="w").pack(anchor="w")
            ctk.CTkLabel(words, text=text, font=T.font(11), text_color=T.MUTED, anchor="w",
                         wraplength=200, justify="left").pack(anchor="w")

        form = ctk.CTkFrame(box, fg_color="transparent")
        form.pack(fill="x", padx=20, pady=(14, 20))
        name = ctk.CTkEntry(form, placeholder_text="Your name", width=320, height=42,
                            corner_radius=10, border_color=T.BORDER, fg_color=T.CARD_ALT,
                            text_color=T.TEXT, font=T.font(14))
        name.pack(side="left")

        out_card = T.card(page)
        out_card.pack(fill="both", expand=True, padx=28, pady=(0, 24))
        T.section_title(out_card, "Your recovery details",
                        "After registering, your 8 backup codes appear here.")
        result = ctk.CTkTextbox(out_card, height=220, corner_radius=10, fg_color=T.CARD_ALT,
                                text_color=T.TEXT, border_width=0, font=T.font(14, mono=True))
        result.pack(fill="both", expand=True, padx=20, pady=(10, 20))

        def done(res, err):
            result.delete("1.0", "end")
            if err:
                result.insert("end", f"✖ {err}")
                return
            codes, seconds = res
            LAST_USER_FILE.parent.mkdir(parents=True, exist_ok=True)
            LAST_USER_FILE.write_text(name.get().strip())
            result.insert("end", f"✔ Registered in {seconds:.0f} seconds!  Write these 8 backup codes on paper NOW -\n"
                          "they are shown only once.\n\n")
            for i in range(0, len(codes), 4):
                result.insert("end", "    " + "    ".join(codes[i:i + 4]) + "\n")
            result.insert("end", "\nWhat they are for: if the camera breaks or your face is not recognised, press\n"
                          "\"Use code\" next to a locked file and type one of them. Each code unlocks one\n"
                          "file, once. Anyone who has a code can use it, so keep the paper safe.\n")
            self._refresh_users()

        def start():
            user = name.get().strip()
            if not user:
                result.delete("1.0", "end")
                result.insert("end", "Please type your name first.")
                return

            def register(wf):
                started = time.monotonic()
                wf.register(user)
                return wf.last_backup_codes, time.monotonic() - started

            self.face_task("Register - face check", 10, register, done)

        T.button(form, "📷  Register my face", height=42, width=220, command=start).pack(
            side="left", padx=12)

    # ================================================================ Passwords
    def _page_passwords(self, page):
        T.page_header(page, "Password generator", "Make strong passwords for your accounts.")
        box = T.card(page)
        box.pack(fill="x", padx=28, pady=(0, 14))

        out = ctk.CTkEntry(box, height=56, corner_radius=12, border_width=0, fg_color=T.CARD_ALT,
                           text_color=T.TEXT, font=T.font(20, "bold", mono=True), justify="center")
        out.pack(fill="x", padx=20, pady=(22, 10))

        meter = ctk.CTkFrame(box, fg_color="transparent")
        meter.pack(fill="x", padx=20)
        bar = ctk.CTkProgressBar(meter, height=8, corner_radius=4, fg_color=T.BORDER)
        bar.pack(side="left", fill="x", expand=True, pady=6)
        strength = ctk.CTkLabel(meter, text="", width=110, font=T.font(12, "bold"), anchor="e")
        strength.pack(side="right")

        opts = ctk.CTkFrame(box, fg_color="transparent")
        opts.pack(fill="x", padx=20, pady=(16, 4))
        length = ctk.IntVar(value=16)
        length_label = ctk.CTkLabel(opts, text="Length: 16", width=90, anchor="w",
                                    font=T.font(13, "bold"), text_color=T.TEXT)
        length_label.pack(side="left")
        ctk.CTkSlider(opts, from_=8, to=40, number_of_steps=32, variable=length, width=320,
                      button_color=T.PRIMARY, button_hover_color=T.PRIMARY_HOVER,
                      progress_color=T.PRIMARY,
                      command=lambda v: (length_label.configure(text=f"Length: {int(v)}"), gen())
                      ).pack(side="left", padx=10)
        symbols = ctk.CTkSwitch(opts, text="Include symbols", font=T.font(13), text_color=T.TEXT,
                                progress_color=T.PRIMARY, command=lambda: gen())
        symbols.select()
        symbols.pack(side="left", padx=20)

        levels = {"Weak": (0.33, T.DANGER), "Medium": (0.66, T.WARNING), "Strong": (1.0, T.SUCCESS)}

        def gen():
            pw = generate_password(int(length.get()), symbols=bool(symbols.get()))
            out.delete(0, "end")
            out.insert(0, pw)
            label = password_strength(pw)
            value, color = levels.get(label, (0.5, T.PRIMARY))
            bar.set(value)
            bar.configure(progress_color=color)
            strength.configure(text=f"{label}", text_color=color)

        def copy():
            self.clipboard_clear()
            self.clipboard_append(out.get())
            copy_btn.configure(text="✔  Copied")
            self.after(1500, lambda: copy_btn.configure(text="Copy"))

        row = ctk.CTkFrame(box, fg_color="transparent")
        row.pack(fill="x", padx=20, pady=(12, 22))
        T.button(row, "↻  Generate", width=140, height=40, command=gen).pack(side="left")
        copy_btn = T.button(row, "Copy", kind="secondary", width=120, height=40, command=copy)
        copy_btn.pack(side="left", padx=10)
        gen()

        tips = T.card(page)
        tips.pack(fill="x", padx=28, pady=(0, 24))
        T.section_title(tips, "Tips")
        ctk.CTkLabel(tips, justify="left", anchor="w", font=T.font(12), text_color=T.MUTED, text=(
            "•  Use a different password for every account.\n"
            "•  16 characters or more with symbols is rated Strong.\n"
            "•  Paste it straight into the site, then clear your clipboard.")).pack(
            anchor="w", padx=20, pady=(6, 18))

    # ================================================================ Activity
    def _page_logs(self, page):
        head = T.page_header(page, "Activity", "Every lock, unlock and face check, newest first.")
        T.button(head, "↻  Refresh", kind="secondary", width=110,
                 command=self._refresh_logs).pack(side="right")
        box = T.card(page)
        box.pack(fill="both", expand=True, padx=28, pady=(0, 24))
        cols = ctk.CTkFrame(box, fg_color=T.CARD_ALT, corner_radius=10)
        cols.pack(fill="x", padx=14, pady=(14, 0))
        cols_text = f"{'TIME':<21}{'USER':<14}{'EVENT':<16}DETAILS"
        ctk.CTkLabel(cols, text=cols_text, anchor="w", font=T.font(11, "bold", mono=True),
                     text_color=T.MUTED).pack(fill="x", padx=12, pady=8)
        self.log_count = ctk.CTkLabel(box, text="", font=T.font(11), text_color=T.MUTED, anchor="e")
        self.log_count.pack(side="bottom", fill="x", padx=20, pady=(0, 10))
        self.log_box = ctk.CTkTextbox(box, fg_color="transparent", text_color=T.TEXT,
                                      border_width=0, font=T.font(12, mono=True), wrap="none")
        self.log_box.pack(fill="both", expand=True, padx=14, pady=(4, 4))

    def _refresh_logs(self):
        dark = ctk.get_appearance_mode() == "Dark"
        self.log_box.tag_config("bad", foreground=T.DANGER[1 if dark else 0])
        self.log_box.tag_config("good", foreground=T.SUCCESS[1 if dark else 0])
        self.log_box.tag_config("dim", foreground=T.MUTED[1 if dark else 0])
        names = {}
        self.log_box.configure(state="normal")
        self.log_box.delete("1.0", "end")
        entries = Logger(self.db).recent(300)
        for e in entries:
            uid = e["user_id"]
            if uid not in names:
                row = self.db.get_user_by_id(uid) if uid else None
                names[uid] = row["username"] if row else "-"
            event = str(e["event"])
            self.log_box.insert("end", f"{e['time']:<21}", "dim")
            self.log_box.insert("end", f"{names[uid]:<14}")
            self.log_box.insert("end", f"{event:<16}", "bad" if "FAIL" in event.upper() else "good")
            self.log_box.insert("end", f"{e['detail']}\n")
        if not entries:
            self.log_box.insert("end", "No activity yet.", "dim")
        self.log_box.configure(state="disabled")
        self.log_count.configure(text=f"Showing {len(entries)} most recent events")

    # ================================================================ Settings
    def _page_settings(self, page):
        T.page_header(page, "Settings", "Make FaceLock work the way you like.")

        look = T.card(page)
        look.pack(fill="x", padx=28, pady=(0, 14))
        T.section_title(look, "Appearance", "Choose a light or dark look. System follows Windows.")
        mode = ctk.CTkSegmentedButton(look, values=["Light", "Dark", "System"], height=36,
                                      width=320, corner_radius=10, font=T.font(13, "bold"),
                                      fg_color=("#94A3B8", "#334155"), unselected_color=("#94A3B8", "#334155"),
                                      unselected_hover_color=("#64748B", "#475569"),
                                      text_color="#FFFFFF",
                                      selected_color=T.PRIMARY,
                                      selected_hover_color=T.PRIMARY_HOVER,
                                      command=lambda m: (T.save_appearance(m), self._refresh_logs()))
        mode.set(T.load_appearance())
        mode.pack(anchor="w", padx=20, pady=(12, 18))

        mine = T.card(page)
        mine.pack(fill="x", padx=28, pady=(0, 14))
        T.section_title(mine, "Your face and PIN", (
            "A brother or sister can look very much like you to a camera, and an identical twin\n"
            "looks the same. With a PIN on, FaceLock needs your face and your PIN every time."))
        row = ctk.CTkFrame(mine, fg_color="transparent")
        row.pack(fill="x", padx=20, pady=(12, 18))
        self.pin_button = T.button(row, "Turn on a PIN", width=160, command=self.change_pin)
        self.pin_button.pack(side="left")
        T.button(row, "Register my face again", kind="secondary", width=200,
                 command=self.register_again).pack(side="left", padx=10)
        self.pin_state = ctk.CTkLabel(row, text="", font=T.font(12), text_color=T.MUTED)
        self.pin_state.pack(side="left", padx=4)

        box = T.card(page)
        box.pack(fill="x", padx=28, pady=(0, 14))
        T.section_title(box, "Double-click to open", (
            "When this is on, double-clicking a .locked file on your desktop or in File Explorer\n"
            "opens FaceLock, checks your face, and then opens the file."))
        row = ctk.CTkFrame(box, fg_color="transparent")
        row.pack(fill="x", padx=20, pady=(12, 18))
        switch = ctk.CTkSwitch(row, text="", progress_color=T.PRIMARY, width=50,
                               command=lambda: turn(bool(switch.get())))
        switch.pack(side="left")
        state = ctk.CTkLabel(row, text="", font=T.font(13, "bold"))
        state.pack(side="left", padx=4)

        def update():
            on = windows_integration.is_registered()
            switch.select() if on else switch.deselect()
            state.configure(text="On" if on else "Off", text_color=T.SUCCESS if on else T.MUTED)

        def turn(on):
            if not sys.platform.startswith("win"):
                update()
                return state.configure(text="Only available on Windows", text_color=T.DANGER)
            if on:
                windows_integration.register()
            else:
                windows_integration.unregister()
            update()

        update()

        auto = T.card(page)
        auto.pack(fill="x", padx=28, pady=(0, 14))
        T.section_title(auto, "Lock again automatically", (
            "Files you open are locked again by themselves as soon as you close them.\n"
            "If FaceLock can't tell that a file was closed (for example one tab of many in\n"
            "Notepad), it waits this long with no changes, and then locks it."))
        wait = ctk.CTkSegmentedButton(auto, values=self.AUTOLOCK_CHOICES, height=36, width=400,
                                      corner_radius=10, font=T.font(13, "bold"),
                                      fg_color=("#94A3B8", "#334155"),
                                      unselected_color=("#94A3B8", "#334155"),
                                      unselected_hover_color=("#64748B", "#475569"),
                                      text_color="#FFFFFF", selected_color=T.PRIMARY,
                                      selected_hover_color=T.PRIMARY_HOVER,
                                      command=lambda v: T.save_pref("autolock", v))
        wait.set(self._autolock_choice())
        wait.pack(anchor="w", padx=20, pady=(12, 18))

        about = T.card(page)
        about.pack(fill="x", padx=28, pady=(0, 24))
        T.section_title(about, f"About {T.APP_NAME}", (
            "Your face unlocks one private key that is only yours. Files are encrypted on this\n"
            "computer, and everything FaceLock keeps is stored in its data folder."), last=True)

    # ================================================================ closing
    def lock_everything(self):
        """FaceLock was stopped with Ctrl+C: lock what is open, without any window."""
        for key, item in list(self.opened.items()):
            wf = Workflow(self.db, None)
            try:
                wf.close_opened(item)
            except (OSError, ValueError):
                try:
                    wf.save_while_held(item)             # the copy goes at the next start
                except (OSError, ValueError):
                    print(f"Could not lock {item.locked_path.name} again, see {item.work_dir}")
                    continue
            del self.opened[key]
        self._finish_held()

    def _on_close(self):
        for locked in list(self.opened):
            if not self.close_item(Path(locked)):
                messagebox.showwarning(
                    "Still open", "A file you opened is still in use.\n"
                    "Close it in the other program, then close FaceLock again,\n"
                    "so it can be locked again.")
                return
        self._finish_held()                    # what can't be deleted yet goes at the next start
        self.db.close()
        self.destroy()


def main():
    open_path = None
    if "--open" in sys.argv:
        i = sys.argv.index("--open")
        open_path = sys.argv[i + 1] if i + 1 < len(sys.argv) else None
    try:
        app = FaceLockApp(open_path)
        # Ctrl+C normally breaks off whatever is running at that moment. Tkinter then goes
        # on without it, which could silently end the automatic locking. So only take note.
        signal.signal(signal.SIGINT, lambda *_: setattr(app, "stop_requested", True))
        app.mainloop()
        if app.stop_requested:
            print("Stopping FaceLock, locking the files that are open ...")
            app.lock_everything()
    except Exception:
        # with pythonw (double-click) there is no console, so keep the error in a file
        Path("data").mkdir(exist_ok=True)
        Path("data/ui_error.log").write_text(traceback.format_exc())
        raise


if __name__ == "__main__":
    main()
