"""
vault.py

The glue that joins every part of the project. The UI (Member 2's screens)
and main.py only ever talk to the Vault; the Vault talks to:

    core/keys.py, core/recovery.py   - master key and its wrapped copies
    locker/folder_lock.py            - encrypting the folder on disk
    auth/controller.py               - liveness -> face -> key, lockout
    a store                          - storage/json_store.py now,
                                       Member 2's storage/db.py later
    a face module                    - auth/stubs.StubFaceModule now,
                                       Member 3's face/fuzzy.py later
    a liveness check                 - stub now, Member 4's run_challenge later

What is saved per folder (the "record"); bytes are saved as base64 text:
    folder_path       the real folder, e.g. C:\\Users\\me\\Notes
    face_helper       Member 3's helper data (not secret on its own)
    wrapped_face      master key wrapped with the face key
    wrapped_password  master key wrapped with the password (optional)
    wrapped_recovery  master key wrapped with the recovery code
    temp_passkey      {"wrapped", "expires_at"} or None
The master key itself is NEVER saved. While the app is open, it is kept
in memory for folders the user has unlocked, so they can be locked again
without scanning the face a second time. close() forgets them.

Whether a folder is locked is read from the disk (does "<folder>.locked"
exist?), not from the record, so a crash can never leave the two out of
step.
"""

import base64
import os
import time
from dataclasses import dataclass
from typing import Callable, Optional

from auth.controller import AuthController, UnlockResult
from core.keys import generate_master_key, wrap_key, wrap_key_with_password
from core.recovery import generate_recovery_code, wrap_with_recovery_code, create_temp_passkey
from locker.folder_lock import lock_folder, unlock_folder, locked_path_for, LockerError
from storage.json_store import JsonStore

METHODS = ("face", "password", "recovery_code", "temp_passkey")


class VaultError(Exception):
    """A request the vault cannot do. The message is safe to show the user."""
    pass


@dataclass
class SetupResult:
    recovery_code: str      # SHOW THIS ONCE, then forget it
    locked_path: str


@dataclass
class VaultUnlockResult:
    success: bool
    reason: str
    method: str
    retry_after: float = 0.0
    folder_path: Optional[str] = None
    new_recovery_code: Optional[str] = None   # set after a recovery-code unlock


def _b64(data: Optional[bytes]) -> Optional[str]:
    return None if data is None else base64.b64encode(data).decode("ascii")


def _unb64(text: Optional[str]) -> Optional[bytes]:
    return None if text is None else base64.b64decode(text)


def folder_id_for(folder_path: str) -> str:
    """One stable name per folder, however the path was typed."""
    return os.path.normcase(os.path.abspath(os.path.normpath(folder_path)))


