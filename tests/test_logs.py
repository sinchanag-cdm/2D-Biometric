import pytest

from storage.db import Database
from storage.logs import Logger



def make():
    db = Database(":memory:")
    uid = db.add_user("alice")
    return Logger(db), uid


def test_register_and_recent():
    log, uid = make()
    log.log_register(uid, "face enrolled")
    entries = log.recent()
    assert entries[0]["event"] == "REGISTER"
    assert entries[0]["detail"] == "face enrolled"


def test_recent_newest_first():
    log, uid = make()
    log.log_register(uid)
    log.log_unlock_ok(uid, "statement.pdf")
    assert log.recent()[0]["event"] == "UNLOCK_OK"


def test_count_failures():
    log, uid = make()
    log.log_unlock_fail(uid, "face mismatch")
    log.log_unlock_fail(uid, "liveness failed")
    log.log_unlock_ok(uid)
    assert log.count_failures(uid) == 2

def test_count_failures_since():
    log, uid = make()
    log.log_unlock_fail(uid, "face mismatch")
    log.log_unlock_fail(uid, "face mismatch")
    assert log.count_failures_since(uid, 300) == 2


def test_otp_logging():
    log, uid = make()
    log.log_otp(uid, ok=False, kind="HOTP")
    assert log.recent()[0]["event"] == "OTP_FAIL"

def test_log_attempt_from_vault_hook():
    log, _ = make()
    log.log_attempt("abcdef123456", "face", False, "face not recognised")
    log.log_attempt("abcdef123456", "password", True, "")
    rows = log.recent()
    assert rows[0]["event"] == "ATTEMPT_OK"
    assert rows[1]["event"] == "ATTEMPT_FAIL"
    assert "face not recognised" in rows[1]["detail"]
    assert "abcdef12" in rows[1]["detail"]

def test_module_level_log_attempt_hook(monkeypatch):
    import storage.logs as logs_module
    from storage.db import Database
    from storage.logs import Logger

    logger = Logger(Database(":memory:"))
    monkeypatch.setattr(logs_module, "_default_logger", logger)
    logs_module.log_attempt("abcdef123456", "face", False, "face not recognised")
    rows = logger.recent()
    assert rows[0]["event"] == "ATTEMPT_FAIL"
    assert "face not recognised" in rows[0]["detail"]

def test_log_attempt_shows_folder_name():
    log, _ = make()
    log.log_attempt(r"c:\users\someone\vault_test", "face", True, "")
    assert "vault_test" in log.recent()[0]["detail"]


def test_query_logs_mine_vs_all_scoping(tmp_path, monkeypatch):
    import storage.logs as logs_module
    from storage.logs import AdminAuthError, AdminConfigError

    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("FACEVAULT_ADMIN_PIN", raising=False)
    monkeypatch.setattr(logs_module, "_PROJECT_ROOT", tmp_path)

    db = Database(":memory:")
    alice_id = db.add_user("alice")
    bob_id = db.add_user("bob")
    log = Logger(db)
    log.log_register(alice_id, "face + TOTP")
    log.log_lock_file(alice_id, "secret.pdf")
    log.log_register(bob_id, "face + TOTP")
    log.log_auth_ok(bob_id, "face verified")

    # My Activity returns only the viewer's logs, ignoring filter_user_id attempts
    alice_rows = log.query_logs(viewer_user_id=alice_id, scope="mine", filter_user_id=bob_id)
    assert len(alice_rows) == 2
    assert all(r["username"] == "alice" for r in alice_rows)
    assert log.query_logs(viewer_user_id=None, scope="mine") == []

    # Without FACEVAULT_ADMIN_PIN configured, All Users fails securely
    with pytest.raises(AdminConfigError):
        log.query_logs(scope="all")
    with pytest.raises(AdminConfigError):
        log.get_summary(scope="all")

    # With PIN configured, missing or invalid token raises AdminAuthError
    monkeypatch.setenv("FACEVAULT_ADMIN_PIN", "my-secret-pin-42")
    with pytest.raises(AdminAuthError):
        log.query_logs(scope="all", admin_token=None)
    with pytest.raises(AdminAuthError):
        log.query_logs(scope="all", admin_token="forged-token")


