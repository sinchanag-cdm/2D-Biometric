"""Shared UI state, user memory, file registry, and Windows file picker helpers."""
import json
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

import streamlit as st

_PICKER_SCRIPT = (
    "import tkinter as tk\n"
    "from tkinter import filedialog\n"
    "root = tk.Tk()\n"
    "root.withdraw()\n"
    "root.attributes('-topmost', True)\n"
    "print(filedialog.askopenfilename(title={title!r}, filetypes={types!r}))\n"
)

_FOLDER_PICKER_SCRIPT = (
    "import tkinter as tk\n"
    "from tkinter import filedialog\n"
    "root = tk.Tk()\n"
    "root.withdraw()\n"
    "root.attributes('-topmost', True)\n"
    "print(filedialog.askdirectory(title={title!r}, mustexist=True))\n"
)


def mode() -> str:
    """Stub and real-face modes keep separate databases and file lists."""
    return "face" if st.session_state.get("use_real") else "stub"


def is_real_mode() -> bool:
    return bool(st.session_state.get("use_real", False))


def _user_path() -> Path:
    return Path(f"data/last_user_{mode()}.txt")


# The lists below are also changed by app/auto_lock.py, from a thread that has no Streamlit
# session. That is why they take the mode `m`, and why every change holds this lock.
_lists = threading.RLock()


def _registry_path(m: str | None = None) -> Path:
    return Path(f"data/locked_files_{m or mode()}.json")


def get_active_user() -> str:
    if st.session_state.get("_user_mode") != mode():
        try:
            name = _user_path().read_text(encoding="utf-8").strip()
        except OSError:
            name = ""
        st.session_state["user"] = name
        st.session_state["_user_mode"] = mode()
    return st.session_state.get("user", "")


def set_active_user(name: str) -> None:
    clean = (name or "").strip()
    st.session_state["user"] = clean
    st.session_state["_user_mode"] = mode()
    _user_path().parent.mkdir(parents=True, exist_ok=True)
    _user_path().write_text(clean, encoding="utf-8")


def list_registered_users(wf) -> List[str]:
    """Read registered usernames from SQLite safely (read-only)."""
    conn = getattr(wf.db, "_conn", None)
    if conn is None:
        return []
    lock = getattr(wf.db, "_lock", None)
    try:
        if lock is not None:
            with lock:
                rows = conn.execute(
                    "SELECT username FROM users ORDER BY created_at DESC, id DESC"
                ).fetchall()
        else:
            rows = conn.execute(
                "SELECT username FROM users ORDER BY created_at DESC, id DESC"
            ).fetchall()
        return [r["username"] if hasattr(r, "keys") else r[0] for r in rows]
    except Exception:
        return []


def ensure_valid_active_user(wf) -> str:
    """The person who is logged in, or "" when nobody is.

    Logging in needs a face check, so picking a name is never enough to see somebody's files."""
    if st.session_state.get("_fv_signed_in_mode") != mode():
        return ""
    name = st.session_state.get("_fv_signed_in", "")
    if not name:
        return ""
    user = wf.db.get_user(name)
    ticket = wf.sessions.login(st.session_state.get("_fv_ticket"), name)
    if user is None or ticket is None or ticket[0] != user["id"]:     # deleted, or quiet for too long
        sign_out(wf)
        if user is not None:
            st.session_state["_fv_logged_out"] = True
        return ""
    return name


def login(wf):
    """(user_id, key) of the person who is logged in, or None. See app/sessions.py."""
    return wf.sessions.login(st.session_state.get("_fv_ticket"), st.session_state.get("_fv_signed_in", ""))


def sign_in(wf, name: str, login, by_password: bool = False) -> None:
    """Call this only after a face check, or the password, was right for `name`.

    login: (user_id, key). It stays in memory until logout, so that locking needs no new check.
    by_password: the camera didn't recognise them, so ask for the password first from now on."""
    sign_out(wf)                                   # one tab is one person
    st.session_state["_fv_use_password"] = by_password
    st.session_state["_fv_signed_in"] = name
    st.session_state["_fv_ticket"] = wf.sessions.start(name, login)
    st.session_state["_fv_signed_in_mode"] = mode()
    set_active_user(name)                          # offered first at the next login


_SESSION_KEYS = (
    "_fv_signed_in", "_fv_signed_in_mode", "_fv_ticket", "_fv_scan", "_fv_scan_later", "_fv_just_typed_password", "_fv_nav", "_fv_modal", "_fv_modal_run", "_fv_modal_err",
    "_fv_flash", "_reg_result", "_fv_suggested", "new_password_1", "new_password_2", "_fv_use_password", "_fv_view", "_keygen_demo", "space", "file_search",
)


