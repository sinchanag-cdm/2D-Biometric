"""Unlocked copies: a file or folder is open in its program, and locks again when it is closed.

The locked file is NOT removed while it is open. The unlocked copy goes to a private folder,
open_items/<random>/<name>, and only there. What is open is written down in the database first,
together with the file key encrypted with data/device.key. So after a crash or a power cut
recover() can finish the job without the person: encrypt what was changed, then remove the copy.

close() in the order that can't lose anything:
  1. nothing changed and the locked file is fine  -> only remove the copy
  2. changed -> encrypt into a new file, read it back and compare, put it in the place of the old
     one in one step, and only then remove the copy.
If a program still holds the copy, nothing happens and PermissionError says: try again later.

The guard (run() at the bottom) is a small second process. It waits until FaceVault stops, also by
a crash or by closing its window, and then locks what is still open as soon as it is closed.
"""
import hashlib
import hmac
import json
import os
import secrets
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Optional

from crypto import keys
from crypto.file_lock import SUFFIX, WrongKeyError, lock_file, read_locked, unlock_file
from crypto.folder_lock import (
    FOLDER_SUFFIX,
    lock_folder_archive,
    unlock_folder_archive,
    validate_folder_for_lock,
    verify_folder_matches_manifest,
)

FOLDER = Path("open_items")
# What programs leave next to a file they work on. Everything else there was saved by the person.
_JUNK_STARTS, _JUNK_ENDS = ("~$", "~wrl", ".~lock", "~df"), (".tmp", ".temp", ".crdownload")
_JUNK_NAMES = {"thumbs.db", "desktop.ini", ".ds_store"}


def _free(path: Path, ending: str) -> Path:
    """path, or the same name with a number if something is there already. ending: .locked or .folder.locked"""
    stem, n = path.name.removesuffix(ending), 1
    name, dot, kind = stem.partition(".") if ending == SUFFIX else (stem, "", "")
    while path.exists():
        n += 1
        path = path.with_name(f"{name} ({n}){dot}{kind}{ending}")
    return path


def _wipe(path: Path) -> None:
    """Overwrite, then remove. (On an SSD the old blocks may survive inside the drive. That is what
    disk encryption such as BitLocker is for.)"""
    if path.is_dir() and not path.is_symlink():
        for child in list(path.iterdir()):
            _wipe(child)
        path.rmdir()
        return
    if path.is_symlink():
        path.unlink()
        return
    os.chmod(path, 0o600)                     # Windows can't remove a file marked read-only
    with open(path, "r+b") as fh:
        left = os.fstat(fh.fileno()).st_size
        while left > 0:
            left -= fh.write(bytes(min(left, 1 << 20)))
        fh.flush()
        os.fsync(fh.fileno())
    path.unlink()