def test_admin_pin_session_binding_and_revocation(tmp_path, monkeypatch):
    import storage.logs as logs_module
    from storage.logs import AdminAuthError

    monkeypatch.setenv("FACEVAULT_ADMIN_PIN", "correct-pin-77")
    monkeypatch.setattr(logs_module, "_PROJECT_ROOT", tmp_path)

    db = Database(":memory:")
    u1 = db.add_user("alice")
    u2 = db.add_user("bob")
    log = Logger(db, admin_ttl_seconds=30, max_pin_failures=5, pin_lockout_seconds=60)
    log.log_register(u1, "face + TOTP")
    log.log_unlock_fail(u2, "face mismatch")

    tok_b = log.verify_admin_pin("correct-pin-77", session_id="sess_b")
    # Token is bound to sess_b and rejected for sess_c
    with pytest.raises(AdminAuthError):
        log.query_logs(scope="all", admin_token=tok_b, session_id="sess_c")

    rows = log.query_logs(scope="all", admin_token=tok_b, session_id="sess_b")
    assert {r["username"] for r in rows if r["username"]} == {"alice", "bob"}
    summary = log.get_summary(scope="all", admin_token=tok_b, session_id="sess_b")
    assert summary["total_users"] == 2
    assert summary["auth_failed"] == 1

    # Revoking immediately blocks further requests
    log.revoke_admin_token(tok_b, session_id="sess_b")
    with pytest.raises(AdminAuthError):
        log.query_logs(scope="all", admin_token=tok_b, session_id="sess_b")

    # Expired token is rejected
    exp_log = Logger(db, admin_ttl_seconds=-1)
    tok_exp = exp_log.verify_admin_pin("correct-pin-77", session_id="sess_x")
    with pytest.raises(AdminAuthError):
        exp_log.query_logs(scope="all", admin_token=tok_exp, session_id="sess_x")


def test_wrong_pin_lockout_shared_across_sessions_and_threads(tmp_path, monkeypatch):
    import threading
    import time as time_mod
    import storage.logs as logs_module
    from storage.logs import AdminAuthError, get_configured_admin_pin

    # Also verify FACEVAULT_ADMIN_PIN loads cleanly from local .env when env var is unset
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("FACEVAULT_ADMIN_PIN", raising=False)
    monkeypatch.setattr(logs_module, "_PROJECT_ROOT", tmp_path)
    (tmp_path / ".env").write_text('FACEVAULT_ADMIN_PIN="env-pin-88"\n', encoding="utf-8")
    assert get_configured_admin_pin() == "env-pin-88"

    now = [1000.0]
    monkeypatch.setattr(time_mod, "monotonic", lambda: now[0])

    db_file = tmp_path / "shared_lockout.db"
    db1 = Database(db_file)
    db2 = Database(db_file)
    log1 = Logger(db1, max_pin_failures=5, pin_lockout_seconds=60)
    log2 = Logger(db2, max_pin_failures=5, pin_lockout_seconds=60)

    bad_pin = "wrong-secret-999"
    # 3 wrong tries from sess_a + 1 wrong try from sess_b + 1 wrong try across threads -> 5 total
    for _ in range(3):
        with pytest.raises(AdminAuthError, match="Invalid"):
            log1.verify_admin_pin(bad_pin, session_id="sess_a")
    with pytest.raises(AdminAuthError, match="Invalid"):
        log1.verify_admin_pin(bad_pin, session_id="sess_b")

    errors = []

    def _attempt():
        try:
            log2.verify_admin_pin(bad_pin, session_id="sess_thread")
        except AdminAuthError as exc:
            errors.append(str(exc))

    t = threading.Thread(target=_attempt)
    t.start()
    t.join()
    assert errors and "Too many" in errors[0]

    # A brand-new session (and even a second Logger instance) CANNOT bypass the active lockout
    with pytest.raises(AdminAuthError, match="Too many"):
        log1.verify_admin_pin("env-pin-88", session_id="sess_brand_new")
    with pytest.raises(AdminAuthError, match="Too many"):
        log2.verify_admin_pin("env-pin-88", session_id="sess_another")

    all_raw = log1.recent(50)
    assert all(bad_pin not in (r["detail"] or "") for r in all_raw)
    assert any(r["event"] == "ADMIN_ACCESS_FAIL" for r in all_raw)

    # Once lockout expires, verification succeeds again
    now[0] += 61.0
    tok = log2.verify_admin_pin("env-pin-88", session_id="sess_brand_new")
    assert log2.is_admin_token_valid(tok, session_id="sess_brand_new")
    db1.close()
    db2.close()


