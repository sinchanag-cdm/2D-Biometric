"""Event logging helpers built on Database.log_event / get_logs.

Other modules call these named functions instead of passing raw event
strings, so event names stay consistent across the project.
"""
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

from storage.db import Database

# Event names (single source of truth)
REGISTER = "REGISTER"
REGISTER_FAIL = "REGISTER_FAIL"
REENROL = "REENROL"
AUTH_START = "AUTH_START"
AUTH_OK = "AUTH_OK"
AUTH_FAIL = "AUTH_FAIL"
FACE_NOT_DETECTED = "FACE_NOT_DETECTED"
LIVENESS_OK = "LIVENESS_OK"
LIVENESS_FAIL = "LIVENESS_FAIL"
LOCK_REQUEST = "LOCK_REQUEST"
LOCK_FILE = "LOCK_FILE"
LOCK_FAIL = "LOCK_FAIL"
UNLOCK_REQUEST = "UNLOCK_REQUEST"
UNLOCK_OK = "UNLOCK_OK"
UNLOCK_DENIED = "UNLOCK_DENIED"
UNLOCK_FAIL = "UNLOCK_FAIL"
LOCKED_OUT = "LOCKED_OUT"
OTP_OK = "OTP_OK"
OTP_FAIL = "OTP_FAIL"
APP_ERROR = "APP_ERROR"
ADMIN_ACCESS_OK = "ADMIN_ACCESS_OK"
ADMIN_ACCESS_FAIL = "ADMIN_ACCESS_FAIL"
USER_DELETED = "USER_DELETED"

ADMIN_PIN_ENV = "FACEVAULT_ADMIN_PIN"
_PROJECT_ROOT = Path(__file__).resolve().parent.parent

# Process-wide thread-safe wrong-PIN counter & lockout state (keyed per database)
_PIN_STATE_LOCK = threading.Lock()
_PIN_FAIL_STATE: Dict[str, Dict] = {}


class AdminAccessError(PermissionError):
    """Raised when an operation requires valid administrator authorization."""


class AdminConfigError(AdminAccessError):
    """Raised when FACEVAULT_ADMIN_PIN is missing or empty."""


class AdminAuthError(AdminAccessError):
    """Raised when the supplied administrator PIN or session token is invalid."""


def _read_env_file(env_path: Path, key: str) -> str:
    try:
        lines = env_path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return ""
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        if k.strip() == key:
            val = v.strip()
            if len(val) >= 2 and ((val[0] == val[-1] == '"') or (val[0] == val[-1] == "'")):
                val = val[1:-1]
            return val.strip()
    return ""


def get_configured_admin_pin() -> str:
    """Read FACEVAULT_ADMIN_PIN from environment or local .env. Never uses a default."""
    pin = os.environ.get(ADMIN_PIN_ENV, "").strip()
    if pin:
        return pin
    for candidate in (Path(".env"), _PROJECT_ROOT / ".env"):
        pin = _read_env_file(candidate, ADMIN_PIN_ENV)
        if pin:
            return pin
    raise AdminConfigError(
        "Administrator PIN is not configured. Set FACEVAULT_ADMIN_PIN in your local .env file or environment."
    )


def _safe_json(meta: Optional[Dict]) -> Optional[str]:
    if not meta:
        return None
    blocked = {"password", "pin", "otp", "secret", "key", "master_key", "embedding", "helper_data", "frame", "image"}
    clean = {str(k): v for k, v in meta.items() if str(k).lower() not in blocked}
    return json.dumps(clean, default=str) if clean else None


def _format_rows(rows) -> List[Dict]:
    out = []
    for r in rows:
        keys = r.keys() if hasattr(r, "keys") else ()
        item = {
            "id": r["id"] if "id" in keys else None,
            "time": datetime.fromtimestamp(r["ts"]).strftime("%Y-%m-%d %H:%M:%S"),
            "ts": r["ts"],
            "user_id": r["user_id"],
            "event": r["event"],
            "detail": (r["detail"] or "").strip(),
            "status": (r["status"] if "status" in keys and r["status"] else "Success"),
        }
        if "username" in keys:
            item["username"] = r["username"]
        if "detail_json" in keys and r["detail_json"]:
            item["detail_json"] = r["detail_json"]
        out.append(item)
    return out


