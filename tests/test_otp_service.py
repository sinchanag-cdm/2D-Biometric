import time

from otp.otp import totp
from otp.service import OTPService
from storage.db import Database


from otp.otp import hotp, totp
from otp.service import OTPService
from storage.db import Database


def make():
    db = Database(":memory:")
    uid = db.add_user("alice")
    return db, OTPService(db), uid


def test_hotp_accepts_then_rejects_replay():
    db, svc, uid = make()
    secret = svc.enroll(uid, "HOTP")
    code = hotp(secret, 0)
    assert svc.verify(uid, "HOTP", code) is True
    assert svc.verify(uid, "HOTP", code) is False       # replay blocked
    assert db.get_otp_secret(uid, "HOTP")["counter"] == 1


def test_hotp_wrong_code():
    db, svc, uid = make()
    svc.enroll(uid, "HOTP")
    assert svc.verify(uid, "HOTP", "000000") is False


def test_totp_valid_code():
    db, svc, uid = make()
    secret = svc.enroll(uid, "TOTP")
    assert svc.verify(uid, "TOTP", totp(secret)) is True


def test_verify_without_enrollment():
    db, svc, uid = make()
    assert svc.verify(uid, "TOTP", "123456") is False


def test_results_are_logged():
    db, svc, uid = make()
    svc.enroll(uid, "TOTP")
    svc.verify(uid, "TOTP", "000000")
    assert svc.log.recent()[0]["event"] == "OTP_FAIL"

def test_totp_code_works_once():
    db = Database(":memory:")
    svc = OTPService(db)
    uid = db.add_user("alice")
    secret = svc.enroll(uid, "TOTP")
    code = totp(secret)
    assert svc.verify(uid, "TOTP", code) is True
    assert svc.verify(uid, "TOTP", code) is False   # same code again: rejected


def test_totp_newer_code_still_accepted():
    db = Database(":memory:")
    svc = OTPService(db)
    uid = db.add_user("alice")
    secret = svc.enroll(uid, "TOTP")
    assert svc.verify(uid, "TOTP", totp(secret)) is True
    assert svc.verify(uid, "TOTP", totp(secret, time.time() + 30)) is True  # next step