class Vault:

    def __init__(self,
                 store=None,
                 face_module=None,
                 liveness_check: Callable[[], bool] = None,
                 capture_frames: Callable[[], list] = None,
                 on_attempt: Callable[[str, str, bool, str], None] = None,
                 clock: Callable[[], float] = time.time):
        """
        store           object with save_record / load_record / delete_record /
                        counter_store (see storage/json_store.py)
        face_module     object with enrol(frames) and reproduce(frames, helper)
                        or None to run without face unlock
        liveness_check  function -> True/False (Member 4's run_challenge)
        capture_frames  function -> list of camera frames
        on_attempt      optional logger: on_attempt(folder_id, method, success, reason)
                        (hook for Member 2's storage/logs.py)
        """
        self.store = store if store is not None else JsonStore()
        self.face = face_module
        self.liveness_check = liveness_check or (lambda: True)
        self.capture_frames = capture_frames or (lambda: [])
        self.on_attempt = on_attempt
        self.clock = clock
        self._open_keys = {}           # folder_id -> master key, memory only

    # ---- helpers -------------------------------------------------------

    def _record(self, folder_path: str):
        fid = folder_id_for(folder_path)
        record = self.store.load_record(fid)
        if record is None:
            raise VaultError(f"'{folder_path}' is not protected by Secure Locker")
        return fid, record

    def _key_for(self, fid: str) -> bytes:
        key = self._open_keys.get(fid)
        if key is None:
            raise VaultError("unlock (or authenticate) this folder first")
        return key

    def _controller(self, fid: str, record: dict) -> AuthController:
        helper = _unb64(record.get("face_helper"))

        def face_check():
            if self.face is None or helper is None:
                return None
            return self.face.reproduce(self.capture_frames(), helper)

        return AuthController(self.liveness_check, face_check,
                              counters=self.store.counter_store(fid), clock=self.clock)

    def _log(self, fid, method, success, reason):
        if self.on_attempt:
            try:
                self.on_attempt(fid, method, success, reason)
            except Exception:
                pass                  # a broken logger must never block unlocking

    # ---- status --------------------------------------------------------

    def is_protected(self, folder_path: str) -> bool:
        return self.store.load_record(folder_id_for(folder_path)) is not None

    def status(self, folder_path: str) -> str:
        """'not protected', 'locked', 'unlocked', 'interrupted' or 'missing'."""
        fid = folder_id_for(folder_path)
        record = self.store.load_record(fid)
        if record is None:
            return "not protected"
        folder = record["folder_path"]
        has_folder = os.path.isdir(folder)
        has_locked = os.path.isfile(locked_path_for(folder))
        if has_locked and not has_folder:
            return "locked"
        if has_folder and not has_locked:
            return "unlocked"
        if has_folder and has_locked:
            return "interrupted"        # a lock crashed before deleting; lock() again finishes it
        return "missing"

    def methods_available(self, folder_path: str) -> list:
        _, record = self._record(folder_path)
        out = []
        if record.get("wrapped_face") and self.face is not None:
            out.append("face")
        if record.get("wrapped_password"):
            out.append("password")
        if record.get("wrapped_recovery"):
            out.append("recovery_code")
        tp = record.get("temp_passkey")
        if tp and tp.get("expires_at", 0) > self.clock():
            out.append("temp_passkey")
        return out

    # ---- set up --------------------------------------------------------

    def setup(self, folder_path: str, password: Optional[str] = None,
              use_face: bool = True) -> SetupResult:
        """
        Protect a folder for the first time and lock it. Returns the recovery
        code: the UI must show it once and tell the user to write it down.
        """
        folder_path = os.path.abspath(os.path.normpath(folder_path))
        fid = folder_id_for(folder_path)
        if self.store.load_record(fid) is not None:
            raise VaultError("this folder is already protected")
        if not os.path.isdir(folder_path):
            raise VaultError(f"folder not found: {folder_path}")
        if os.path.exists(locked_path_for(folder_path)):
            raise VaultError("a .locked file with this name already exists")
        if use_face and self.face is None:
            raise VaultError("no face module available; use a password instead")
        if not use_face and not password:
            raise VaultError("choose at least a face or a password")

        master = generate_master_key()
        code = generate_recovery_code()
        record = {
            "folder_path": folder_path,
            "face_helper": None,
            "wrapped_face": None,
            "wrapped_password": None,
            "wrapped_recovery": _b64(wrap_with_recovery_code(master, code)),
            "temp_passkey": None,
            "created_at": int(self.clock()),
        }
        if use_face:
            helper, face_key = self.face.enrol(self.capture_frames())
            if not face_key:
                raise VaultError("face enrolment failed; please try again")
            record["face_helper"] = _b64(helper)
            record["wrapped_face"] = _b64(wrap_key(master, face_key))
        if password:
            record["wrapped_password"] = _b64(wrap_key_with_password(master, password))

        # Save the record BEFORE locking: if the lock fails, the folder is
        # still there and the record is enough to lock it again later.
        self.store.save_record(fid, record)
        self._open_keys[fid] = master
        locked = lock_folder(folder_path, master)
        return SetupResult(recovery_code=code, locked_path=locked)

    # ---- authenticate / unlock / lock ------------------------------------

    def authenticate(self, folder_path: str, method: str, secret: str = None) -> VaultUnlockResult:
        """
        Prove who you are and get the master key into memory, WITHOUT
        touching the files. unlock() and lock() use this.
        `secret` is the password / recovery code / passkey (not for face).
        """
        if method not in METHODS:
            raise VaultError(f"unknown unlock method: {method}")
        fid, record = self._record(folder_path)
        c = self._controller(fid, record)

        if method == "face":
            if self.face is None:
                result = UnlockResult(False, "face unlock is not available", method)
            else:
                result = c.unlock_with_face(_unb64(record.get("wrapped_face")))
        elif method == "password":
            result = c.unlock_with_password(_unb64(record.get("wrapped_password")), secret or "")
        elif method == "recovery_code":
            result = c.unlock_with_recovery_code(_unb64(record.get("wrapped_recovery")), secret or "")
        else:
            result = c.unlock_with_temp_passkey(record.get("temp_passkey"), secret or "")

        self._log(fid, method, result.success, result.reason)
        out = VaultUnlockResult(result.success, result.reason, method,
                                retry_after=result.retry_after,
                                folder_path=record["folder_path"])
        if not result.success:
            return out

        self._open_keys[fid] = result.master_key

        # One-time secrets: a used passkey is deleted, a used recovery code
        # is replaced (it may have been seen while being typed).
        if method == "temp_passkey":
            record["temp_passkey"] = None
            self.store.save_record(fid, record)
        elif method == "recovery_code":
            new_code = generate_recovery_code()
            record["wrapped_recovery"] = _b64(wrap_with_recovery_code(result.master_key, new_code))
            self.store.save_record(fid, record)
            out.new_recovery_code = new_code
        return out

    def unlock(self, folder_path: str, method: str, secret: str = None) -> VaultUnlockResult:
        """Authenticate, then decrypt the folder back onto the disk."""
        result = self.authenticate(folder_path, method, secret)
        if not result.success:
            return result
        fid = folder_id_for(folder_path)
        if self.status(folder_path) == "locked":
            try:
                unlock_folder(locked_path_for(result.folder_path), self._open_keys[fid])
            except LockerError as e:
                raise VaultError(str(e)) from None
        return result

    def lock(self, folder_path: str) -> str:
        """Lock an unlocked folder again. Needs the key in memory: unlock or
        authenticate first in this session."""
        fid, record = self._record(folder_path)
        state = self.status(folder_path)
        if state == "locked":
            return locked_path_for(record["folder_path"])
        if state == "missing":
            raise VaultError("neither the folder nor its .locked file was found")
        key = self._key_for(fid)
        try:
            return lock_folder(record["folder_path"], key)
        except LockerError as e:
            raise VaultError(str(e)) from None

    # ---- changes that need the folder to be open --------------------------

    def change_password(self, folder_path: str, new_password: Optional[str]) -> None:
        """Set, change, or (with None) remove the password."""
        fid, record = self._record(folder_path)
        key = self._key_for(fid)
        if not new_password and not record.get("wrapped_face"):
            raise VaultError("cannot remove the password: there would be no normal way in")
        record["wrapped_password"] = _b64(wrap_key_with_password(key, new_password)) if new_password else None
        self.store.save_record(fid, record)

    def reenrol_face(self, folder_path: str) -> None:
        """Scan the face again (e.g. after an injury has healed)."""
        if self.face is None:
            raise VaultError("no face module available")
        fid, record = self._record(folder_path)
        key = self._key_for(fid)
        helper, face_key = self.face.enrol(self.capture_frames())
        if not face_key:
            raise VaultError("face enrolment failed; please try again")
        record["face_helper"] = _b64(helper)
        record["wrapped_face"] = _b64(wrap_key(key, face_key))
        self.store.save_record(fid, record)

    def make_temp_passkey(self, folder_path: str, valid_for_seconds: int = 7 * 24 * 3600) -> str:
        """For injury cases. Returns the passkey to show the user. It works
        once, until it expires. Making a new one replaces the old one."""
        fid, record = self._record(folder_path)
        key = self._key_for(fid)
        passkey, tp_record = create_temp_passkey(key, valid_for_seconds, now=self.clock())
        record["temp_passkey"] = tp_record
        self.store.save_record(fid, record)
        return passkey

    def remove_protection(self, folder_path: str) -> None:
        """Stop protecting a folder. It must be unlocked first so no data
        is left encrypted with a key that is about to be forgotten."""
        fid, _ = self._record(folder_path)
        if self.status(folder_path) != "unlocked":
            raise VaultError("unlock the folder before removing protection")
        self._key_for(fid)                     # must have proved who you are
        self.store.delete_record(fid)
        self._open_keys.pop(fid, None)

    def close(self) -> None:
        """Forget every master key held in memory (call when the app exits)."""
        self._open_keys.clear()
