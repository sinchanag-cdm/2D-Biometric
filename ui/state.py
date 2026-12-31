"""Shared UI state, user memory, file registry, and Windows file picker helpers."""
import json
import subprocess
import sys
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


def _registry_path() -> Path:
    return Path(f"data/locked_files_{mode()}.json")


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
    """Return active user if registered in current mode's DB, else clear stale cache."""
    current = get_active_user()
    if current:
        try:
            if wf.db.get_user(current) is not None:
                return current
        except Exception:
            return current
    users = list_registered_users(wf)
    if len(users) == 1:
        set_active_user(users[0])
        return users[0]
    if current:
        set_active_user("")
    return ""


def load_locked_registry() -> List[Dict]:
    try:
        data = json.loads(_registry_path().read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def save_locked_registry(items: List[Dict]) -> None:
    _registry_path().parent.mkdir(parents=True, exist_ok=True)
    _registry_path().write_text(json.dumps(items, indent=2), encoding="utf-8")


def add_locked_entry(user: str, original: str | Path, locked: str | Path) -> None:
    locked_str = str(locked)
    items = [e for e in load_locked_registry() if e.get("locked") != locked_str]
    items.append(
        {
            "user": user,
            "original": str(original),
            "locked": locked_str,
            "when": datetime.now().strftime("%d %b %Y, %H:%M"),
        }
    )
    save_locked_registry(items)


def remove_locked_entry(locked: str | Path) -> None:
    locked_str = str(locked)
    save_locked_registry([e for e in load_locked_registry() if e.get("locked") != locked_str])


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


def friendly_error(raw: str) -> tuple[str, str]:
    """Map technical or terse error strings into (headline, helpful_tip)."""
    low = (raw or "").lower()
    if "already registered" in low:
        return (
            "This face is already registered. You cannot register it with another account.",
            "Use your existing account, or try again with a different person.",
        )
    if "locked out" in low or "too many failed" in low:
        return (
            "Temporarily locked for your protection",
            "Too many unsuccessful attempts in a row. Please wait 90 seconds before trying again.",
        )
    if "liveness" in low:
        return (
            "Liveness check didn't pass",
            "Follow the on-screen movement prompt clearly in good lighting before the timer runs out.",
        )
    if "face mismatch" in low or "not recognised" in low:
        return (
            "Face did not match this account",
            "Look straight at the camera with even lighting and no obstructions, then try again.",
        )
    if "mouth closed" in low or "face forward" in low or "timed out" in low:
        return (
            "Please face forward and hold steady",
            "After liveness, look straight at the camera with your mouth closed and hold still, then try again.",
        )
    if "no clear face" in low or "no face" in low:
        return (
            "Couldn't get a clear face capture",
            "Center your face inside the oval guide, add more light, and hold steady for a moment.",
        )
    if "webcam" in low or "camera" in low:
        return (
            "Camera unavailable",
            "Make sure your webcam is connected and not in use by another application (Zoom, Teams, etc.).",
        )
    if "unknown user" in low:
        return (
            "Account not found",
            "Register this username first on the Register screen.",
        )
    if "wrong key" in low:
        return (
            "Key did not unlock this file",
            "This file may have been locked by a different account or modified on disk.",
        )
    return (raw or "Verification did not succeed", "Check your lighting and camera alignment, then try again.")


def flash(kind: str, title: str, detail: str = "") -> None:
    st.session_state["_fv_flash"] = (kind, title, detail)


def pop_flash() -> Optional[tuple[str, str, str]]:
    return st.session_state.pop("_fv_flash", None)


def navigate_to(page: str) -> None:
    st.session_state["_fv_nav_target"] = page
    st.rerun()