class Logger:

    def __init__(self, db: Database, admin_ttl_seconds: int = 1800,
                 max_pin_failures: int = 5, pin_lockout_seconds: int = 60):
        self.db = db
        self._admin_ttl = admin_ttl_seconds
        self._max_pin_failures = max_pin_failures
        self._pin_lockout_seconds = pin_lockout_seconds
        self._token_lock = threading.Lock()
        self._admin_tokens: Dict[str, Dict] = {}
        db_path = getattr(db, "path", ":memory:")
        self._pin_scope_key = f"mem:{id(db)}" if db_path == ":memory:" else os.path.abspath(str(db_path))

    def count_failures_since(self, user_id: int, seconds: int, *, now: Optional[float] = None) -> int:
        """Failed auth/lock/unlock attempts in the last `seconds` seconds (for lockout)."""
        ref = time.time() if now is None else float(now)
        cutoff = ref - seconds
        row = self.db._conn.execute(
            "SELECT COUNT(*) AS n FROM audit_log "
            "WHERE user_id = ? AND event IN (?, ?) AND ts >= ?",
            (user_id, UNLOCK_FAIL, LOCK_FAIL, cutoff),
        ).fetchone()
        return row["n"]

    def tries_left(self, user_id: Optional[int], events, tries: int, wait: int, *,
                   now: Optional[float] = None):
        """(tries left, seconds until the next try). After `tries` failures in a row, `wait` seconds.

        Then there are `tries` new ones. A check that went well starts the count again, and so
        do 15 quiet minutes. user_id None: registrations, which have no account yet."""
        ref = time.time() if now is None else float(now)
        marks = ", ".join("?" * len(events))
        good = "'AUTH_OK', 'REGISTER'" + (", 'REENROL'" if user_id is not None else "")
        who = "username IS NOT NULL" if user_id is None else "user_id = ?"
        args = [] if user_id is None else [user_id]
        fails = "user_id IS NULL" if user_id is None else "user_id = ?"
        with self.db._lock:
            rows = self.db._conn.execute(
                f"SELECT ts FROM audit_log WHERE {fails} AND event IN ({marks}) AND ts >= ? AND id > "
                f"(SELECT COALESCE(MAX(id), 0) FROM audit_log WHERE {who} AND status = 'Success' "
                f"AND event IN ({good})) ORDER BY id",
                [*args, *events, ref - 900, *args]).fetchall()
        count, until = 0, 0.0
        for row in rows:
            if count == tries:
                count = 0
            count += 1
            if count == tries:
                until = row["ts"] + wait
        if count < tries:
            return tries - count, 0.0
        return (0, until - ref) if until > ref else (tries, 0.0)

    def count_events_since(self, event: str, user_id: int, seconds: int, *, now: Optional[float] = None) -> int:
        ref = time.time() if now is None else float(now)
        with self.db._lock:
            return self.db._conn.execute(
                "SELECT COUNT(*) AS n FROM audit_log WHERE user_id = ? AND event = ? AND ts >= ?",
                (user_id, event, ref - seconds),
            ).fetchone()["n"]

    # ---------- writers ----------
    def log_register(self, user_id: Optional[int], detail: Optional[str] = None,
                     *, ok: bool = True, username: Optional[str] = None):
        self.db.log_event(
            REGISTER if ok else REGISTER_FAIL,
            user_id,
            detail,
            username=username,
            status="Success" if ok else "Failed",
        )

    def log_reenrol(self, user_id: Optional[int], detail: Optional[str] = None,
                    *, ok: bool = True, username: Optional[str] = None):
        self.db.log_event(
            REENROL,
            user_id,
            detail,
            username=username,
            status="Success" if ok else "Failed",
        )

    def log_auth_start(self, user_id: Optional[int], detail: str = "face authentication",
                       *, username: Optional[str] = None):
        self.db.log_event(AUTH_START, user_id, detail, username=username, status="Success")

    def log_auth_ok(self, user_id: Optional[int], detail: str = "face verified",
                    *, username: Optional[str] = None):
        self.db.log_event(AUTH_OK, user_id, detail, username=username, status="Success")

    def log_auth_fail(self, user_id: Optional[int], reason: str,
                      *, username: Optional[str] = None):
        self.db.log_event(AUTH_FAIL, user_id, reason, username=username, status="Failed")

    def log_face_not_detected(self, user_id: Optional[int], reason: str = "no clear face detected",
                              *, username: Optional[str] = None):
        self.db.log_event(FACE_NOT_DETECTED, user_id, reason, username=username, status="Failed")

    def log_liveness_ok(self, user_id: Optional[int], detail: str = "liveness passed",
                        *, username: Optional[str] = None):
        self.db.log_event(LIVENESS_OK, user_id, detail, username=username, status="Success")

    def log_liveness_fail(self, user_id: Optional[int], challenge: str,
                          *, username: Optional[str] = None, ts: Optional[float] = None):
        self.db.log_event(LIVENESS_FAIL, user_id, challenge, username=username, status="Failed", ts=ts)

    def log_lock_request(self, user_id: Optional[int], filename: str,
                         *, username: Optional[str] = None):
        self.db.log_event(LOCK_REQUEST, user_id, filename, username=username, status="Success")

    def log_lock_file(self, user_id: Optional[int], filename: str,
                      *, username: Optional[str] = None):
        self.db.log_event(LOCK_FILE, user_id, filename, username=username, status="Success")

    def log_lock_fail(self, user_id: Optional[int], reason: str,
                      *, username: Optional[str] = None, ts: Optional[float] = None):
        self.db.log_event(LOCK_FAIL, user_id, reason, username=username, status="Failed", ts=ts)

    def log_unlock_request(self, user_id: Optional[int], filename: str,
                           *, username: Optional[str] = None):
        self.db.log_event(UNLOCK_REQUEST, user_id, filename, username=username, status="Success")

    def log_unlock_ok(self, user_id: Optional[int], filename: Optional[str] = None,
                      *, username: Optional[str] = None):
        self.db.log_event(UNLOCK_OK, user_id, filename, username=username, status="Success")

    def log_unlock_denied(self, user_id: Optional[int], reason: str,
                          *, username: Optional[str] = None):
        self.db.log_event(UNLOCK_DENIED, user_id, reason, username=username, status="Failed")

    def log_unlock_fail(self, user_id: Optional[int], reason: str,
                        *, username: Optional[str] = None, ts: Optional[float] = None):
        self.db.log_event(UNLOCK_FAIL, user_id, reason, username=username, status="Failed", ts=ts)

    def log_otp(self, user_id: int, ok: bool, kind: str = "TOTP"):
        self.db.log_event(
            OTP_OK if ok else OTP_FAIL,
            user_id,
            kind,
            status="Success" if ok else "Failed",
        )

    def log_app_error(self, user_id: Optional[int], detail: str,
                      *, username: Optional[str] = None, meta: Optional[Dict] = None):
        self.db.log_event(
            APP_ERROR,
            user_id,
            detail,
            username=username,
            status="Failed",
            detail_json=_safe_json(meta),
        )

    def log_user_deleted(self, username: str, detail: str = "deleted by admin") -> None:
        self.db.log_event(USER_DELETED, None, detail, username=username, status="Success")

    # ---------- admin access control ----------
    def verify_admin_pin(self, pin: str, *, session_id: Optional[str] = None) -> str:
        """Verify administrator PIN against FACEVAULT_ADMIN_PIN and issue an in-memory session token."""
        expected = get_configured_admin_pin()
        entered = (pin or "").strip()
        exp_digest = hashlib.sha256(expected.encode("utf-8")).digest()
        got_digest = hashlib.sha256(entered.encode("utf-8")).digest()
        pin_ok = bool(entered) and hmac.compare_digest(got_digest, exp_digest)

        with _PIN_STATE_LOCK:
            now = time.monotonic()
            cur = _PIN_FAIL_STATE.setdefault(self._pin_scope_key, {"count": 0, "locked_until": 0.0})
            if cur["locked_until"] > now:
                wait_s = max(1, int(cur["locked_until"] - now) + 1)
                self.db.log_event(ADMIN_ACCESS_FAIL, None, "admin PIN locked out", status="Failed")
                raise AdminAuthError(f"Too many incorrect administrator PIN attempts. Try again in {wait_s}s.")

            if cur["locked_until"] and cur["locked_until"] <= now:
                cur["count"] = 0
                cur["locked_until"] = 0.0

            if not pin_ok:
                cur["count"] += 1
                if cur["count"] >= self._max_pin_failures:
                    cur["locked_until"] = now + self._pin_lockout_seconds
                    cur["count"] = 0
                    self.db.log_event(ADMIN_ACCESS_FAIL, None, "admin PIN locked out", status="Failed")
                    raise AdminAuthError(
                        f"Too many incorrect administrator PIN attempts. Try again in {self._pin_lockout_seconds}s."
                    )
                self.db.log_event(ADMIN_ACCESS_FAIL, None, "invalid admin PIN", status="Failed")
                raise AdminAuthError("Invalid administrator PIN.")

            cur["count"] = 0
            cur["locked_until"] = 0.0

        token = secrets.token_urlsafe(32)
        with self._token_lock:
            self._admin_tokens[token] = {
                "exp": time.monotonic() + self._admin_ttl,
                "session_id": session_id,
            }
        self.db.log_event(ADMIN_ACCESS_OK, None, "admin logs access granted", status="Success")
        return token

    def is_admin_token_valid(self, token: Optional[str], *, session_id: Optional[str] = None) -> bool:
        if not token:
            return False
        try:
            get_configured_admin_pin()
        except AdminConfigError:
            return False
        with self._token_lock:
            entry = self._admin_tokens.get(token)
            if not isinstance(entry, dict):
                return False
            if entry.get("session_id") is not None and entry.get("session_id") != session_id:
                return False
            if time.monotonic() > entry["exp"]:
                self._admin_tokens.pop(token, None)
                return False
            return True

    def require_admin_token(self, token: Optional[str], *, session_id: Optional[str] = None) -> None:
        """Enforce admin authorization on every protected backend call and refresh idle timeout."""
        get_configured_admin_pin()
        with self._token_lock:
            entry = self._admin_tokens.get(token) if token else None
            if (
                not isinstance(entry, dict)
                or (entry.get("session_id") is not None and entry.get("session_id") != session_id)
                or time.monotonic() > entry["exp"]
            ):
                if token and isinstance(entry, dict) and time.monotonic() > entry["exp"]:
                    self._admin_tokens.pop(token, None)
                raise AdminAuthError("Administrator PIN verification is required to access all users' logs.")
            entry["exp"] = time.monotonic() + self._admin_ttl

    def revoke_admin_token(self, token: Optional[str], *, session_id: Optional[str] = None) -> None:
        if not token:
            return
        with self._token_lock:
            entry = self._admin_tokens.get(token)
            if isinstance(entry, dict) and entry.get("session_id") not in (None, session_id):
                return
            self._admin_tokens.pop(token, None)

    # ---------- readers ----------
    def recent(self, limit: int = 50):
        """Return recent logs as plain dicts, newest first (backwards-compatible)."""
        return _format_rows(self.db.get_logs(limit))

    def query_logs(
        self,
        *,
        viewer_user_id: Optional[int] = None,
        scope: str = "mine",
        admin_token: Optional[str] = None,
        session_id: Optional[str] = None,
        filter_user_id: Optional[int] = None,
        status: Optional[str] = None,
        event: Optional[str] = None,
        search: Optional[str] = None,
        since_ts: Optional[float] = None,
        limit: int = 500,
    ) -> List[Dict]:
        """Query audit logs with backend-enforced per-user or admin-only all-users scope."""
        if scope == "all":
            self.require_admin_token(admin_token, session_id=session_id)
            target_uid = filter_user_id
        elif scope == "mine":
            if viewer_user_id is None:
                return []
            target_uid = int(viewer_user_id)
        else:
            raise ValueError(f"Unknown log scope: {scope}")

        rows = self.db.query_audit_logs(
            user_id=target_uid,
            status=status,
            event=event,
            search=search,
            since_ts=since_ts,
            limit=limit,
        )
        return _format_rows(rows)

    def get_summary(
        self,
        *,
        viewer_user_id: Optional[int] = None,
        scope: str = "mine",
        admin_token: Optional[str] = None,
        session_id: Optional[str] = None,
    ) -> Dict[str, int]:
        """Return real summary counts from SQLite, enforcing admin check for 'all' scope."""
        if scope == "all":
            self.require_admin_token(admin_token, session_id=session_id)
            return self.db.audit_summary(user_id=None)
        if scope == "mine":
            if viewer_user_id is None:
                return {"total_users": self.db.audit_summary()["total_users"],
                        "total_activities": 0, "auth_success": 0, "auth_failed": 0}
            return self.db.audit_summary(user_id=int(viewer_user_id))
        raise ValueError(f"Unknown summary scope: {scope}")

    def list_users_for_admin(self, *, admin_token: Optional[str] = None, session_id: Optional[str] = None) -> List[Dict]:
        """List registered users for the All Users filter; admin-protected."""
        self.require_admin_token(admin_token, session_id=session_id)
        return self.db.list_users()

    def count_failures(self, user_id: int) -> int:
        """Number of failed unlock attempts for a user (useful for lockout logic)."""
        row = self.db._conn.execute(
            "SELECT COUNT(*) AS n FROM audit_log WHERE user_id = ? AND event = ?",
            (user_id, UNLOCK_FAIL),
        ).fetchone()
        return row["n"]

    def log_attempt(self, folder_id: str, method: str, success: bool, reason: str = ""):
        """Hook for vault.py: Vault(on_attempt=...)."""
        event = "ATTEMPT_OK" if success else "ATTEMPT_FAIL"
        folder = Path(str(folder_id)).name or str(folder_id)[:20]
        detail = f"{method}: {reason or 'ok'} [folder {folder}]"
        self.db.log_event(event, None, detail, status="Success" if success else "Failed")


_default_logger = None


def log_attempt(folder_id, method, success, reason=""):
    """Module-level hook used by main.build_vault() (see docs/interfaces.md)."""
    global _default_logger
    if _default_logger is None and "PYTEST_CURRENT_TEST" in os.environ:
        return
    try:
        if _default_logger is None:
            _default_logger = Logger(Database())
        _default_logger.log_attempt(folder_id, method, success, reason)
    except Exception:
        pass
