"""Registration / lock / unlock flows.

Face + fuzzy-extractor code plugs in through FaceBackend.
Lock and unlock are face-only. A one-time-password (OTP) secret is NOT made any more
unless you ask for one with register(name, otp_kind="TOTP"), because no screen uses it.
Backup: at registration the user also gets 8 one-time backup codes. If the face
check ever fails for good, unlock_with_code() opens a file with one code, once.
"""
import hashlib
import hmac
import os
import shutil
import tempfile
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional, Sequence, Tuple

from crypto.file_lock import WrongKeyError, lock_file, unlock_file, write_safely
from crypto.folder_lock import is_locked_folder, lock_folder, unlock_folder
from crypto import keys
from otp.passwords import generate_backup_codes, normalize_code
from otp.service import OTPService
from storage.db import Database
from storage.logs import Logger


class AuthError(Exception):
    """Authentication failed (face mismatch, liveness, wrong key, unknown user)."""


class LockedOutError(AuthError):
    """Too many recent failed attempts."""


@dataclass
class FaceBackend:
    """The four functions your teammates provide."""
    get_embedding: Callable[[], Sequence[float]]    # camera -> face embedding
    liveness_check: Callable[[], bool]              # automatic, no user action
    enroll_key: Callable[[Sequence[float]], Tuple[bytes, bytes, bytes]]
    # enroll_key(embedding) -> (key32, helper_data, salt)
    reproduce_key: Callable[[Sequence[float], bytes, bytes], Optional[bytes]]
    # reproduce_key(embedding, helper_data, salt) -> key32, or None if it fails


OPEN_DIR = Path("data") / "open"     # private place for files opened with the face


@dataclass
class OpenedItem:
    """A locked file or folder that is open right now. The .locked file stays where it
    is; a private copy lives in `opened_path` until close_opened() locks it again."""
    user_id: int
    locked_path: Path
    opened_path: Path
    work_dir: Path
    key: bytes = field(repr=False)          # kept in memory only while it is open


def _key_check(key: bytes) -> bytes:
    return hashlib.sha256(b"face-key-check:" + key).digest()


