"""SQLite storage layer for the face-key system.

Stores only non-secret / public material:
  - fuzzy-extractor helper data + salt + key-check hash
  - OTP secrets (HOTP/TOTP)
  - locked-file metadata
  - audit log
NEVER stores: raw face images, raw embeddings, or the derived key.
"""

import json
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Optional

DEFAULT_DB_PATH = Path("data") / "app.db"
SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    username   TEXT NOT NULL UNIQUE,
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS face_templates (
    user_id     INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    helper_data BLOB NOT NULL,   -- code-offset helper data (public)
    salt        BLOB NOT NULL,   -- for key derivation (KDF)
    key_check   BLOB NOT NULL,   -- hash of derived key, to verify reconstruction
    created_at  REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS otp_secrets (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    kind    TEXT NOT NULL CHECK (kind IN ('HOTP', 'TOTP')),
    secret  TEXT NOT NULL,
    counter INTEGER NOT NULL DEFAULT 0,   -- used by HOTP
    PRIMARY KEY (user_id, kind)
);


CREATE TABLE IF NOT EXISTS otp_secrets (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    kind    TEXT NOT NULL CHECK (kind IN ('HOTP', 'TOTP')),
    secret  TEXT NOT NULL,
    counter INTEGER NOT NULL DEFAULT 0,   -- used by HOTP
    last_step INTEGER NOT NULL DEFAULT -1, -- last accepted TOTP step (replay protection)
    PRIMARY KEY (user_id, kind)
);


CREATE TABLE IF NOT EXISTS locked_files (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id       INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    original_name TEXT NOT NULL,
    locked_path   TEXT NOT NULL,
    nonce         BLOB,
    created_at    REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_log (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    event   TEXT NOT NULL,      -- e.g. REGISTER, UNLOCK_OK, UNLOCK_FAIL
    detail  TEXT,
    ts      REAL NOT NULL
);


CREATE TABLE IF NOT EXISTS vault_records (
    folder_id   TEXT PRIMARY KEY,
    record_json TEXT NOT NULL,
    updated_at  REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS vault_counters (
    folder_id    TEXT PRIMARY KEY,
    failures     INTEGER NOT NULL DEFAULT 0,
    locked_until REAL NOT NULL DEFAULT 0
);
"""


class Database:
    def __init__(self, path=DEFAULT_DB_PATH):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.executescript(SCHEMA)

        cols = [r["name"] for r in self._conn.execute("PRAGMA table_info(otp_secrets)")]
        if "last_step" not in cols:
            self._conn.execute(
                "ALTER TABLE otp_secrets ADD COLUMN last_step INTEGER NOT NULL DEFAULT -1")
            self._conn.commit()

        self._migrate_audit_log()

    def _migrate_audit_log(self) -> None:
        """Non-destructive migration: add snapshot/status columns and backfill missing NULLs."""
        with self._tx() as c:
            cols = {r["name"] for r in c.execute("PRAGMA table_info(audit_log)")}
            if "username" not in cols:
                c.execute("ALTER TABLE audit_log ADD COLUMN username TEXT")
            if "status" not in cols:
                c.execute("ALTER TABLE audit_log ADD COLUMN status TEXT")
            if "detail_json" not in cols:
                c.execute("ALTER TABLE audit_log ADD COLUMN detail_json TEXT")

            c.execute(
                """UPDATE audit_log
                   SET username = (SELECT u.username FROM users u WHERE u.id = audit_log.user_id)
                   WHERE username IS NULL AND user_id IS NOT NULL"""
            )
            c.execute(
                """UPDATE audit_log
                   SET status = CASE
                       WHEN event IN (
                           'UNLOCK_FAIL', 'UNLOCK_DENIED', 'LIVENESS_FAIL', 'LOCKED_OUT',
                           'OTP_FAIL', 'ATTEMPT_FAIL', 'FACE_NOT_DETECTED', 'LOCK_FAIL',
                           'AUTH_FAIL', 'APP_ERROR', 'ADMIN_ACCESS_FAIL', 'REGISTER_FAIL'
                       ) THEN 'Failed'
                       ELSE 'Success'
                   END
                   WHERE status IS NULL"""
            )

    @contextmanager
    def _tx(self):
        with self._lock:
            try:
                yield self._conn
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise

    def close(self):
        self._conn.close()
    # ---------- users ----------
    def add_user(self, username: str) -> int:
        with self._tx() as c:
            cur = c.execute(
                "INSERT INTO users (username, created_at) VALUES (?, ?)",
                (username, time.time()),
            )
            return cur.lastrowid

    def get_user(self, username: str) -> Optional[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM users WHERE username = ?", (username,)
        ).fetchone()

    def delete_user(self, user_id: int) -> None:
        with self._tx() as c:
            c.execute("DELETE FROM users WHERE id = ?", (user_id,))

    # ---------- face templates (helper data only) ----------
    def save_template(self, user_id: int, helper_data: bytes,
                      salt: bytes, key_check: bytes) -> None:
        with self._tx() as c:
            c.execute(
                """INSERT OR REPLACE INTO face_templates
                   (user_id, helper_data, salt, key_check, created_at)
                   VALUES (?, ?, ?, ?, ?)""",
                (user_id, helper_data, salt, key_check, time.time()),
            )

    def get_template(self, user_id: int) -> Optional[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM face_templates WHERE user_id = ?", (user_id,)
        ).fetchone()

    def list_templates(self):
        with self._lock:
            return self._conn.execute(
                "SELECT user_id, helper_data, salt, key_check FROM face_templates ORDER BY user_id ASC"
            ).fetchall()

    # ---------- OTP secrets ----------
    def save_otp_secret(self, user_id: int, kind: str, secret: str) -> None:
        with self._tx() as c:
            c.execute(
                """INSERT OR REPLACE INTO otp_secrets (user_id, kind, secret, counter)
                   VALUES (?, ?, ?, 0)""",
                (user_id, kind.upper(), secret),
            )

    def get_otp_secret(self, user_id: int, kind: str) -> Optional[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM otp_secrets WHERE user_id = ? AND kind = ?",
            (user_id, kind.upper()),
        ).fetchone()

    def increment_hotp_counter(self, user_id: int) -> int:
        with self._tx() as c:
            c.execute(
                "UPDATE otp_secrets SET counter = counter + 1 "
                "WHERE user_id = ? AND kind = 'HOTP'", (user_id,))
            row = c.execute(
                "SELECT counter FROM otp_secrets WHERE user_id = ? AND kind = 'HOTP'",
                (user_id,)).fetchone()
            return row["counter"]

    def set_hotp_counter(self, user_id: int, value: int) -> None:
        with self._tx() as c:
            c.execute(
                "UPDATE otp_secrets SET counter = ? "
                "WHERE user_id = ? AND kind = 'HOTP'",
                (value, user_id),
            )

    def set_totp_last_step(self, user_id: int, step: int) -> None:
        with self._tx() as c:
            c.execute(
                "UPDATE otp_secrets SET last_step = ? "
                "WHERE user_id = ? AND kind = 'TOTP'",
                (step, user_id),
            )



    # ---------- locked files ----------
    def add_locked_file(self, user_id: int, original_name: str,
                        locked_path: str, nonce: Optional[bytes] = None) -> int:
        with self._tx() as c:
            cur = c.execute(
                """INSERT INTO locked_files
                   (user_id, original_name, locked_path, nonce, created_at)
                   VALUES (?, ?, ?, ?, ?)""",
                (user_id, original_name, locked_path, nonce, time.time()),
            )
            return cur.lastrowid

    def list_locked_files(self, user_id: int):
        return self._conn.execute(
            "SELECT * FROM locked_files WHERE user_id = ? ORDER BY created_at DESC",
            (user_id,),
        ).fetchall()

    def remove_locked_file(self, user_id: int, locked_path: str) -> None:
        with self._tx() as c:
            c.execute(
                "DELETE FROM locked_files WHERE user_id = ? AND locked_path = ?",
                (user_id, str(locked_path)),
            )


        # ---------- vault records (used by vault.py, see docs/interfaces.md) ----------
    def save_record(self, folder_id: str, record: dict) -> None:
        with self._tx() as c:
            c.execute(
                """INSERT OR REPLACE INTO vault_records (folder_id, record_json, updated_at)
                   VALUES (?, ?, ?)""",
                (folder_id, json.dumps(record), time.time()),
            )

    def load_record(self, folder_id: str):
        with self._lock:
            row = self._conn.execute(
                "SELECT record_json FROM vault_records WHERE folder_id = ?",
                (folder_id,),
            ).fetchone()
        return json.loads(row["record_json"]) if row else None

    def delete_record(self, folder_id: str) -> None:
        with self._tx() as c:
            c.execute("DELETE FROM vault_records WHERE folder_id = ?", (folder_id,))
            c.execute("DELETE FROM vault_counters WHERE folder_id = ?", (folder_id,))

    def counter_store(self, folder_id: str):
        return _Counters(self, folder_id)

    # ---------- audit log (logs.py can wrap these) ----------
    def list_users(self):
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, username, created_at FROM users ORDER BY username COLLATE NOCASE ASC"
            ).fetchall()
        return [dict(r) for r in rows]

    def log_event(self, event: str, user_id: Optional[int] = None,
                  detail: Optional[str] = None, *,
                  username: Optional[str] = None,
                  status: Optional[str] = None,
                  detail_json: Optional[str] = None,
                  ts: Optional[float] = None) -> None:
        fail_events = {
            "UNLOCK_FAIL", "UNLOCK_DENIED", "LIVENESS_FAIL", "LOCKED_OUT",
            "OTP_FAIL", "ATTEMPT_FAIL", "FACE_NOT_DETECTED", "LOCK_FAIL",
            "AUTH_FAIL", "APP_ERROR", "ADMIN_ACCESS_FAIL", "REGISTER_FAIL",
        }
        resolved_status = status or ("Failed" if event in fail_events else "Success")
        event_ts = time.time() if ts is None else float(ts)
        with self._tx() as c:
            resolved_user = username
            if resolved_user is None and user_id is not None:
                row = c.execute("SELECT username FROM users WHERE id = ?", (user_id,)).fetchone()
                if row is not None:
                    resolved_user = row["username"]
            c.execute(
                """INSERT INTO audit_log (user_id, username, event, detail, status, detail_json, ts)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (user_id, resolved_user, event, detail, resolved_status, detail_json, event_ts),
            )

    def get_logs(self, limit: int = 100, user_id: Optional[int] = None):
        with self._lock:
            if user_id is not None:
                return self._conn.execute(
                    """SELECT a.id, a.ts, a.user_id, COALESCE(u.username, a.username) AS username,
                              a.event, a.detail, a.status, a.detail_json
                       FROM audit_log a
                       LEFT JOIN users u ON u.id = a.user_id
                       WHERE a.user_id = ?
                       ORDER BY a.ts DESC, a.id DESC
                       LIMIT ?""",
                    (user_id, limit),
                ).fetchall()
            return self._conn.execute(
                """SELECT a.id, a.ts, a.user_id, COALESCE(u.username, a.username) AS username,
                          a.event, a.detail, a.status, a.detail_json
                   FROM audit_log a
                   LEFT JOIN users u ON u.id = a.user_id
                   ORDER BY a.ts DESC, a.id DESC
                   LIMIT ?""",
                (limit,),
            ).fetchall()

    def query_audit_logs(
        self,
        *,
        user_id: Optional[int] = None,
        status: Optional[str] = None,
        event: Optional[str] = None,
        search: Optional[str] = None,
        since_ts: Optional[float] = None,
        limit: int = 500,
    ):
        clauses = []
        params = []
        if user_id is not None:
            clauses.append("a.user_id = ?")
            params.append(int(user_id))
        if status in ("Success", "Failed"):
            clauses.append("a.status = ?")
            params.append(status)
        if event:
            clauses.append("a.event = ?")
            params.append(event)
        if since_ts is not None:
            clauses.append("a.ts >= ?")
            params.append(float(since_ts))
        if search:
            q = f"%{search.strip()}%"
            clauses.append(
                "(COALESCE(u.username, a.username, '') LIKE ? OR CAST(COALESCE(a.user_id, '') AS TEXT) LIKE ? "
                "OR a.event LIKE ? OR COALESCE(a.detail, '') LIKE ?)"
            )
            params.extend([q, q, q, q])

        where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        sql = (
            "SELECT a.id, a.ts, a.user_id, COALESCE(u.username, a.username) AS username, "
            "a.event, a.detail, a.status, a.detail_json "
            "FROM audit_log a LEFT JOIN users u ON u.id = a.user_id "
            f"{where_sql} ORDER BY a.ts DESC, a.id DESC LIMIT ?"
        )
        params.append(int(limit))
        with self._lock:
            return self._conn.execute(sql, params).fetchall()

    def audit_summary(self, *, user_id: Optional[int] = None) -> dict:
        auth_ok_events = "('AUTH_OK', 'UNLOCK_OK', 'OTP_OK', 'ATTEMPT_OK')"
        auth_fail_events = (
            "('AUTH_FAIL', 'UNLOCK_FAIL', 'UNLOCK_DENIED', 'LIVENESS_FAIL', "
            "'FACE_NOT_DETECTED', 'LOCKED_OUT', 'OTP_FAIL', 'ATTEMPT_FAIL')"
        )
        with self._lock:
            total_users = self._conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
            if user_id is not None:
                total_act = self._conn.execute(
                    "SELECT COUNT(*) FROM audit_log WHERE user_id = ?", (user_id,)
                ).fetchone()[0]
                auth_ok = self._conn.execute(
                    f"SELECT COUNT(*) FROM audit_log WHERE user_id = ? AND event IN {auth_ok_events}",
                    (user_id,),
                ).fetchone()[0]
                auth_fail = self._conn.execute(
                    f"SELECT COUNT(*) FROM audit_log WHERE user_id = ? AND event IN {auth_fail_events}",
                    (user_id,),
                ).fetchone()[0]
            else:
                total_act = self._conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
                auth_ok = self._conn.execute(
                    f"SELECT COUNT(*) FROM audit_log WHERE event IN {auth_ok_events}"
                ).fetchone()[0]
                auth_fail = self._conn.execute(
                    f"SELECT COUNT(*) FROM audit_log WHERE event IN {auth_fail_events}"
                ).fetchone()[0]
        return {
            "total_users": int(total_users),
            "total_activities": int(total_act),
            "auth_success": int(auth_ok),
            "auth_failed": int(auth_fail),
        }

class _Counters:
    """Failed-attempt counters, saved so a lockout survives a restart."""

    def __init__(self, db: "Database", folder_id: str):
        self.db = db
        self.folder_id = folder_id

    def load(self):
        with self.db._lock:
            row = self.db._conn.execute(
                "SELECT failures, locked_until FROM vault_counters WHERE folder_id = ?",
                (self.folder_id,),
            ).fetchone()
        if row is None:
            return 0, 0.0
        return row["failures"], row["locked_until"]

    def save(self, failures, locked_until):
        with self.db._tx() as c:
            c.execute(
                """INSERT OR REPLACE INTO vault_counters (folder_id, failures, locked_until)
                   VALUES (?, ?, ?)""",
                (self.folder_id, failures, locked_until),
            )