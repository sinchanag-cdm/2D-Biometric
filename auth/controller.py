"""
auth/controller.py

Phase 4 of Member 1's work: the unlock controller.

Face unlock runs three gates IN THIS ORDER and stops at the first failure:
    1. liveness  - is a real person in front of the camera? (Member 4)
    2. identity  - is it the enrolled person? gives the face secret (Member 3)
    3. key       - does that secret actually open the wrapped master key?

Backup methods (password, recovery code, temporary passkey) skip the
camera and go straight to step 3.

Lockout: every failed attempt, by ANY method, counts. After MAX_FAILURES
failures in a row, all methods are refused for LOCKOUT_SECONDS; each
further lockout doubles in length (capped at one day). One success
resets the count. Counters live in a "counter store" with two methods,
load() -> (failures, locked_until) and save(failures, locked_until),
so the lockout survives restarts when a file/database store is used
(see storage/json_store.py).

The face and liveness checks are passed in as plain functions that take
no arguments, so stubs (auth/stubs.py) and the real modules are used the
same way, e.g. in Phase 5:
    liveness_check = run_challenge
    face_check     = lambda: reproduce(capture_frames(), helper_data)
"""

import time
from dataclasses import dataclass
from typing import Callable, Optional

from core.crypto import DecryptionError
from core.keys import unwrap_key, unwrap_key_with_password
from core.recovery import unwrap_with_recovery_code, unwrap_temp_passkey, PasskeyExpired

MAX_FAILURES = 5
LOCKOUT_SECONDS = 300          # 5 minutes for the first lockout
MAX_LOCKOUT_SECONDS = 24 * 3600


class Reason:
    """Why an attempt ended. The UI can show these directly."""
    OK = "ok"
    LOCKED_OUT = "too many failed attempts; try again later"
    NOT_LIVE = "liveness check failed"
    FACE_NOT_RECOGNISED = "face not recognised"
    WRONG_SECRET = "the key did not match"
    WRONG_PASSWORD = "wrong password"
    WRONG_CODE = "wrong recovery code"
    WRONG_PASSKEY = "wrong temporary passkey"
    PASSKEY_EXPIRED = "temporary passkey has expired"
    NOT_SET_UP = "this unlock method is not set up"
    DEVICE_ERROR = "camera or sensor error; please try again"


@dataclass
class UnlockResult:
    success: bool
    reason: str
    method: str
    master_key: Optional[bytes] = None
    retry_after: float = 0.0       # seconds left in a lockout, if any


class InMemoryCounterStore:
    """Counters kept in memory only (for tests). Forgotten on restart."""

    def __init__(self):
        self._failures = 0
        self._locked_until = 0.0

    def load(self):
        return self._failures, self._locked_until

    def save(self, failures, locked_until):
        self._failures = failures
        self._locked_until = locked_until


class AuthController:

    def __init__(self,
                 liveness_check: Callable[[], bool],
                 face_check: Callable[[], Optional[bytes]],
                 counters=None,
                 max_failures: int = MAX_FAILURES,
                 lockout_seconds: float = LOCKOUT_SECONDS,
                 clock: Callable[[], float] = time.time):
        self.liveness_check = liveness_check
        self.face_check = face_check
        self.counters = counters if counters is not None else InMemoryCounterStore()
        self.max_failures = max_failures
        self.lockout_seconds = lockout_seconds
        self.clock = clock

    # ---- lockout bookkeeping -------------------------------------------

    def lockout_remaining(self) -> float:
        """Seconds until attempts are allowed again (0 if not locked out)."""
        _, locked_until = self.counters.load()
        return max(0.0, locked_until - self.clock())

    def failures(self) -> int:
        return self.counters.load()[0]

    def _blocked(self, method: str) -> Optional[UnlockResult]:
        remaining = self.lockout_remaining()
        if remaining > 0:
            return UnlockResult(False, Reason.LOCKED_OUT, method, retry_after=remaining)
        return None

    def _fail(self, method: str, reason: str) -> UnlockResult:
        failures, locked_until = self.counters.load()
        failures += 1
        retry_after = 0.0
        if failures % self.max_failures == 0:
            rounds = failures // self.max_failures            # 1st, 2nd, ... lockout
            retry_after = min(self.lockout_seconds * 2 ** (rounds - 1), MAX_LOCKOUT_SECONDS)
            locked_until = self.clock() + retry_after
        self.counters.save(failures, locked_until)
        return UnlockResult(False, reason, method, retry_after=retry_after)

    def _succeed(self, method: str, master_key: bytes) -> UnlockResult:
        self.counters.save(0, 0.0)
        return UnlockResult(True, Reason.OK, method, master_key=master_key)

    # ---- unlock methods ------------------------------------------------

    def unlock_with_face(self, wrapped_face_key: Optional[bytes]) -> UnlockResult:
        method = "face"
        blocked = self._blocked(method)
        if blocked:
            return blocked
        if not wrapped_face_key:
            return UnlockResult(False, Reason.NOT_SET_UP, method)

        # 1. liveness. A crashed camera is not the user's fault: not counted.
        try:
            live = bool(self.liveness_check())
        except Exception:
            return UnlockResult(False, Reason.DEVICE_ERROR, method)
        if not live:
            return self._fail(method, Reason.NOT_LIVE)

        # 2. identity
        try:
            secret = self.face_check()
        except Exception:
            return UnlockResult(False, Reason.DEVICE_ERROR, method)
        if not secret:
            return self._fail(method, Reason.FACE_NOT_RECOGNISED)

        # 3. key
        try:
            master = unwrap_key(wrapped_face_key, secret)
        except DecryptionError:
            return self._fail(method, Reason.WRONG_SECRET)
        return self._succeed(method, master)

    def unlock_with_password(self, wrapped_password_blob: Optional[bytes], password: str) -> UnlockResult:
        return self._unlock_typed("password", wrapped_password_blob, Reason.WRONG_PASSWORD,
                                  lambda blob: unwrap_key_with_password(blob, password))

    def unlock_with_recovery_code(self, wrapped_recovery_blob: Optional[bytes], code: str) -> UnlockResult:
        return self._unlock_typed("recovery_code", wrapped_recovery_blob, Reason.WRONG_CODE,
                                  lambda blob: unwrap_with_recovery_code(blob, code))

    def unlock_with_temp_passkey(self, passkey_record: Optional[dict], passkey: str) -> UnlockResult:
        """The caller (vault) should delete the record after a success,
        so the passkey works only once."""
        method = "temp_passkey"
        blocked = self._blocked(method)
        if blocked:
            return blocked
        if not passkey_record:
            return UnlockResult(False, Reason.NOT_SET_UP, method)
        try:
            master = unwrap_temp_passkey(passkey_record, passkey, now=self.clock())
        except PasskeyExpired:
            return UnlockResult(False, Reason.PASSKEY_EXPIRED, method)
        except DecryptionError:
            return self._fail(method, Reason.WRONG_PASSKEY)
        return self._succeed(method, master)

    def _unlock_typed(self, method, blob, wrong_reason, unwrap) -> UnlockResult:
        blocked = self._blocked(method)
        if blocked:
            return blocked
        if not blob:
            return UnlockResult(False, Reason.NOT_SET_UP, method)
        try:
            master = unwrap(blob)
        except DecryptionError:
            return self._fail(method, wrong_reason)
        return self._succeed(method, master)
