import hashlib
import os

import pytest

from app.workflow import AuthError, FaceBackend, LockedOutError, Workflow
from storage.db import Database

A = [10, 20, 30, 40]
A_NOISY = [10.2, 19.9, 30.1, 40.0]   # same person, slightly different scan
B = [50, 60, 70, 80]                  # a different person


def quantize(emb):
    return bytes(int(round(x)) % 256 for x in emb)


def make_backend(face, live):
    def enroll_key(emb):
        salt = os.urandom(16)
        return hashlib.sha256(salt + quantize(emb)).digest(), b"helper", salt

    def reproduce_key(emb, helper, salt):
        return hashlib.sha256(salt + quantize(emb)).digest()

    return FaceBackend(
        get_embedding=lambda: face["emb"],
        liveness_check=lambda: live["ok"],
        enroll_key=enroll_key,
        reproduce_key=reproduce_key,
    )


def setup(tmp_path):
    face, live = {"emb": A}, {"ok": True}
    db = Database(":memory:")
    wf = Workflow(db, make_backend(face, live))
    wf.register("alice")
    f = tmp_path / "statement.pdf"
    f.write_bytes(b"secret")
    return wf, db, face, live, f


def test_register_saves_template_and_otp():
    face, live = {"emb": A}, {"ok": True}
    db = Database(":memory:")
    wf = Workflow(db, make_backend(face, live))
    uid, secret = wf.register("alice")
    assert db.get_template(uid) is not None
    assert db.get_otp_secret(uid, "TOTP")["secret"] == secret


def test_duplicate_username_rejected():
    face, live = {"emb": A}, {"ok": True}
    wf = Workflow(Database(":memory:"), make_backend(face, live))
    wf.register("alice")
    with pytest.raises(ValueError):
        wf.register("alice")


def test_register_liveness_failure_creates_nothing():
    face, live = {"emb": A}, {"ok": False}
    db = Database(":memory:")
    wf = Workflow(db, make_backend(face, live))
    with pytest.raises(AuthError):
        wf.register("alice")
    assert db.get_user("alice") is None


def test_lock_then_unlock_with_same_face(tmp_path):
    wf, db, face, live, f = setup(tmp_path)
    locked = wf.lock("alice", f)
    face["emb"] = A_NOISY
    out = wf.unlock("alice", locked, tmp_path / "restored.pdf")
    assert out.read_bytes() == b"secret"
    uid = db.get_user("alice")["id"]
    assert len(db.list_locked_files(uid)) == 1


def test_other_face_cannot_unlock(tmp_path):
    wf, db, face, live, f = setup(tmp_path)
    locked = wf.lock("alice", f)
    face["emb"] = B
    with pytest.raises(AuthError):
        wf.unlock("alice", locked, tmp_path / "x.pdf")
    assert any(e["event"] == "UNLOCK_FAIL" for e in wf.log.recent())


def test_liveness_failure_blocks_unlock(tmp_path):
    wf, db, face, live, f = setup(tmp_path)
    locked = wf.lock("alice", f)
    live["ok"] = False
    with pytest.raises(AuthError):
        wf.unlock("alice", locked, tmp_path / "x.pdf")
    assert any(e["event"] == "LIVENESS_FAIL" for e in wf.log.recent())


def test_lockout_after_repeated_failures(tmp_path):
    wf, db, face, live, f = setup(tmp_path)
    locked = wf.lock("alice", f)
    face["emb"] = B
    for _ in range(3):
        with pytest.raises(AuthError):
            wf.unlock("alice", locked, tmp_path / "x.pdf")
    face["emb"] = A                       # even the right face is now blocked
    with pytest.raises(LockedOutError):
        wf.unlock("alice", locked, tmp_path / "x.pdf")


def test_unlock_does_not_use_otp(tmp_path):
    wf, db, face, live, f = setup(tmp_path)
    locked = wf.lock("alice", f)
    wf.unlock("alice", locked, tmp_path / "restored.pdf")
    events = {e["event"] for e in wf.log.recent(100)}
    assert not events & {"OTP_OK", "OTP_FAIL"}


def test_unknown_user(tmp_path):
    wf, db, face, live, f = setup(tmp_path)
    with pytest.raises(AuthError):
        wf.unlock("nobody", f, tmp_path / "x.pdf")