def test_migration_idempotent_preserves_legacy_rows(tmp_path):
    import sqlite3

    legacy_path = tmp_path / "legacy.db"
    con = sqlite3.connect(str(legacy_path))
    con.executescript(
        """
        CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL UNIQUE, created_at REAL NOT NULL);
        CREATE TABLE otp_secrets (user_id INTEGER NOT NULL, kind TEXT NOT NULL, secret TEXT NOT NULL, counter INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (user_id, kind));
        CREATE TABLE audit_log (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, event TEXT NOT NULL, detail TEXT, ts REAL NOT NULL);
        INSERT INTO users (id, username, created_at) VALUES (1, 'pandu', 100.0);
        INSERT INTO audit_log (id, user_id, event, detail, ts) VALUES (1, 1, 'REGISTER', 'face + TOTP', 101.0);
        INSERT INTO audit_log (id, user_id, event, detail, ts) VALUES (2, 1, 'UNLOCK_FAIL', 'face mismatch', 102.0);
        INSERT INTO audit_log (id, user_id, event, detail, ts) VALUES (47, NULL, 'REGISTER', 'face + TOTP', 103.0);
        """
    )
    con.commit()
    con.close()

    # Run Database() twice to prove idempotency and non-destructive backfill
    db1 = Database(legacy_path)
    db1.close()
    db2 = Database(legacy_path)
    rows = [dict(r) for r in db2.get_logs(10)]
    db2.close()

    assert len(rows) == 3
    by_id = {r["id"]: r for r in rows}
    assert by_id[1]["username"] == "pandu" and by_id[1]["status"] == "Success"
    assert by_id[2]["username"] == "pandu" and by_id[2]["status"] == "Failed"
    assert by_id[47]["username"] is None and by_id[47]["status"] == "Success"


def test_workflow_logs_register_fail_lock_fail_and_face_not_detected(tmp_path):
    from app.workflow import AuthError, FaceBackend, Workflow

    def get_emb():
        raise AuthError("No clear face seen - check the light and look at the camera")

    backend = FaceBackend(
        get_embedding=get_emb,
        liveness_check=lambda: True,
        enroll_key=lambda e: (b"0" * 32, b"h", b"s"),
        reproduce_key=lambda e, h, s: b"0" * 32,
    )
    db = Database(tmp_path / "wf.db")
    wf = Workflow(db, backend)

    # Registration failure logs FACE_NOT_DETECTED + REGISTER_FAIL
    with pytest.raises(AuthError):
        wf.register("carol")
    events = [e["event"] for e in wf.log.recent(20)]
    assert "FACE_NOT_DETECTED" in events
    assert "REGISTER_FAIL" in events

    # Working user + missing file triggers LOCK_REQUEST + LOCK_FAIL
    ok_backend = FaceBackend(
        get_embedding=lambda: [0.1, 0.2],
        liveness_check=lambda: True,
        enroll_key=lambda e: (b"1" * 32, b"h", b"s"),
        reproduce_key=lambda e, h, s: b"1" * 32,
    )
    wf2 = Workflow(db, ok_backend)
    wf2.register("dave")
    with pytest.raises(FileNotFoundError):
        wf2.lock("dave", tmp_path / "does_not_exist.pdf")
    events2 = [e["event"] for e in wf2.log.recent(30)]
    assert "LOCK_REQUEST" in events2
    assert "LOCK_FAIL" in events2
    assert "LIVENESS_OK" in events2
    assert "AUTH_OK" in events2
    db.close()