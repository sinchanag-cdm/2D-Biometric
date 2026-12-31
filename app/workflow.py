"""Registration / lock / unlock flows.

Face + fuzzy-extractor code plugs in through FaceBackend.
Lock and unlock are face-only. A one-time-password (OTP) secret is NOT made any more
unless you ask for one with register(name, otp_kind="TOTP"), because no screen uses it.
Backup: at registration the user also gets 8 one-time backup codes. If the face
check ever fails for good, unlock_with_code() opens a file with one code, once.
"""
import ast
import hashlib
import hmac
import os
import shutil
import tempfile
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional, Sequence, Tuple

from app.viewer_watch import facelock_runs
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


class OldFaceError(AuthError):
    """Registered with the old face model, which could not tell brothers apart."""


@dataclass
class FaceBackend:
    """The four functions your teammates provide."""
    get_embedding: Callable[[], Sequence[float]]    # camera -> face embedding
    liveness_check: Callable[[], bool]              # automatic, no user action
    enroll_key: Callable[[Sequence[float]], Tuple[bytes, bytes, bytes]]
    # enroll_key(embedding) -> (key32, helper_data, salt)
    reproduce_key: Callable[[Sequence[float], bytes, bytes], Optional[bytes]]
    # reproduce_key(embedding, helper_data, salt) -> key32, or None if it fails
    # Only for registering the same person again (replace_face) and for the PIN:
    is_old: Callable[[bytes], bool] = lambda helper_data: False
    old_embedding: Optional[Callable[[], Sequence[float]]] = None   # same pictures, old model
    prove_old: Optional[Callable[[Sequence[float], bytes], Optional[bytes]]] = None
    store_face: Optional[Callable[..., Tuple[bytes, bytes]]] = None
    # store_face(key, embedding, pin=None) -> (helper_data, salt)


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
    saved: bool = False                     # locked again, only the copy is left to delete
    saved_state: Optional[tuple] = None     # what the copy looked like when it was saved


def _state_of(path: Path) -> tuple:
    """Changes whenever a file is changed, added or removed."""
    files = sorted(p for p in path.rglob("*") if p.is_file()) if path.is_dir() else [path]
    return tuple((p.name, p.stat().st_size, p.stat().st_mtime_ns) for p in files)


def _key_check(key: bytes) -> bytes:
    return hashlib.sha256(b"face-key-check:" + key).digest()


