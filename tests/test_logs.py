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