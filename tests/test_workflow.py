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
    uid, secret = wf.register("alice", otp_kind="TOTP")
    assert db.get_template(uid) is not None
    assert db.get_otp_secret(uid, "TOTP")["secret"] == secret


def test_register_makes_no_unused_otp_secret():
    db = Database(":memory:")
    uid, secret = Workflow(db, make_backend({"emb": A}, {"ok": True})).register("alice")
    assert secret is None and db.get_otp_secret(uid, "TOTP") is None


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


# ---------- added: folders, and the real face_key backend ----------
def test_lock_and_unlock_folder(tmp_path):
    wf, db, face, live, f = setup(tmp_path)
    folder = tmp_path / "photos"
    folder.mkdir()
    (folder / "1.jpg").write_bytes(b"jpg")
    locked = wf.lock("alice", folder, delete_original=True)
    assert not folder.exists()
    out = wf.unlock("alice", locked, tmp_path / "restored")
    assert (out / "1.jpg").read_bytes() == b"jpg"


def test_workflow_with_real_face_key(tmp_path, rng):
    from face import face_key
    from tests.helpers import frames_of, new_person
    me, stranger = new_person(rng), new_person(rng)
    current = {"emb": frames_of(me, rng, 10)}
    backend = FaceBackend(lambda: current["emb"], lambda: True,
                          face_key.enroll_key, face_key.reproduce_key)
    wf = Workflow(Database(":memory:"), backend)
    wf.register("sammu")
    f = tmp_path / "a.txt"
    f.write_bytes(b"hi")
    current["emb"] = frames_of(me, rng, 5)
    locked = wf.lock("sammu", f)
    current["emb"] = frames_of(stranger, rng, 5)
    with pytest.raises(AuthError):
        wf.unlock("sammu", locked, tmp_path / "b.txt")
    current["emb"] = frames_of(me, rng, 5)
    assert wf.unlock("sammu", locked, tmp_path / "b.txt").read_bytes() == b"hi"


# ---------- added: one-time backup codes ----------
def test_backup_code_unlocks_once(tmp_path):
    wf, db, face, live, f = setup(tmp_path)
    codes = wf.last_backup_codes
    assert len(codes) == 8 and wf.codes_left("alice") == 8
    locked = wf.lock("alice", f)
    face["emb"] = B                                   # face no longer works
    out = wf.unlock_with_code("alice", codes[0].lower(), locked, tmp_path / "r1.pdf")
    assert out.read_bytes() == b"secret"
    assert wf.codes_left("alice") == 7
    with pytest.raises(AuthError):                    # same code again
        wf.unlock_with_code("alice", codes[0], locked, tmp_path / "r2.pdf")
    wf.unlock_with_code("alice", codes[1], locked, tmp_path / "r3.pdf")


def test_wrong_code_counts_towards_lockout(tmp_path):
    wf, db, face, live, f = setup(tmp_path)
    locked = wf.lock("alice", f)
    for _ in range(3):
        with pytest.raises(AuthError):
            wf.unlock_with_code("alice", "AAAA-BBBB-CCCC", locked, tmp_path / "x.pdf")
    with pytest.raises(LockedOutError):
        wf.unlock_with_code("alice", wf.last_backup_codes[0], locked, tmp_path / "x.pdf")


def test_backup_code_unlocks_folder(tmp_path):
    wf, db, face, live, f = setup(tmp_path)
    folder = tmp_path / "docs"
    folder.mkdir()
    (folder / "a.txt").write_text("a")
    locked = wf.lock("alice", folder, delete_original=True)
    out = wf.unlock_with_code("alice", wf.last_backup_codes[2], locked, tmp_path)
    assert (out / "a.txt").read_text() == "a"


def test_new_backup_codes_replace_old(tmp_path):
    wf, db, face, live, f = setup(tmp_path)
    old = wf.last_backup_codes
    locked = wf.lock("alice", f)
    new = wf.new_backup_codes("alice")
    with pytest.raises(AuthError):
        wf.unlock_with_code("alice", old[0], locked, tmp_path / "x.pdf")
    wf.unlock_with_code("alice", new[0], locked, tmp_path / "y.pdf")


def test_codes_never_stored_in_plain(tmp_path):
    wf, db, face, live, f = setup(tmp_path)
    dump = "\n".join(db._conn.iterdump())
    for code in wf.last_backup_codes:
        assert code not in dump


# ---------- added: open a private copy, close it again, restore ----------
def test_open_edit_close_relocks_with_changes(tmp_path, monkeypatch):
    import app.workflow as w
    monkeypatch.setattr(w, "OPEN_DIR", tmp_path / "open")
    wf, db, face, live, f = setup(tmp_path)
    locked = wf.lock("alice", f, delete_original=True)
    item = wf.open_locked("alice", locked)
    assert item.opened_path.read_bytes() == b"secret"
    assert locked.exists()                               # still locked on the desktop
    item.opened_path.write_bytes(b"edited")
    wf.close_opened(item)
    assert not item.work_dir.exists()                    # private copy wiped
    assert b"edited" not in locked.read_bytes()
    item2 = wf.open_locked("alice", locked)
    assert item2.opened_path.read_bytes() == b"edited"
    wf.close_opened(item2, save=False)


def test_open_folder_and_stranger_cannot_open(tmp_path, monkeypatch):
    import app.workflow as w
    monkeypatch.setattr(w, "OPEN_DIR", tmp_path / "open")
    wf, db, face, live, f = setup(tmp_path)
    folder = tmp_path / "docs"
    folder.mkdir()
    (folder / "a.txt").write_text("a")
    locked = wf.lock("alice", folder, delete_original=True)
    item = wf.open_locked("alice", locked)
    assert (item.opened_path / "a.txt").read_text() == "a"
    wf.close_opened(item)
    face["emb"] = B
    with pytest.raises(AuthError):
        wf.open_locked("alice", locked)
    assert list((tmp_path / "open").iterdir()) == []      # nothing left behind


def test_restore_removes_locked_file_and_entry(tmp_path):
    wf, db, face, live, f = setup(tmp_path)
    locked = wf.lock("alice", f, delete_original=True)
    out = wf.restore("alice", locked, f)
    assert out.read_bytes() == b"secret" and not locked.exists()
    assert db.list_locked_files(db.get_user("alice")["id"]) == []
