"""Event logging helpers built on Database.log_event / get_logs.

Other modules call these named functions instead of passing raw event
strings, so event names stay consistent across the project.
"""
from datetime import datetime
from typing import Optional

from storage.db import Database
import time
# Event names (single source of truth)
REGISTER = "REGISTER"
LOCK_FILE = "LOCK_FILE"
UNLOCK_OK = "UNLOCK_OK"
UNLOCK_FAIL = "UNLOCK_FAIL"
LIVENESS_FAIL = "LIVENESS_FAIL"
OTP_OK = "OTP_OK"
OTP_FAIL = "OTP_FAIL"


class Logger:

    def count_failures_since(self, user_id: int, seconds: int) -> int:
        """Failed unlocks in the last `seconds` seconds (for lockout)."""
        cutoff = time.time() - seconds
        row = self.db._conn.execute(
            "SELECT COUNT(*) AS n FROM audit_log "
            "WHERE user_id = ? AND event = ? AND ts >= ?",
            (user_id, UNLOCK_FAIL, cutoff),
        ).fetchone()
        return row["n"]

    def __init__(self, db: Database):
        self.db = db

    # ---------- writers ----------
    def log_register(self, user_id: int, detail: Optional[str] = None):
        self.db.log_event(REGISTER, user_id, detail)

    def log_lock_file(self, user_id: int, filename: str):
        self.db.log_event(LOCK_FILE, user_id, filename)

    def log_unlock_ok(self, user_id: int, filename: Optional[str] = None):
        self.db.log_event(UNLOCK_OK, user_id, filename)

    def log_unlock_fail(self, user_id: Optional[int], reason: str):
        self.db.log_event(UNLOCK_FAIL, user_id, reason)

    def log_liveness_fail(self, user_id: Optional[int], challenge: str):
        self.db.log_event(LIVENESS_FAIL, user_id, challenge)

    def log_otp(self, user_id: int, ok: bool, kind: str = "TOTP"):
        self.db.log_event(OTP_OK if ok else OTP_FAIL, user_id, kind)

    # ---------- readers ----------
    def recent(self, limit: int = 50):
        """Return recent logs as plain dicts, newest first (for the UI)."""
        rows = self.db.get_logs(limit)
        out = []
        for r in rows:
            item = {
                "time": datetime.fromtimestamp(r["ts"]).strftime("%Y-%m-%d %H:%M:%S"),
                "user_id": r["user_id"],
                "event": r["event"],
                "detail": r["detail"] or "",
            }
            if "username" in r.keys():
                item["username"] = r["username"]
            out.append(item)
        return out
    def count_failures(self, user_id: int) -> int:
        """Number of failed unlock attempts for a user (useful for lockout logic)."""
        row = self.db._conn.execute(
            "SELECT COUNT(*) AS n FROM audit_log WHERE user_id = ? AND event = ?",
            (user_id, UNLOCK_FAIL),
        ).fetchone()
        return row["n"]

    def log_attempt(self, folder_id: str, method: str, success: bool, reason: str = ""):
        """Hook for vault.py: Vault(on_attempt=logger.log_attempt)."""
        event = "ATTEMPT_OK" if success else "ATTEMPT_FAIL"
        detail = f"{method}: {reason or 'ok'} [folder {str(folder_id)[:8]}]"
        self.db.log_event(event, None, detail)