class OpenItems:
    def __init__(self, db, log, folder=None, guard: bool = False):
        self.db, self.log, self._guard, self._guard_started = db, log, guard, False
        self.folder = Path(folder or FOLDER).resolve()
        self._lock = threading.RLock()                    # the page and the watchers both close things
        self._owner = None

    # ---------- open ----------
    def open(self, user_id: int, username: str, key: bytes, locked_path, original) -> Path:
        """Decrypt into the private folder. Returns the path of the copy."""
        locked = Path(locked_path).resolve()
        is_folder = locked.name.endswith(FOLDER_SUFFIX)
        for row in self.db.list_open_items(user_id):
            if Path(row["locked_path"]) == locked and Path(row["temp_path"]).exists():
                return Path(row["temp_path"])             # it is open already
        name = locked.name.removesuffix(FOLDER_SUFFIX if is_folder else SUFFIX)
        room = self.folder / secrets.token_hex(6)
        copy = room / name
        if not is_folder:
            read_locked(locked, key)                      # a wrong key must not leave anything behind
        room.mkdir(parents=True, mode=0o700)
        sealed = keys.wrap_key(keys.load_device_key(), key, f"open:{copy}")
        self.db.add_open_item(copy, user_id, locked, original, sealed, b"")       # before any content exists
        try:
            if is_folder:
                made = unlock_folder_archive(locked, key, out_dir=str(room), keep_locked=True)
                if made != copy:
                    made.rename(copy)
            else:
                unlock_file(locked, key, copy)
            mark = self._fingerprint(copy, key)
            with self.db._tx() as c:
                c.execute("UPDATE open_items SET fingerprint = ? WHERE temp_path = ?", (mark, str(copy)))
        except Exception:
            self._remove(copy)
            raise
        self._start_guard()
        return copy

    @staticmethod
    def _fingerprint(path: Path, key: bytes) -> bytes:
        mark = hmac.new(key, b"content:", hashlib.sha256)
        if path.is_dir():
            _, manifest = validate_folder_for_lock(path)
            mark.update(json.dumps([manifest["dirs"], sorted((n, s, h.hex()) for n, (s, h) in
                                                             manifest["files"].items())]).encode())
        else:
            with open(path, "rb") as fh:
                while block := fh.read(1 << 20):
                    mark.update(block)
        return mark.digest()

    # ---------- close ----------
    def _remove(self, copy: Path) -> None:
        """Remove the copy with its room, then forget it. In this order, so that it is never forgotten
        while something is left."""
        if copy.parent.exists():
            _wipe(copy.parent)
        self.db.remove_open_item(copy)

    def key_of(self, row) -> bytes:
        return keys.unwrap_key(keys.load_device_key(), bytes(row["sealed_key"]), f"open:{row['temp_path']}")

    def close(self, temp_path) -> Optional[dict]:
        """Lock it again. None if it was done already, otherwise
        {"locked": Path, "changed": bool, "extra": [locked files that were saved next to it]}."""
        with self._lock:
            row = self.db.get_open_item(temp_path)
            if row is None:
                return None
            copy, locked, key, uid = Path(temp_path), Path(row["locked_path"]), self.key_of(row), row["user_id"]
            user = next((u["username"] for u in self.db.list_users() if u["id"] == uid), None)
            if not row["fingerprint"]:                    # stopped while opening: only half a copy
                self._remove(copy)
                return {"locked": locked, "changed": False, "extra": []}
            changed, aside = False, copy.with_name(copy.name + ".closing")
            if aside.exists() and not copy.exists():      # stopped halfway the last time: start again
                os.rename(aside, copy)
            if copy.exists():
                now = self._fingerprint(copy, key)
                changed = now != bytes(row["fingerprint"])
                if changed or not self._still_fine(locked, key, copy.is_dir(), now):
                    locked = self._save(copy, aside, locked, key, now, row)
                else:
                    os.rename(copy, aside)                # refused by Windows while a program holds it
            extra = self._keep_others(copy, key, uid, row)
            self._remove(copy)
        self.log.log_lock_file(uid, f"{locked.name} ({'changes saved' if changed else 'no changes'})", username=user)
        return {"locked": locked, "changed": changed, "extra": extra}

    def _still_fine(self, locked: Path, key: bytes, is_folder: bool, mark: bytes) -> bool:
        """Does the locked file hold exactly this content?"""
        try:
            if not is_folder:
                return hmac.new(key, b"content:" + read_locked(locked, key), hashlib.sha256).digest() == mark
            from cryptography.hazmat.primitives.ciphers.aead import AESGCM
            blob = locked.read_bytes()
            AESGCM(key).decrypt(blob[4:16], blob[16:], blob[:4])
            return True                                   # unchanged since it came out of this archive
        except Exception:
            return False

    def _save(self, copy: Path, aside: Path, locked: Path, key: bytes, mark: bytes, row) -> Path:
        """Encrypt the copy and put it in the place of the old locked file."""
        ending = FOLDER_SUFFIX if copy.is_dir() else SUFFIX
        place = locked.parent
        if not place.is_dir() or not os.access(place, os.W_OK):       # a USB stick that was pulled out
            place = self.folder.parent / "kept_files"
            place.mkdir(parents=True, exist_ok=True)
        mine = place == locked.parent and (not locked.exists() or self._opens(locked, key))
        target = locked if mine else _free(place / locked.name, ending)
        stage = place / f".facevault-{secrets.token_hex(4)}"
        stage.mkdir()
        try:
            if copy.is_dir():
                fresh, nonce, manifest = lock_folder_archive(copy, key, out_dir=str(stage))
                verify_folder_matches_manifest(copy, manifest)
            else:
                fresh, nonce = lock_file(copy, key, str(stage))
            if self._fingerprint(copy, key) != mark:
                raise PermissionError(f"{copy.name} was saved just now")
            os.rename(copy, aside)                        # refused by Windows while a program holds it
            try:
                os.replace(fresh, target)
            except OSError:
                os.rename(aside, copy)
                raise
        except RuntimeError as exc:                       # the folder changed while it was read
            raise PermissionError(str(exc)) from exc
        finally:
            shutil.rmtree(stage, ignore_errors=True)
        uid = row["user_id"]
        self.db.remove_locked_file(uid, row["locked_path"])
        self.db.add_locked_file(uid, target.name.removesuffix(ending), str(target), nonce)
        if target != locked:
            with self.db._tx() as c:
                c.execute("UPDATE open_items SET locked_path = ? WHERE temp_path = ?", (str(target), row["temp_path"]))
        return target

    @staticmethod
    def _opens(locked: Path, key: bytes) -> bool:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        try:
            blob = locked.read_bytes()
            AESGCM(key).decrypt(blob[4:16], blob[16:], blob[:4])
            return True
        except Exception:
            return False

    def _keep_others(self, copy: Path, key: bytes, uid: int, row) -> list:
        """Things the person saved next to the copy with "Save as": lock them next to the original."""
        room, kept = copy.parent, []
        if not room.is_dir():
            return kept
        for item in list(room.iterdir()):
            low = item.name.lower()
            if (item.name in (copy.name, copy.name + ".closing") or low in _JUNK_NAMES
                    or low.startswith(_JUNK_STARTS) or low.endswith(_JUNK_ENDS)):
                continue
            if item.is_file() and item.stat().st_size == 0:
                continue
            ending = FOLDER_SUFFIX if item.is_dir() else SUFFIX
            place = Path(row["locked_path"]).parent
            if not place.is_dir() or not os.access(place, os.W_OK):
                place = self.folder.parent / "kept_files"
                place.mkdir(parents=True, exist_ok=True)
            stage = place / f".facevault-{secrets.token_hex(4)}"
            stage.mkdir()
            try:
                fresh, nonce = (lock_folder_archive(item, key, out_dir=str(stage)) if item.is_dir()
                                else lock_file(item, key, str(stage)))[:2]
                target = _free(place / (item.name + ending), ending)
                os.rename(fresh, target)
            finally:
                shutil.rmtree(stage, ignore_errors=True)
            self.db.add_locked_file(uid, target.name.removesuffix(ending), str(target), nonce)
            _wipe(item)
            kept.append(target)
        return kept

    def keep_unlocked(self, temp_path) -> Path:
        """Leave it unlocked for good: move the copy back to where the original was."""
        with self._lock:
            row = self.db.get_open_item(temp_path)
            if row is None or not Path(temp_path).exists():
                raise FileNotFoundError("It is not open any more")
            copy, locked, key = Path(temp_path), Path(row["locked_path"]), self.key_of(row)
            place, name = Path(row["original"]).parent, copy.name
            if not place.is_dir():
                place = locked.parent
            target, n = place / name, 0
            while target.exists():
                n += 1
                target = place / f"{copy.stem} (unlocked{f' {n}' if n > 1 else ''}){copy.suffix}"
            (shutil.copytree if copy.is_dir() else shutil.copy2)(copy, target)
            if self._fingerprint(target, key) != self._fingerprint(copy, key):
                raise OSError("The copy is not complete. Nothing was changed.")
            self._keep_others(copy, key, row["user_id"], row)
            self._remove(copy)
            locked.unlink(missing_ok=True)
            self.db.remove_locked_file(row["user_id"], row["locked_path"])
        return target

    # ---------- after a crash ----------
    def claim(self, wait: float = 0) -> bool:
        """Only one process at a time looks after the open files: FaceVault, or else the guard."""
        if self._owner is not None:
            return True
        self.folder.mkdir(parents=True, exist_ok=True)
        end = time.monotonic() + wait
        while True:
            fh = open(self.folder / ".owner", "a+b")
            try:
                if os.name == "nt":
                    import msvcrt
                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                self._owner = fh
                return True
            except OSError:
                fh.close()
            if time.monotonic() >= end:
                return False
            time.sleep(0.1)

    def release(self) -> None:
        if self._owner is not None:
            self._owner.close()
            self._owner = None

    def recover(self, auto) -> list:
        """Lock everything that is still open. What its program still shows is watched until it closes."""
        done = []
        for row in self.db.list_open_items():
            copy = Path(row["temp_path"])
            try:
                if copy.exists() and (auto.busy(copy) or auto.shown(copy)):
                    self.watch(auto, copy, lambda: None, already_open=True)
                    continue
                result = self.close(copy)
                if result:
                    done.append({**result, "user_id": row["user_id"]})
            except PermissionError:
                self.watch(auto, copy, lambda: None, already_open=True)
            except Exception as exc:                      # the next start tries again
                self.log.log_app_error(row["user_id"], f"could not lock {copy.name} again: {exc}")
        return done

    def watch(self, auto, copy, opener, already_open: bool = False) -> None:
        auto.watch(copy, opener, lambda: self.close(copy), lambda: self.close(copy), already_open)

    def _start_guard(self) -> None:
        if not self._guard or self._guard_started:
            return
        self._guard_started = True
        how = ({"creationflags": 0x00000008 | 0x00000200}            # no console: closing it doesn't stop the guard
               if os.name == "nt" else {"start_new_session": True})
        nothing = subprocess.DEVNULL
        try:
            subprocess.Popen([sys.executable, "-m", "app.open_items", self.db.path, str(self.folder)],
                             stdin=nothing, stdout=nothing, stderr=nothing, close_fds=True,
                             env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])}, **how)
        except OSError as exc:
            self.log.log_app_error(None, f"the guard did not start: {exc}")


def run(db_path: str, folder: str, auto=None, every: float = 1.0) -> None:
    """The guard. Ends when nothing is open, or when FaceVault runs again and takes over."""
    from app.auto_lock import AutoLock
    from storage.db import Database
    from storage.logs import Logger

    db = Database(db_path)
    items, auto = OpenItems(db, Logger(db), folder), auto or AutoLock()
    while not items.claim():                              # FaceVault is running
        time.sleep(every)
    while rows := db.list_open_items():
        if any(auto.state(r["temp_path"]) is None for r in rows):
            items.recover(auto)
        time.sleep(every)
        with items._lock:                                 # nothing is being locked right now ...
            items.release()                               # ... so FaceVault can take over if it is back
            time.sleep(0.3)
            if not items.claim():
                return                                    # the watchers end with this process
    items.release()
    db.close()


if __name__ == "__main__":
    run(sys.argv[1], sys.argv[2])