class Workflow:
    def __init__(self, db: Database, backend: FaceBackend,
                 max_failures: int = 3, lockout_seconds: int = 300, pin: Optional[str] = None):
        self.db = db
        self.backend = backend
        self.log = Logger(db)
        self.otp = OTPService(db, self.log)
        self.max_failures = max_failures
        self.lockout_seconds = lockout_seconds
        self.pin = pin                  # typed by the user, only if they turned the PIN on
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
        self._check_lockout(uid)
        code_id, key = self._key_from_code(uid, code)
        try:
            out = (unlock_folder(locked_path, key, out_path) if is_locked_folder(locked_path)
                   else unlock_file(locked_path, key, out_path))
        except WrongKeyError:
            self._fail(uid, "wrong key for this file")
        self.db.mark_backup_code_used(code_id)
        self.log.log_unlock_ok(uid, f"{Path(locked_path).name} (backup code)")
        return out

    def _key_from_code(self, uid: int, code: str):
        """(row id, key) for an unused backup code. The caller marks it as used."""
        code = normalize_code(code)
        for row in self.db.unused_backup_codes(uid):
            try:
                return row["id"], keys.unwrap_key(keys.key_from_password(code, row["salt"]),
                                                  row["wrapped_key"], "code")
            except WrongKeyError:
                continue
        self._fail(uid, "wrong or already used backup code")

    # ---------- register the same person again, set a PIN ----------
    def replace_face(self, username: str, code: Optional[str] = None) -> None:
        """Take new pictures and forget the old stored face. The key stays the same, so
        files that are already locked still open.

        Proof that it is really you: one backup code (used up), or else your face. A face
        registered with the old model needs a clearly higher score than it used to.
        With a code the PIN is removed as well, because it may be what you forgot."""
        user = self.db.get_user(username)
        if user is None:
            raise AuthError("Unknown user")
        uid = user["id"]
        self._check_lockout(uid)
        t = self.db.get_template(uid)
        code_id = None
        if code:
            code_id, key = self._key_from_code(uid, code)
            if not hmac.compare_digest(_key_check(key), t["key_check"]):
                self._fail(uid, "this backup code belongs to an older key")
        embedding = self._live_face(uid)
        if not code:
            if self.backend.is_old(t["helper_data"]):
                key = self.backend.prove_old(self.backend.old_embedding(), t["helper_data"])
            else:
                key = self._reproduce(embedding, t)
            if key is None or not hmac.compare_digest(_key_check(key), t["key_check"]):
                self._fail(uid, "face mismatch with your old registration, use a backup code")
        helper_data, salt = self.backend.store_face(key, embedding, pin=None if code else self.pin)
        self.db.save_template(uid, helper_data, salt, t["key_check"])
        if code_id is not None:
            self.db.mark_backup_code_used(code_id)
        self.db.log_event("FACE_REPLACED", uid, "backup code" if code else "face")

    def set_pin(self, username: str, new_pin: Optional[str]) -> None:
        """Ask for this PIN besides the face from now on. None turns it off."""
        uid, key, embedding = self._authenticate_with_face(username)
        helper_data, salt = self.backend.store_face(key, embedding, pin=new_pin)
        self.db.save_template(uid, helper_data, salt, _key_check(key))
        self.db.log_event("PIN_ON" if new_pin else "PIN_OFF", uid, "")

    # ---------- face-only authentication ----------
    def _fail(self, user_id: int, reason: str):
        self.log.log_unlock_fail(user_id, reason)
        raise AuthError(reason)

    def _check_lockout(self, uid: int):
        if self.log.count_failures_since(uid, self.lockout_seconds) >= self.max_failures:
            self.db.log_event("LOCKED_OUT", uid, "too many failed attempts")
            raise LockedOutError("Too many failed attempts, try again later")

    def _live_face(self, uid: int):
        if not self.backend.liveness_check():
            self.log.log_liveness_fail(uid, "automatic liveness")
            self._fail(uid, "liveness failed")
        return self.backend.get_embedding()

    def _reproduce(self, embedding, template):
        extra = {"pin": self.pin} if self.pin else {}
        return self.backend.reproduce_key(embedding, template["helper_data"], template["salt"], **extra)

    def _authenticate(self, username: str) -> Tuple[int, bytes]:
        return self._authenticate_with_face(username)[:2]

    def _authenticate_with_face(self, username: str):
        user = self.db.get_user(username)
        if user is None:
            self.log.log_unlock_fail(None, f"unknown user: {username}")
            raise AuthError("Unknown user")
        uid = user["id"]
        self._check_lockout(uid)
        t = self.db.get_template(uid)
        if self.backend.is_old(t["helper_data"]):
            raise OldFaceError("Register your face again first: Settings, Register again")
        embedding = self._live_face(uid)
        key = self._reproduce(embedding, t)
        if key is None or not hmac.compare_digest(_key_check(key), t["key_check"]):
            self._fail(uid, "face mismatch or wrong PIN" if self.pin else "face mismatch")
        return uid, key, embedding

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
        item = OpenedItem(uid, locked_path, opened, work_dir, key)
        self._note_saved(item, _state_of(opened))
        return item

    def close_opened(self, item: OpenedItem, save: bool = True) -> None:
        """Lock the private copy again (saving any changes) and delete it.
        Raises PermissionError if the file is still open in another program."""
        if save and not item.saved:
            # Windows refuses to move a file or folder while it is in use, so this finds out
            # BEFORE something is deleted. (Deleting first could remove half of an
            # opened folder, and the next try would then lock the half that was left.)
            first_dir = item.work_dir
            self._move(item, first_dir.with_name(first_dir.name + "_closing"))
            try:
                self._save(item)
                item.saved = True
            except BaseException:
                if not item.saved:                           # still open, nothing is lost
                    self._move(item, first_dir)
                raise
        shutil.rmtree(item.work_dir)                         # fails if still in use
        self._marker(item.work_dir).unlink(missing_ok=True)
        self.db.log_event("CLOSE", item.user_id, item.locked_path.name)

    # A program such as Windows Photos may hold the file long after its window was closed.
    # Then the changes are locked in right away, and the copy is deleted as soon as the
    # program lets go (or when FaceLock starts the next time).
    def save_while_held(self, item: OpenedItem) -> None:
        state = _state_of(item.opened_path)
        if state != item.saved_state:
            self._save(item)
            self._note_saved(item, state)

    def finish_held(self, item: OpenedItem) -> None:
        """Delete the copy left by save_while_held(). Raises OSError if still in use."""
        if not item.saved and item.opened_path.exists():
            if _state_of(item.opened_path) != item.saved_state:
                return self.close_opened(item)           # changed after all: save it again
            # nothing may be deleted before all of it is free, see close_opened()
            self._move(item, item.work_dir.with_name(item.work_dir.name + "_closing"))
            item.saved = True
        self.close_opened(item, save=False)

    # Beside every opened copy lies a small note "<folder>.saved": which FaceLock opened it
    # and what the copy looked like when it was last the same as the .locked file.
    @staticmethod
    def _marker(work_dir: Path) -> Path:
        return work_dir.with_name(work_dir.name.removesuffix("_closing") + ".saved")

    def _note_saved(self, item: OpenedItem, state: tuple) -> None:
        item.saved_state = state
        self._marker(item.work_dir).write_text(
            repr((os.getpid(), item.opened_path.name, state)), encoding="utf-8")

    @staticmethod
    def clean_leftovers() -> list:
        """At the start: delete copies left behind because FaceLock was stopped or a program
        still held them. Copies with changes that are not in the .locked file are kept, and
        their folders are returned."""
        kept = []
        for work_dir in ([p for p in OPEN_DIR.iterdir() if p.is_dir()] if OPEN_DIR.exists() else []):
            marker = Workflow._marker(work_dir)
            try:
                pid, name, state = ast.literal_eval(marker.read_text(encoding="utf-8"))
                if facelock_runs(pid):
                    continue                             # open in another FaceLock window
                if (work_dir / name).exists() and _state_of(work_dir / name) != state:
                    kept.append(work_dir)
                    continue
                free = work_dir.with_name(uuid.uuid4().hex[:12] + "_closing")
                os.rename(work_dir, free)                # refused while any of it is in use
                marker.unlink()
                shutil.rmtree(free)
            except (OSError, ValueError, SyntaxError):
                kept.append(work_dir)
        return kept

    @staticmethod
    def _save(item: OpenedItem) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            if item.opened_path.is_dir():
                new_locked = lock_folder(item.opened_path, item.key, tmp)
            else:
                new_locked, _ = lock_file(item.opened_path, item.key, tmp)
            # not os.replace(): the locked file may be on another drive (D: and E:)
            write_safely(item.locked_path, new_locked.read_bytes())

    @staticmethod
    def _move(item: OpenedItem, new_dir: Path) -> None:
        new_dir.mkdir(exist_ok=True)
        new_path = new_dir / item.opened_path.name
        try:
            os.rename(item.opened_path, new_path)
        except OSError:
            shutil.rmtree(new_dir, ignore_errors=True)       # only the empty new folder
            raise
        # The old folder has only temporary files of Word and the like. If a program is
        # still "in" it, an empty folder may stay behind, which does no harm.
        shutil.rmtree(item.work_dir, ignore_errors=True)
        item.work_dir, item.opened_path = new_dir, new_path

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
