import sqlite3
import threading
import time

import pytest

from storage.db import Database


@pytest.fixture
def db():
    d = Database(":memory:")
    yield d
    d.close()


def test_duplicate_username_rejected(db):
    db.add_user("alice")
    with pytest.raises(sqlite3.IntegrityError):
        db.add_user("alice")


def test_unknown_user_returns_none(db):
    assert db.get_user("nobody") is None


def test_template_round_trip(db):
    uid = db.add_user("alice")
    db.save_template(uid, b"helper", b"salt", b"check")
    t = db.get_template(uid)
    assert bytes(t["helper_data"]) == b"helper"
    assert bytes(t["salt"]) == b"salt"
    assert bytes(t["key_check"]) == b"check"


def test_hotp_counter_increments_and_can_be_set(db):
    uid = db.add_user("alice")
    db.save_otp_secret(uid, "HOTP", "SECRET")
    assert db.get_otp_secret(uid, "HOTP")["counter"] == 0
    assert db.increment_hotp_counter(uid) == 1
    assert db.increment_hotp_counter(uid) == 2
    db.set_hotp_counter(uid, 10)
    assert db.get_otp_secret(uid, "HOTP")["counter"] == 10


def test_delete_user_cascades(db):
    uid = db.add_user("alice")
    db.save_template(uid, b"h", b"s", b"c")
    db.save_otp_secret(uid, "TOTP", "SECRET")
    db.add_locked_file(uid, "a.pdf", "a.pdf.locked", b"nonce")
    db.delete_user(uid)
    assert db.get_template(uid) is None
    assert db.get_otp_secret(uid, "TOTP") is None
    assert db.list_locked_files(uid) == []


def test_audit_log_newest_first(db):
    for name in ("FIRST", "SECOND", "THIRD"):
        db.log_event(name)
        time.sleep(0.02)  # Windows clock ticks are coarse
    events = [r["event"] for r in db.get_logs()]
    assert events == ["THIRD", "SECOND", "FIRST"]


def test_usable_from_another_thread(db):
    db.add_user("alice")
    result = {}

    def worker():
        try:
            result["user"] = db.get_user("alice")
        except Exception as e:  # would be the SQLite thread error
            result["error"] = e

    t = threading.Thread(target=worker)
    t.start()
    t.join()
    assert "error" not in result
    assert result["user"]["username"] == "alice"