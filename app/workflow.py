"""Registration / lock / unlock flows.

Face + fuzzy-extractor code plugs in through FaceBackend.
OTP is used ONLY at registration; unlock and lock are face-only.
"""
import hashlib
import hmac
import shutil
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional, Sequence, Tuple

FACE_MAX_FAILURES = 3
FACE_LOCKOUT_SECONDS = 90   # 1.5 minutes wait after repeated failed face attempts

from crypto.file_lock import WrongKeyError, lock_file, unlock_file
from crypto.folder_lock import (
    lock_folder_archive,
    unlock_folder_archive,
    validate_folder_for_lock,
    verify_folder_matches_manifest,
)
from otp.service import OTPService
from storage.db import Database
from storage.logs import Logger


class AuthError(Exception):
    """Authentication failed (face mismatch, liveness, wrong key, unknown user)."""


class LivenessError(AuthError):
    """A photo, or a person who was swapped for a photo. Counts as a failed try."""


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
                 max_failures: int = FACE_MAX_FAILURES,
                 lockout_seconds: int = FACE_LOCKOUT_SECONDS,
                 clock: Callable[[], float] = time.time):
        self.db = db
        self.backend = backend
        self.log = Logger(db)
        self.otp = OTPService(db, self.log)
        self.max_failures = max_failures
        self.lockout_seconds = lockout_seconds
        self.clock = clock

    # ---------- registration (face + OTP, once) ----------
    def register(self, username: str, otp_kind: str = "TOTP") -> Tuple[int, str]:
        """Returns (user_id, otp_secret). Show the secret to the user once."""
        if self.db.get_user(username) is not None:
            self.log.log_register(None, f"duplicate username: {username}", ok=False, username=username)
            raise ValueError("Username already exists")
        try:
            if not self.backend.liveness_check():
                self.log.log_liveness_fail(None, "registration", username=username)
                self.log.log_register(None, "liveness failed", ok=False, username=username)
                raise AuthError("Liveness check failed")
            self.log.log_liveness_ok(None, "registration", username=username)
            embedding = self.backend.get_embedding()
        except LivenessError as exc:
            self.log.log_liveness_fail(None, f"registration: {exc}", username=username)
            self.log.log_register(None, "liveness failed", ok=False, username=username)
            raise
        except AuthError as exc:
            low = str(exc).lower()
            if "no clear face" in low or "no face" in low:
                self.log.log_face_not_detected(None, str(exc), username=username)
            if "liveness" not in low:
                self.log.log_register(None, str(exc), ok=False, username=username)
            raise
        except Exception as exc:
            self.log.log_app_error(None, f"registration error: {exc}", username=username)
            raise

        dup_matched, dup_detail = self._check_duplicate_face(embedding)
        if dup_matched:
            msg = f"duplicate face blocked ({dup_detail})" if dup_detail else "duplicate face blocked"
            self.log.log_register(None, msg, ok=False, username=username)
            raise AuthError("This face is already registered. You cannot register it with another account.")

        key, helper_data, salt = self.backend.enroll_key(embedding)

        user_id = self.db.add_user(username)
        self.db.save_template(user_id, helper_data, salt, _key_check(key))
        otp_secret = self.otp.enroll(user_id, otp_kind)
        ok_msg = f"face + {otp_kind} ({dup_detail})" if dup_detail else f"face + {otp_kind}"
        self.log.log_register(user_id, ok_msg, ok=True, username=username)
        return user_id, otp_secret

    def reenroll(self, username: str, otp_kind: str = "TOTP") -> Tuple[int, str]:
        """Safely replace an existing user's face template and OTP only after new capture succeeds."""
        user = self.db.get_user(username)
        if user is None:
            raise AuthError("Unknown user")
        uid = user["id"]

        if self.db.list_locked_files(uid):
            self.log.log_reenrol(uid, "blocked: locked files exist", ok=False, username=username)
            raise AuthError(
                "Cannot re-enroll while locked files exist. Unlock your files first, "
                "because a new face key may not open them."
            )

        try:
            if not self.backend.liveness_check():
                self.log.log_liveness_fail(uid, "re-enrollment", username=username)
                self.log.log_reenrol(uid, "liveness failed", ok=False, username=username)
                raise AuthError("Liveness check failed")
            self.log.log_liveness_ok(uid, "re-enrollment", username=username)
            embedding = self.backend.get_embedding()
        except LivenessError as exc:
            self.log.log_liveness_fail(uid, f"re-enrollment: {exc}", username=username)
            self.log.log_reenrol(uid, "liveness failed", ok=False, username=username)
            raise
        except AuthError as exc:
            low = str(exc).lower()
            if "no clear face" in low or "no face" in low:
                self.log.log_face_not_detected(uid, str(exc), username=username)
            if "liveness" not in low:
                self.log.log_reenrol(uid, str(exc), ok=False, username=username)
            raise
        except Exception as exc:
            self.log.log_app_error(uid, f"re-enrollment error: {exc}", username=username)
            raise

        dup_matched, dup_detail = self._check_duplicate_face(embedding, exclude_user_id=uid)
        if dup_matched:
            msg = f"duplicate face blocked ({dup_detail})" if dup_detail else "duplicate face blocked"
            self.log.log_reenrol(uid, msg, ok=False, username=username)
            raise AuthError("This face is already registered. You cannot register it with another account.")

        key, helper_data, salt = self.backend.enroll_key(embedding)
        self.db.save_template(uid, helper_data, salt, _key_check(key))
        otp_secret = self.otp.enroll(uid, otp_kind)
        ok_msg = f"face + {otp_kind} ({dup_detail})" if dup_detail else f"face + {otp_kind}"
        self.log.log_reenrol(uid, ok_msg, ok=True, username=username)
        return uid, otp_secret

    def _check_duplicate_face(self, embedding, exclude_user_id: Optional[int] = None) -> tuple[bool, str]:
        """Check whether `embedding` matches any already-enrolled face template (returns (matched, score_summary))."""
        checks = []
        for t in self.db.list_templates():
            if exclude_user_id is not None and t["user_id"] == exclude_user_id:
                continue
            matched_key = self.backend.reproduce_key(embedding, t["helper_data"], t["salt"])
            method, score = self._face_check_detail()
            if matched_key is not None and hmac.compare_digest(_key_check(matched_key), t["key_check"]):
                tag = f"uid={t['user_id']}:match:{method or 'ok'}"
                if score is not None:
                    tag += f" score={score}"
                checks.append(tag)
                return True, ", ".join(checks)
            if score is not None:
                checks.append(f"uid={t['user_id']}:fuzzy=fail score={score}")
            elif method is not None:
                checks.append(f"uid={t['user_id']}:{method}")
        return False, ", ".join(checks)

    def _face_check_detail(self) -> tuple[Optional[str], Optional[float]]:
        """Read non-sensitive method/score from face.face_key when using the real face module."""
        if getattr(self.backend.reproduce_key, "__module__", "") != "face.face_key":
            return None, None
        try:
            from face import face_key
            return face_key.last_result.get("method"), face_key.last_result.get("score")
        except Exception:
            return None, None

    # ---------- face-only authentication ----------
    def _fail(self, user_id: int, reason: str, log_detail: Optional[str] = None,
              *, fail_event: str = "UNLOCK_FAIL", username: Optional[str] = None):
        if fail_event == "LOCK_FAIL":
            self.log.log_lock_fail(user_id, log_detail or reason, username=username, ts=self.clock())
        else:
            self.log.log_unlock_fail(user_id, log_detail or reason, username=username, ts=self.clock())
        raise AuthError(reason)

    def _authenticate(self, username: str, *, fail_event: str = "UNLOCK_FAIL") -> Tuple[int, bytes]:
        user = self.db.get_user(username)
        if user is None:
            if fail_event == "LOCK_FAIL":
                self.log.log_lock_fail(None, f"unknown user: {username}", username=username, ts=self.clock())
            else:
                self.log.log_unlock_fail(None, f"unknown user: {username}", username=username, ts=self.clock())
            raise AuthError("Unknown user")
        uid = user["id"]

        if self.log.count_failures_since(uid, self.lockout_seconds, now=self.clock()) >= self.max_failures:
            self.db.log_event(
                "LOCKED_OUT", uid, "too many failed attempts",
                username=username, status="Failed", ts=self.clock(),
            )
            raise LockedOutError(
                f"Too many failed attempts, try again in {self.lockout_seconds} seconds"
            )

        self.log.log_auth_start(uid, "face authentication", username=username)

        try:
            live_ok = self.backend.liveness_check()
        except LivenessError as exc:
            self.log.log_liveness_fail(uid, str(exc), username=username)
            self._fail(uid, str(exc), fail_event=fail_event, username=username)
        except AuthError as exc:          # nobody in front of the camera: not a failed try
            self.log.log_face_not_detected(uid, str(exc), username=username)
            raise
        except Exception as exc:
            self.log.log_app_error(uid, f"camera/liveness error: {exc}", username=username)
            raise

        if not live_ok:
            self.log.log_liveness_fail(uid, "automatic liveness", username=username)
            self._fail(uid, "liveness failed", fail_event=fail_event, username=username)
        self.log.log_liveness_ok(uid, "automatic liveness", username=username)

        try:
            embedding = self.backend.get_embedding()
        except LivenessError as exc:      # the person was swapped for a photo
            self.log.log_liveness_fail(uid, str(exc), username=username)
            self._fail(uid, str(exc), fail_event=fail_event, username=username)
        except AuthError as exc:
            low = str(exc).lower()
            if "no clear face" in low or "no face" in low:
                self.log.log_face_not_detected(uid, str(exc), username=username)
            elif fail_event == "LOCK_FAIL":
                self.log.log_lock_fail(uid, str(exc), username=username, ts=self.clock())
            else:
                self.log.log_auth_fail(uid, str(exc), username=username)
            raise
        except Exception as exc:
            self.log.log_app_error(uid, f"capture error: {exc}", username=username)
            raise

        t = self.db.get_template(uid)
        key = self.backend.reproduce_key(embedding, t["helper_data"], t["salt"])
        method, score = self._face_check_detail()
        if key is None or not hmac.compare_digest(_key_check(key), t["key_check"]):
            if score is not None:
                detail = f"face mismatch (check=fuzzy+template, score={score})"
            elif method is None and getattr(self.backend.reproduce_key, "__module__", "") == "face.face_key":
                detail = "face mismatch (check=fuzzy+template)"
            else:
                detail = "face mismatch"
            self._fail(uid, "face mismatch", log_detail=detail, fail_event=fail_event, username=username)

        if method == "template" and score is not None:
            ok_detail = f"face verified (check=template, score={score})"
        elif method:
            ok_detail = f"face verified (check={method})"
        else:
            ok_detail = "face verified"
        self.log.log_auth_ok(uid, ok_detail, username=username)
        return uid, key

    # ---------- lock / unlock (no OTP, no typing) ----------
    def lock(self, username: str, path, out_dir=None, delete_original: bool = True) -> Path:
        orig_p = Path(path)
        name = orig_p.name
        user_row = self.db.get_user(username)
        uid_hint = user_row["id"] if user_row else None
        if orig_p.is_file() and orig_p.stat().st_size == 0:
            self.log.log_lock_fail(uid_hint, f"{name}: empty file (0 bytes)", username=username, ts=self.clock())
            raise ValueError(f"Cannot lock '{name}': file is empty (0 bytes). File was NOT locked.")

        self.log.log_lock_request(uid_hint, name, username=username)
        try:
            uid, key = self._authenticate(username, fail_event="LOCK_FAIL")
        except LockedOutError as exc:
            raise LockedOutError(f"{exc}. File was NOT locked.") from exc
        except AuthError as exc:
            raise AuthError(f"{exc}. File was NOT locked.") from exc
        try:
            locked, nonce = lock_file(path, key, out_dir)
        except Exception as exc:
            self.log.log_lock_fail(uid, f"{name}: {exc}", username=username, ts=self.clock())
            raise type(exc)(f"{exc}. File was NOT locked.") from exc
        self.db.add_locked_file(uid, name, str(locked), nonce)

        locked_p = Path(locked)
        if (delete_original and locked_p.is_file() and locked_p.stat().st_size > 0
                and locked_p.resolve() != orig_p.resolve()):
            try:
                orig_p.unlink()
            except OSError as exc:
                self.log.log_app_error(uid, f"could not remove original ({name}): {exc}", username=username)
                raise OSError(f"Encrypted copy verified, but could not remove original file: {exc}") from exc

        self.log.log_lock_file(uid, name, username=username)
        return locked

    def unlock(self, username: str, locked_path, out_path) -> Path:
        name = Path(locked_path).name
        user_row = self.db.get_user(username)
        self.log.log_unlock_request(user_row["id"] if user_row else None, name, username=username)
        try:
            uid, key = self._authenticate(username)
        except LockedOutError as exc:
            self.log.log_unlock_denied(user_row["id"] if user_row else None, f"{name}: {exc}", username=username)
            raise
        try:
            out = unlock_file(locked_path, key, out_path)
        except WrongKeyError:
            self._fail(uid, "wrong key for this file")
        except Exception as exc:
            self.log.log_app_error(uid, f"unlock error ({name}): {exc}", username=username)
            raise
        locked_p, out_p = Path(locked_path), Path(out)
        if out_p.is_file() and locked_p.resolve() != out_p.resolve():
            locked_p.unlink(missing_ok=True)
        self.db.remove_locked_file(uid, str(locked_path))
        self.log.log_unlock_ok(uid, name, username=username)
        return out

    def lock_folder(self, username: str, folder_path, out_dir=None, delete_original: bool = True) -> Path:
        """Validate, face-authenticate once, encrypt folder to .folder.locked, record in DB, then remove original."""
        src, manifest = validate_folder_for_lock(folder_path)
        name = src.name
        user_row = self.db.get_user(username)
        uid_hint = user_row["id"] if user_row else None

        self.log.log_lock_request(uid_hint, name, username=username)
        try:
            uid, key = self._authenticate(username, fail_event="LOCK_FAIL")
        except LockedOutError as exc:
            raise LockedOutError(f"{exc}. Folder was NOT locked.") from exc
        except AuthError as exc:
            raise AuthError(f"{exc}. Folder was NOT locked.") from exc

        try:
            locked, nonce, checked_manifest = lock_folder_archive(
                src, key, out_dir=out_dir, manifest=manifest
            )
        except Exception as exc:
            self.log.log_lock_fail(uid, f"{name}: {exc}", username=username, ts=self.clock())
            raise type(exc)(f"{exc}. Folder was NOT locked.") from exc

        # Record in DB BEFORE deleting the original folder
        self.db.add_locked_file(uid, name, str(locked), nonce)

        # Re-check live folder against manifest just before deletion
        try:
            verify_folder_matches_manifest(src, checked_manifest)
        except Exception as exc:
            Path(locked).unlink(missing_ok=True)
            self.db.remove_locked_file(uid, str(locked))
            self.log.log_lock_fail(uid, f"{name}: {exc}", username=username, ts=self.clock())
            raise

        if delete_original and Path(locked).is_file() and Path(locked).stat().st_size > 0:
            try:
                shutil.rmtree(src)
            except OSError as exc:
                self.log.log_app_error(
                    uid,
                    f"could not remove original folder ({name}): {exc}",
                    username=username,
                )
                raise OSError(
                    f"Verified encrypted archive '{Path(locked).name}' was saved and recorded, "
                    f"but could not remove original folder '{name}': {exc}. "
                    f"Both the original folder and '{Path(locked).name}' remain."
                ) from exc

        self.log.log_lock_file(uid, name, username=username)
        return locked

    def unlock_folder(self, username: str, locked_path, out_dir=None) -> Path:
        """Face-authenticate once, decrypt .folder.locked to staging, verify, move into place, then clean up."""
        name = Path(locked_path).name
        user_row = self.db.get_user(username)
        self.log.log_unlock_request(user_row["id"] if user_row else None, name, username=username)
        try:
            uid, key = self._authenticate(username)
        except LockedOutError as exc:
            self.log.log_unlock_denied(user_row["id"] if user_row else None, f"{name}: {exc}", username=username)
            raise
        try:
            out = unlock_folder_archive(locked_path, key, out_dir=out_dir)
        except WrongKeyError:
            self._fail(uid, "wrong key for this file")
        except Exception as exc:
            self.log.log_app_error(uid, f"unlock folder error ({name}): {exc}", username=username)
            raise
        self.db.remove_locked_file(uid, str(locked_path))
        self.log.log_unlock_ok(uid, name, username=username)
        return out

    # ---------- admin user management ----------
    def admin_delete_user(
        self,
        username: str,
        *,
        confirm_username: str,
        admin_token: Optional[str] = None,
        session_id: Optional[str] = None,
    ) -> None:
        """Admin-only deletion: removes face template & OTP keys, keeps audit logs."""
        self.log.require_admin_token(admin_token, session_id=session_id)
        user = self.db.get_user(username)
        if user is None:
            raise AuthError("Unknown user")
        if (confirm_username or "").strip() != username:
            raise ValueError("Type the exact username to confirm deletion.")
        uid = user["id"]
        if self.db.list_locked_files(uid):
            raise AuthError(
                f"Cannot delete '{username}' while locked files exist. Unlock their files first."
            )
        self.db.delete_user(uid)
        self.log.log_user_deleted(username, "deleted by admin")