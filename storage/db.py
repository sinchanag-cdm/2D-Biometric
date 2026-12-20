"""SQLite storage layer for the face-key system.

Stores only non-secret / public material:
  - fuzzy-extractor helper data + salt + key-check hash
  - OTP secrets (HOTP/TOTP)
  - locked-file metadata
  - one-time backup codes (only salt + wrapped key, never the code itself)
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

CREATE TABLE IF NOT EXISTS backup_codes (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    salt        BLOB NOT NULL,      -- scrypt salt
    wrapped_key BLOB NOT NULL,      -- the user's key, encrypted with a key made from the code
    used        INTEGER NOT NULL DEFAULT 0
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

    def find_locked_file(self, locked_path: str) -> Optional[sqlite3.Row]:
        """The row for a locked file, matched by its full path (case-insensitive on Windows)."""
        target = str(Path(locked_path).resolve()).lower()
        for row in self._conn.execute("SELECT * FROM locked_files"):
            if str(Path(row["locked_path"]).resolve()).lower() == target:
                return row
        return None

    def remove_locked_file(self, locked_path: str) -> None:
        row = self.find_locked_file(locked_path)
        if row is not None:
            with self._tx() as c:
                c.execute("DELETE FROM locked_files WHERE id = ?", (row["id"],))

    def list_users(self):
        return [r["username"] for r in self._conn.execute(
            "SELECT username FROM users ORDER BY username")]

    def get_user_by_id(self, user_id: int) -> Optional[sqlite3.Row]:
        return self._conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()

    # ---------- one-time backup codes ----------
    def replace_backup_codes(self, user_id: int, rows) -> None:
        """rows: list of (salt, wrapped_key). Old codes are deleted."""
        with self._tx() as c:
            c.execute("DELETE FROM backup_codes WHERE user_id = ?", (user_id,))
            c.executemany(
                "INSERT INTO backup_codes (user_id, salt, wrapped_key) VALUES (?, ?, ?)",
                [(user_id, salt, wrapped) for salt, wrapped in rows],
            )

    def unused_backup_codes(self, user_id: int):
        return self._conn.execute(
            "SELECT * FROM backup_codes WHERE user_id = ? AND used = 0", (user_id,)
        ).fetchall()

    def mark_backup_code_used(self, code_id: int) -> None:
        # the wrapped key is wiped too, so a used code can never work again
        with self._tx() as c:
            c.execute("UPDATE backup_codes SET used = 1, wrapped_key = x'' WHERE id = ?",
                      (code_id,))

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
    def log_event(self, event: str, user_id: Optional[int] = None,
                  detail: Optional[str] = None) -> None:
        with self._tx() as c:
            c.execute(
                "INSERT INTO audit_log (user_id, event, detail, ts) VALUES (?, ?, ?, ?)",
                (user_id, event, detail, time.time()),
            )

    def get_logs(self, limit: int = 100):
        return self._conn.execute(
            """SELECT a.id, a.ts, a.user_id, u.username, a.event, a.detail
               FROM audit_log a
               LEFT JOIN users u ON u.id = a.user_id
               ORDER BY a.ts DESC, a.id DESC
               LIMIT ?""",
            (limit,),
        ).fetchall()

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
