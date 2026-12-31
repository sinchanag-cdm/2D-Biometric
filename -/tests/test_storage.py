from storage.db import Database

def test_user_and_template_roundtrip():
    db = Database(":memory:")
    uid = db.add_user("alice")
    db.save_template(uid, b"helper", b"salt", b"check")
    t = db.get_template(uid)
    assert t["helper_data"] == b"helper"
    assert db.get_user("alice")["id"] == uid

def test_hotp_counter():
    db = Database(":memory:")
    uid = db.add_user("bob")
    db.save_otp_secret(uid, "HOTP", "JBSWY3DPEHPK3PXP")
    assert db.increment_hotp_counter(uid) == 1
    assert db.increment_hotp_counter(uid) == 2

def test_cascade_delete():
    db = Database(":memory:")
    uid = db.add_user("carol")
    db.save_template(uid, b"h", b"s", b"k")
    db.delete_user(uid)
    assert db.get_template(uid) is None