def sign_out(wf) -> None:
    """End the login here and in the backend. An open file stays watched and locks when it is closed."""
    name, known = st.session_state.get("_fv_signed_in"), wf.sessions.login(
        st.session_state.get("_fv_ticket"), st.session_state.get("_fv_signed_in", ""))
    if wf.sessions.end(st.session_state.get("_fv_ticket")) and known:
        wf.db.log_event("LOGOUT", known[0] if wf.db.get_user(name) else None, "logged out", username=name)
    for key in _SESSION_KEYS:
        st.session_state.pop(key, None)


def load_locked_registry(m: str | None = None) -> List[Dict]:
    try:
        data = json.loads(_registry_path(m).read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def save_locked_registry(items: List[Dict], m: str | None = None) -> None:
    _save_json(_registry_path(m), items)


SPACES = ("Personal", "Work")


def entry_space(entry: Dict) -> str:
    """Files locked before there were two spaces have no label: they are Personal."""
    return entry.get("space") if entry.get("space") in SPACES else SPACES[0]


def move_entry(entry: Dict, space: str) -> None:
    """Show a locked file under Personal or Work. The file itself does not change."""
    with _lists:
        items = [e for e in load_locked_registry() if e.get("locked") != entry["locked"]]
        save_locked_registry(items + [{**entry, "space": space}])


def _open_path(m: str | None = None) -> Path:
    return Path(f"data/open_files_{m or mode()}.json")


def _load_json(path: Path, kind):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, kind) else kind()
    except (OSError, ValueError):
        return kind()


def _save_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")        # never leave a half-written list behind
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    tmp.replace(path)


def user_open_entries(user: str) -> List[Dict]:
    """Files this person unlocked and has not locked again. Newest first."""
    items = _load_json(_open_path(), list)
    return [e for e in reversed(items) if e.get("user") == user and Path(e["path"]).exists()]


def add_open_entry(user: str, path: str | Path, space: str) -> None:
    with _lists:
        items = [e for e in _load_json(_open_path(), list) if e.get("path") != str(path)]
        _save_json(_open_path(), items + [{"user": user, "path": str(path), "space": space}])


def remove_open_entry(path: str | Path, m: str | None = None) -> None:
    with _lists:
        items = _load_json(_open_path(m), list)
        _save_json(_open_path(m), [e for e in items if e.get("path") != str(path)])


_PREFS_PATH = Path("data/ui_prefs.json")
_DEFAULT_PREFS = {"delete_original": True, "auto_lock": True, "in_page": True, "one_movement": False}


def prefs(user: str) -> Dict:
    return {**_DEFAULT_PREFS, **_load_json(_PREFS_PATH, dict).get(user, {})}


def set_pref(user: str, name: str, value: bool) -> None:
    everyone = _load_json(_PREFS_PATH, dict)
    everyone[user] = {**everyone.get(user, {}), name: value}
    _save_json(_PREFS_PATH, everyone)


def add_locked_entry(user: str, original: str | Path, locked: str | Path, space: str = SPACES[0],
                     m: str | None = None) -> None:
    with _lists:
        items = [e for e in load_locked_registry(m) if e.get("locked") != str(locked)]
        save_locked_registry(items + [{
            "user": user,
            "original": str(original),
            "locked": str(locked),
            "when": datetime.now().strftime("%d %b %Y, %H:%M"),
            "space": space,
        }], m)


def remove_locked_entry(locked: str | Path) -> None:
    with _lists:
        save_locked_registry([e for e in load_locked_registry() if e.get("locked") != str(locked)])


def user_locked_entries(wf, username: str) -> List[Dict]:
    """Combine the UI registry with any DB-tracked locked files still on disk."""
    items = [e for e in load_locked_registry() if e.get("user") == username]
    known = {e.get("locked") for e in items}
    try:
        u = wf.db.get_user(username)
        if u is not None:
            for row in wf.db.list_locked_files(u["id"]):
                lp = row["locked_path"]
                if lp not in known and Path(lp).is_file():
                    ts = datetime.fromtimestamp(row["created_at"]).strftime("%d %b %Y, %H:%M")
                    orig = str(Path(lp).parent / row["original_name"])
                    items.append(
                        {
                            "user": username,
                            "original": orig,
                            "locked": lp,
                            "when": ts,
                        }
                    )
                    known.add(lp)
    except Exception:
        pass
    return list(reversed(items))


def free_output_path(path: Path) -> Path:
    """Never overwrite an existing file; append (unlocked) if needed."""
    if not path.exists():
        return path
    n = 1
    while True:
        tag = "(unlocked)" if n == 1 else f"(unlocked {n})"
        candidate = path.with_name(f"{path.stem} {tag}{path.suffix}")
        if not candidate.exists():
            return candidate
        n += 1


