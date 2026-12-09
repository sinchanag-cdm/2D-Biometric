"""Registration / lock / unlock flows.

Face + fuzzy-extractor code plugs in through FaceBackend.
OTP is used ONLY at registration; unlock and lock are face-only.
"""
import hashlib
import hmac
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional, Sequence, Tuple

from crypto.file_lock import WrongKeyError, lock_file, unlock_file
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

    # ---------- registration (face + OTP, once) ----------
    def register(self, username: str, otp_kind: str = "TOTP") -> Tuple[int, str]:
        """Returns (user_id, otp_secret). Show the secret to the user once."""
        if self.db.get_user(username) is not None:
            raise ValueError("Username already exists")
        if not self.backend.liveness_check():
            self.log.log_liveness_fail(None, "registration")
            raise AuthError("Liveness check failed")

        embedding = self.backend.get_embedding()
        key, helper_data, salt = self.backend.enroll_key(embedding)

        user_id = self.db.add_user(username)
        self.db.save_template(user_id, helper_data, salt, _key_check(key))
        otp_secret = self.otp.enroll(user_id, otp_kind)
        self.log.log_register(user_id, f"face + {otp_kind}")
        return user_id, otp_secret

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
        # ---------- lock / unlock (no OTP, no typing) ----------
    def lock(self, username: str, path, out_dir=None, delete_original: bool = True) -> Path:
        uid, key = self._authenticate(username)
        locked, nonce = lock_file(path, key, out_dir)
        name = Path(path).name
        self.db.add_locked_file(uid, name, str(locked), nonce)

        locked_p, orig_p = Path(locked), Path(path)
        if (delete_original and locked_p.is_file() and locked_p.stat().st_size > 0
                and locked_p.resolve() != orig_p.resolve()):
            orig_p.unlink()

        self.log.log_lock_file(uid, name)
        return locked

    def unlock(self, username: str, locked_path, out_path) -> Path:
        uid, key = self._authenticate(username)
        try:
            out = unlock_file(locked_path, key, out_path)
        except WrongKeyError:
            self._fail(uid, "wrong key for this file")
        self.log.log_unlock_ok(uid, Path(locked_path).name)
        return out