class Workflow:
    def __init__(self, db: Database, backend: FaceBackend,
                 max_failures: int = 3, lockout_seconds: int = 300):
        self.db = db
        self.backend = backend
        self.log = Logger(db)
        self.otp = OTPService(db, self.log)
        self.max_failures = max_failures
        self.lockout_seconds = lockout_seconds
        self.last_backup_codes = []     # filled by register(); show once, never store

    # ---------- registration (face + OTP, once) ----------
    def register(self, username: str, otp_kind: Optional[str] = None) -> Tuple[int, Optional[str]]:
        """Returns (user_id, otp_secret). otp_secret is None unless otp_kind is given."""
        if self.db.get_user(username) is not None:
            raise ValueError("Username already exists")
        if not self.backend.liveness_check():
            self.log.log_liveness_fail(None, "registration")
            raise AuthError("Liveness check failed")

        embedding = self.backend.get_embedding()
        key, helper_data, salt = self.backend.enroll_key(embedding)

        user_id = self.db.add_user(username)
        self.db.save_template(user_id, helper_data, salt, _key_check(key))
        otp_secret = self.otp.enroll(user_id, otp_kind) if otp_kind else None
        self.last_backup_codes = self._save_backup_codes(user_id, key)
        self.log.log_register(user_id, f"face + {otp_kind}" if otp_kind else "face")
        return user_id, otp_secret

    # ---------- one-time backup codes (password backup) ----------
    def _save_backup_codes(self, user_id: int, key: bytes):
        """Each code wraps the user's key: key_from_password(code) encrypts it."""
        codes, rows = generate_backup_codes(), []
        for code in codes:
            salt = os.urandom(16)
            rows.append((salt, keys.wrap_key(keys.key_from_password(code, salt), key, "code")))
        self.db.replace_backup_codes(user_id, rows)
        return codes

    def new_backup_codes(self, username: str):
        """Face check, then fresh codes (the old ones stop working)."""
        uid, key = self._authenticate(username)
        return self._save_backup_codes(uid, key)

    def codes_left(self, username: str) -> int:
        user = self.db.get_user(username)
        return 0 if user is None else len(self.db.unused_backup_codes(user["id"]))

    def unlock_with_code(self, username: str, code: str, locked_path, out_path) -> Path:
        """Unlock without the face, using one backup code. The code is used up."""
        user = self.db.get_user(username)
        if user is None:
            self.log.log_unlock_fail(None, f"unknown user: {username}")
            raise AuthError("Unknown user")
        uid = user["id"]
        if self.log.count_failures_since(uid, self.lockout_seconds) >= self.max_failures:
            self.db.log_event("LOCKED_OUT", uid, "too many failed attempts")
            raise LockedOutError("Too many failed attempts, try again later")

        code = normalize_code(code)
        for row in self.db.unused_backup_codes(uid):
            try:
                key = keys.unwrap_key(keys.key_from_password(code, row["salt"]),
                                      row["wrapped_key"], "code")
            except WrongKeyError:
                continue
            try:
                out = (unlock_folder(locked_path, key, out_path) if is_locked_folder(locked_path)
                       else unlock_file(locked_path, key, out_path))
            except WrongKeyError:
                self._fail(uid, "wrong key for this file")
            self.db.mark_backup_code_used(row["id"])
            self.log.log_unlock_ok(uid, f"{Path(locked_path).name} (backup code)")
            return out
        self._fail(uid, "wrong or already used backup code")

    # ---------- face-only authentication ----------
    def _fail(self, user_id: int, reason: str):
        self.log.log_unlock_fail(user_id, reason)
        raise AuthError(reason)

    def _authenticate(self, username: str) -> Tuple[int, bytes]:
        user = self.db.get_user(username)
        if user is None:
            self.log.log_unlock_fail(None, f"unknown user: {username}")
            raise AuthError("Unknown user")
        uid = user["id"]

        if self.log.count_failures_since(uid, self.lockout_seconds) >= self.max_failures:
            self.db.log_event("LOCKED_OUT", uid, "too many failed attempts")
            raise LockedOutError("Too many failed attempts, try again later")

        if not self.backend.liveness_check():
            self.log.log_liveness_fail(uid, "automatic liveness")
            self._fail(uid, "liveness failed")

        embedding = self.backend.get_embedding()
        t = self.db.get_template(uid)
        key = self.backend.reproduce_key(embedding, t["helper_data"], t["salt"])
        if key is None or not hmac.compare_digest(_key_check(key), t["key_check"]):
            self._fail(uid, "face mismatch")
        return uid, key

    # ---------- lock / unlock (no OTP, no typing) ----------
    def lock(self, username: str, path, out_dir=None, delete_original: bool = False) -> Path:
        """Lock a file, or a whole folder (zipped first). The original is kept unless
        delete_original=True; it is only deleted after the locked copy is verified."""
        uid, key = self._authenticate(username)
        if Path(path).is_dir():
            locked = lock_folder(path, key, out_dir, delete_original=delete_original)
            nonce = None
        else:
            locked, nonce = lock_file(path, key, out_dir)
            if delete_original:
                with tempfile.TemporaryDirectory() as tmp:       # can it really be opened again?
                    check = unlock_file(locked, key, Path(tmp) / "check")
                    same = check.read_bytes() == Path(path).read_bytes()
                if not same:
                    raise OSError("The locked copy could not be verified, so the original was kept")
                Path(path).unlink()
        name = Path(path).name
        self.db.add_locked_file(uid, name, str(locked), nonce)
        self.log.log_lock_file(uid, name)
        return locked

    def unlock(self, username: str, locked_path, out_path) -> Path:
        """For a locked file, out_path is the restored file. For a locked folder
        (name ends in .zip.locked), out_path is the folder to restore it into."""
        uid, key = self._authenticate(username)
        try:
            if is_locked_folder(locked_path):
                out = unlock_folder(locked_path, key, out_path)
            else:
                out = unlock_file(locked_path, key, out_path)
        except WrongKeyError:
            self._fail(uid, "wrong key for this file")
        self.log.log_unlock_ok(uid, Path(locked_path).name)
        return out


    # ---------- open / close / restore (used by the app) ----------
    def open_locked(self, username: str, locked_path) -> OpenedItem:
        """Face check, then decrypt a PRIVATE COPY into data/open/ so it can be viewed
        or edited. The .locked file itself stays locked."""
        uid, key = self._authenticate(username)
        locked_path = Path(locked_path)
        work_dir = (OPEN_DIR / uuid.uuid4().hex[:12]).resolve()
        work_dir.mkdir(parents=True)
        try:
            if is_locked_folder(locked_path):
                opened = unlock_folder(locked_path, key, work_dir)
            else:
                opened = unlock_file(locked_path, key,
                                     work_dir / locked_path.name[: -len(".locked")])
        except WrongKeyError:
            shutil.rmtree(work_dir, ignore_errors=True)
            self._fail(uid, "wrong key for this file")
        self.db.log_event("OPEN", uid, locked_path.name)
        return OpenedItem(uid, locked_path, opened, work_dir, key)

    def close_opened(self, item: OpenedItem, save: bool = True) -> None:
        """Lock the private copy again (saving any changes) and delete it.
        Raises PermissionError if the file is still open in another program."""
        if save:
            with tempfile.TemporaryDirectory(dir=item.work_dir) as tmp:
                if item.opened_path.is_dir():
                    new_locked = lock_folder(item.opened_path, item.key, tmp)
                else:
                    new_locked, _ = lock_file(item.opened_path, item.key, tmp)
                # not os.replace(): the locked file may be on another drive (D: and E:)
                write_safely(item.locked_path, new_locked.read_bytes())
        shutil.rmtree(item.work_dir)                         # fails if still in use
        self.db.log_event("CLOSE", item.user_id, item.locked_path.name)

    def restore(self, username: str, locked_path, out_path) -> Path:
        """Unlock for good: put the original back, delete the .locked file, forget it."""
        out = self.unlock(username, locked_path, out_path)
        Path(locked_path).unlink()
        self.db.remove_locked_file(str(locked_path))
        return out

    def restore_with_code(self, username: str, code: str, locked_path, out_path) -> Path:
        out = self.unlock_with_code(username, code, locked_path, out_path)
        Path(locked_path).unlink()
        self.db.remove_locked_file(str(locked_path))
        return out