def browse_file(title: str, locked_only: bool = False) -> str:
    """Open the native Windows file picker in an isolated subprocess."""
    types = (
        [("Locked files", "*.locked"), ("All files", "*.*")]
        if locked_only
        else [("All files", "*.*")]
    )
    run = subprocess.run(
        [sys.executable, "-c", _PICKER_SCRIPT.format(title=title, types=types)],
        capture_output=True,
        text=True,
    )
    if run.returncode != 0:
        lines = run.stderr.strip().splitlines()
        raise RuntimeError(lines[-1] if lines else "Could not open file dialog")
    return run.stdout.strip()


def browse_folder(title: str = "Choose a folder to lock") -> str:
    """Open the native Windows folder picker in an isolated subprocess."""
    run = subprocess.run(
        [sys.executable, "-c", _FOLDER_PICKER_SCRIPT.format(title=title)],
        capture_output=True,
        text=True,
    )
    if run.returncode != 0:
        lines = run.stderr.strip().splitlines()
        raise RuntimeError(lines[-1] if lines else "Could not open folder dialog")
    return run.stdout.strip()


_ERRORS = (
    # (any of these words in the error, what to say, what to do about it)
    (("too many wrong passwords",),
     "Too many wrong passwords",
     "Wait 5 minutes, then try again. Your face still works."),
    (("wrong password",),
     "That password isn't right",
     "Capital and small letters matter. Check each of the 6 characters."),
    (("no password yet",),
     "This account has no password yet",
     "Log in once with your face. Then you can choose one."),
    (("already a locked file called",),
     "A locked file with the same name is already there",
     "Unlock that one first, or move it to another folder. Nothing was replaced."),
    (("with an earlier scan",),
     "This face is already registered with another account.",
     "If you are somebody else: the other people on this laptop still have a scan of the earlier face check, which "
     "mixes up similar faces. Ask them to log in once and do their new scan. Then try again."),
    (("already registered",),
     "This face is already registered with another account.",
     "Close this and log in with that account. Each person can have only one."),
    (("already taken",),
     "This username is already taken. Please choose another username.",
     "Capital and small letters count as the same. Nothing was saved."),
    (("doesn't look like the person",),
     "This doesn't look like the same person",
     "Scan once more in good light."),
    (("locked out", "too many failed"),
     "Too many tries",
     "After 5 wrong tries there is a 90 second break. You can use your password now, if you have one."),
    (("face changed",),
     "The face changed during the check",
     "The same person has to stay in front of the camera from start to finish."),
    (("liveness",),
     "The movements weren't clear enough",
     "Do each movement slowly and fully, then look straight at the camera again."),
    (("face mismatch", "not recognised"),
     "This face doesn't match the account",
     "Face a light, look straight at the camera and take off anything covering your face."),
    (("mouth closed", "face forward", "timed out"),
     "The camera couldn't get a steady picture",
     "After the movements, look straight ahead with your mouth closed and hold still."),
    (("no clear face", "no face"),
     "The camera couldn't see your face clearly",
     "Sit facing a light and keep your face inside the oval."),
    (("webcam", "camera"),
     "The camera isn't available",
     "Close other apps that use it, such as Zoom or Teams, and try again."),
    (("unknown user",),
     "There is no account with that name",
     "Create an account first."),
    (("wrong key",),
     "Your face doesn't open this file",
     "It was locked by a different account, or it was changed after it was locked."),
)


def friendly_error(raw: str) -> tuple[str, str]:
    """Turn an error into (what happened, what to do), in plain words."""
    low = (raw or "").lower()
    for words, headline, tip in _ERRORS:
        if any(word in low for word in words):
            return headline, tip
    return raw or "That didn't work", "Please try again."


def flash(kind: str, title: str, detail: str = "") -> None:
    st.session_state["_fv_flash"] = (kind, title, detail)


def pop_flash() -> Optional[tuple[str, str, str]]:
    return st.session_state.pop("_fv_flash", None)


def navigate_to(page: str) -> None:
    st.session_state["_fv_nav_target"] = page
    st.rerun()


def file_lists(wf, user: str) -> tuple[List[Dict], List[Dict]]:
    """(locked, open) of this person. A file that is open in its program is only in the second list."""
    row = wf.db.get_user(user)
    everything = user_locked_entries(wf, user)
    in_use = {r["locked_path"]: r for r in wf.db.list_open_items(row["id"])}
    spaces = {str(Path(e["locked"]).resolve()): entry_space(e) for e in everything}
    opened = [{"user": user, "path": path["temp_path"], "space": spaces.get(locked, SPACES[0]), "item": True,
               "original": path["original"]} for locked, path in in_use.items()]
    return ([e for e in everything if str(Path(e["locked"]).resolve()) not in in_use],
            opened + user_open_entries(user))
