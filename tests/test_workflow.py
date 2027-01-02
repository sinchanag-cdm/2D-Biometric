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
    assert len(db.list_locked_files(uid)) == 0
    assert not locked.exists()
    assert any(e["event"] == "UNLOCK_OK" for e in wf.log.recent(10))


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
    for _ in range(5):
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


def test_lock_removes_original_only_after_success(tmp_path, monkeypatch):
    import app.workflow as wf_mod

    wf, db, face, live, f = setup(tmp_path)

    def fail_lock_file(*a, **kw):
        raise RuntimeError("disk full")

    monkeypatch.setattr(wf_mod, "lock_file", fail_lock_file)
    with pytest.raises(RuntimeError, match="disk full"):
        wf.lock("alice", f, delete_original=True)
    assert f.is_file()  # original kept when encryption fails
    assert not (tmp_path / "statement.pdf.locked").exists()


def test_face_lockout_90s_shared_across_sessions_injectable_clock(tmp_path):
    from app.workflow import FACE_LOCKOUT_SECONDS

    assert FACE_LOCKOUT_SECONDS == 90

    now = [1000.0]
    db_path = tmp_path / "shared_wf.db"

    face1 = {"emb": A}
    live1 = {"ok": True}
    db1 = Database(db_path)
    wf1 = Workflow(db1, make_backend(face1, live1), clock=lambda: now[0])
    wf1.register("alice")
    f = tmp_path / "doc.txt"
    f.write_bytes(b"hello")
    locked = wf1.lock("alice", f)

    # 5 failed attempts in session 1 at t=1000
    face1["emb"] = B
    for _ in range(5):
        with pytest.raises(AuthError):
            wf1.unlock("alice", locked, tmp_path / "out.txt")

    # Separate session (wf2) sharing the same DB is locked out at t=1089 (89s < 90s)
    now[0] = 1089.0
    face2 = {"emb": A}
    live2 = {"ok": True}
    db2 = Database(db_path)
    wf2 = Workflow(db2, make_backend(face2, live2), clock=lambda: now[0])
    with pytest.raises(LockedOutError, match="1 seconds"):
        wf2.unlock("alice", locked, tmp_path / "out.txt")

    # After 90s (t=1091), session 2 succeeds with genuine face
    now[0] = 1091.0
    restored = wf2.unlock("alice", locked, tmp_path / "out.txt")
    assert restored.read_bytes() == b"hello"
    db1.close()
    db2.close()


def test_score_and_check_logged_on_auth_ok_and_unlock_fail(tmp_path, monkeypatch):
    import numpy as np
    from face import face_key

    dev_key = os.urandom(32)
    rng = np.random.default_rng(7)
    base_vec = rng.normal(size=128)
    base_vec = base_vec / np.linalg.norm(base_vec)

    # Slightly noisy vector that may fall back to template match (cosine > 0.70)
    near_vec = base_vec + rng.normal(scale=0.04, size=128)
    near_vec = near_vec / np.linalg.norm(near_vec)

    # Orthogonal impostor vector (cosine ~ 0.0 < 0.70)
    imp_vec = rng.normal(size=128)
    imp_vec = imp_vec / np.linalg.norm(imp_vec)

    probe = {"v": base_vec}
    backend = FaceBackend(
        get_embedding=lambda: probe["v"],
        liveness_check=lambda: True,
        enroll_key=lambda e: face_key.enroll_key(e, device_key=dev_key),
        reproduce_key=lambda e, h, s: face_key.reproduce_key(e, h, s, device_key=dev_key),
    )
    # Force __module__ check to match face.face_key
    backend.reproduce_key.__module__ = "face.face_key"

    db = Database(tmp_path / "score_log.db")
    wf = Workflow(db, backend)
    wf.register("alice")

    # 1. Genuine near vector -> AUTH_OK logs check type (fuzzy or template + score)
    probe["v"] = near_vec
    wf._authenticate("alice")
    auth_rows = [r for r in wf.log.recent(20) if r["event"] == "AUTH_OK"]
    assert auth_rows
    assert "check=" in auth_rows[0]["detail"]

    # 2. Impostor vector -> UNLOCK_FAIL logs check=fuzzy+template and numeric score
    probe["v"] = imp_vec
    with pytest.raises(AuthError, match="face mismatch"):
        wf._authenticate("alice")
    fail_rows = [r for r in wf.log.recent(20) if r["event"] == "UNLOCK_FAIL"]
    assert fail_rows
    assert "check=fuzzy+template" in fail_rows[0]["detail"]
    assert "score=" in fail_rows[0]["detail"]
    db.close()


def test_duplicate_face_blocked_and_different_face_allowed(tmp_path):
    import numpy as np
    from face import face_key

    dev_key = os.urandom(32)
    rng = np.random.default_rng(11)
    face_a = rng.normal(size=128)
    face_a = face_a / np.linalg.norm(face_a)

    # Slightly noisy scan of the same person A
    face_a_again = face_a + rng.normal(scale=0.03, size=128)
    face_a_again = face_a_again / np.linalg.norm(face_a_again)

    # Different person B
    face_b = rng.normal(size=128)
    face_b = face_b / np.linalg.norm(face_b)

    probe = {"v": face_a}
    backend = FaceBackend(
        get_embedding=lambda: probe["v"],
        liveness_check=lambda: True,
        enroll_key=lambda e: face_key.enroll_key(e, device_key=dev_key),
        reproduce_key=lambda e, h, s: face_key.reproduce_key(e, h, s, device_key=dev_key),
    )

    db = Database(tmp_path / "dup_face.db")
    wf = Workflow(db, backend)
    wf.register("alice")

    # Same face with a new username ("bob") must be blocked without revealing "alice"
    probe["v"] = face_a_again
    with pytest.raises(AuthError) as exc_info:
        wf.register("bob")
    msg = str(exc_info.value)
    assert msg == "This face is already registered with another account."
    assert "alice" not in msg
    assert db.get_user("bob") is None

    # A different face with username "bob" is allowed
    probe["v"] = face_b
    uid_b, _ = wf.register("bob")
    assert db.get_user("bob")["id"] == uid_b

    # Re-enrolling the same username ("alice") after delete still works
    uid_a = db.get_user("alice")["id"]
    db.delete_user(uid_a)
    probe["v"] = face_a_again
    new_uid_a, _ = wf.register("alice")
    assert db.get_user("alice")["id"] == new_uid_a
    db.close()


def test_reenroll_preserves_old_account_on_failure_and_duplicate(tmp_path):
    import numpy as np
    from face import face_key

    rng = np.random.default_rng(7)
    face_a = rng.normal(size=(7, 128)).astype(np.float32)
    face_b = -face_a
    dev_key = b"k" * 32
    state = {"v": face_a, "live": True}

    backend = FaceBackend(
        get_embedding=lambda: state["v"],
        liveness_check=lambda: state["live"],
        enroll_key=lambda e: face_key.enroll_key(e, device_key=dev_key),
        reproduce_key=lambda e, h, s: face_key.reproduce_key(e, h, s, device_key=dev_key),
    )

    db = Database(tmp_path / "reenroll.db")
    wf = Workflow(db, backend)
    uid_a, secret_a = wf.register("alice")
    state["v"] = face_b
    wf.register("bob")

    orig_tmpl = db.get_template(uid_a)["helper_data"]

    # 1. Liveness failure leaves alice's account & template intact
    state["v"] = face_a
    state["live"] = False
    with pytest.raises(AuthError):
        wf.reenroll("alice")
    assert db.get_user("alice")["id"] == uid_a
    assert db.get_template(uid_a)["helper_data"] == orig_tmpl
    assert db.get_otp_secret(uid_a, "TOTP")["secret"] == secret_a

    # 2. Duplicate match against bob leaves alice's account & template intact
    state["live"] = True
    state["v"] = face_b
    with pytest.raises(AuthError) as exc_info:
        wf.reenroll("alice")
    assert str(exc_info.value) == "This face is already registered with another account."
    assert db.get_user("alice")["id"] == uid_a
    assert db.get_template(uid_a)["helper_data"] == orig_tmpl
    assert db.get_otp_secret(uid_a, "TOTP")["secret"] == secret_a

    # 3. Valid re-enrollment with alice's own face updates template in place without deleting uid_a
    state["v"] = face_a
    new_uid, new_secret = wf.reenroll("alice")
    assert new_uid == uid_a
    assert db.get_user("alice")["id"] == uid_a
    assert db.get_otp_secret(uid_a, "TOTP")["secret"] == new_secret
    db.close()


def test_reenroll_blocked_when_locked_files_exist(tmp_path):
    import numpy as np
    from face import face_key

    rng = np.random.default_rng(11)
    face_a = rng.normal(size=(7, 128)).astype(np.float32)
    dev_key = b"k" * 32

    backend = FaceBackend(
        get_embedding=lambda: face_a,
        liveness_check=lambda: True,
        enroll_key=lambda e: face_key.enroll_key(e, device_key=dev_key),
        reproduce_key=lambda e, h, s: face_key.reproduce_key(e, h, s, device_key=dev_key),
    )

    db = Database(tmp_path / "reenroll_locked.db")
    wf = Workflow(db, backend)
    uid, _ = wf.register("alice")
    orig_tmpl = db.get_template(uid)["helper_data"]

    secret_file = tmp_path / "doc.txt"
    secret_file.write_text("keep safe")
    locked = wf.lock("alice", secret_file)

    with pytest.raises(AuthError, match="locked files"):
        wf.reenroll("alice")

    # Old template is untouched and locked file can still be unlocked
    assert db.get_template(uid)["helper_data"] == orig_tmpl
    out = wf.unlock("alice", locked, tmp_path / "doc_restored.txt")
    assert out.read_text() == "keep safe"
    db.close()


def test_unlock_failure_keeps_locked_file_and_db_entry(tmp_path):
    wf, db, face, live, f = setup(tmp_path)
    locked = wf.lock("alice", f)
    uid = db.get_user("alice")["id"]
    face["emb"] = B
    with pytest.raises(AuthError):
        wf.unlock("alice", locked, tmp_path / "out.pdf")
    assert locked.exists()
    assert len(db.list_locked_files(uid)) == 1
    db.close()


def test_lock_empty_file_blocked_and_failed_lock_logs_lock_fail(tmp_path):
    wf, db, face, live, f = setup(tmp_path)
    empty_file = tmp_path / "empty.txt"
    empty_file.write_bytes(b"")

    with pytest.raises(ValueError) as exc_info:
        wf.lock("alice", empty_file)
    assert "empty" in str(exc_info.value).lower()
    assert "File was NOT locked" in str(exc_info.value)
    assert empty_file.exists()
    assert not (tmp_path / "empty.txt.locked").exists()

    # Failed lock (face mismatch) must say "File was NOT locked" and log LOCK_FAIL, not UNLOCK_FAIL
    face["emb"] = B
    with pytest.raises(AuthError) as lock_exc:
        wf.lock("alice", f)
    assert "File was NOT locked" in str(lock_exc.value)
    assert f.exists()
    assert not (tmp_path / (f.name + ".locked")).exists()
    events = [e["event"] for e in wf.log.recent(10)]
    assert "LOCK_FAIL" in events
    assert "UNLOCK_FAIL" not in events
    db.close()


def test_admin_delete_user_requires_pin_blocks_locked_files_and_isolates_reused_username(tmp_path, monkeypatch):
    from storage.logs import AdminAuthError

    monkeypatch.setenv("FACEVAULT_ADMIN_PIN", "246810")
    wf, db, face, live, f = setup(tmp_path)
    old_uid = db.get_user("alice")["id"]

    # 1. Missing or wrong admin token is rejected in backend
    with pytest.raises(AdminAuthError):
        wf.admin_delete_user("alice", confirm_username="alice", admin_token=None, session_id="s1")

    token = wf.log.verify_admin_pin("246810", session_id="s1")

    # Wrong session cannot use token
    with pytest.raises(AdminAuthError):
        wf.admin_delete_user("alice", confirm_username="alice", admin_token=token, session_id="s2")

    # Wrong confirmation username is rejected
    with pytest.raises(ValueError, match="exact username"):
        wf.admin_delete_user("alice", confirm_username="bob", admin_token=token, session_id="s1")

    # 2. Locked files block deletion
    locked = wf.lock("alice", f)
    with pytest.raises(AuthError, match="Unlock their files first"):
        wf.admin_delete_user("alice", confirm_username="alice", admin_token=token, session_id="s1")
    assert db.get_user("alice") is not None

    # 3. After unlock, deletion removes user/template/OTP, keeps audit logs, logs USER_DELETED
    wf.unlock("alice", locked, tmp_path / "restored.pdf")
    wf.admin_delete_user("alice", confirm_username="alice", admin_token=token, session_id="s1")

    assert db.get_user("alice") is None
    assert db.get_template(old_uid) is None
    assert db.get_otp_secret(old_uid, "TOTP") is None

    all_logs = wf.log.query_logs(scope="all", admin_token=token, session_id="s1")
    assert any(r["event"] == "USER_DELETED" and r["username"] == "alice" for r in all_logs)
    assert any(r["event"] == "LOCK_FILE" and r["username"] == "alice" for r in all_logs)

    # 4. New account with the same username does NOT see the old deleted user's activity
    new_uid, _ = wf.register("alice")
    assert new_uid != old_uid
    mine = wf.log.query_logs(viewer_user_id=new_uid, scope="mine")
    assert len(mine) == 1
    assert mine[0]["event"] == "REGISTER"
    db.close()


def test_workflow_lock_and_unlock_folder_with_one_scan_and_reenroll_block(tmp_path):
    wf, db, face, live, _ = setup(tmp_path)
    uid = db.get_user("alice")["id"]

    # Register bob with different face
    face["emb"] = B
    wf.register("bob")

    folder = tmp_path / "WorkFolder"
    (folder / "nested").mkdir(parents=True)
    (folder / "empty_sub").mkdir()
    (folder / "a.txt").write_text("alpha", encoding="utf-8")
    (folder / "nested" / "empty.txt").write_bytes(b"")

    # One face scan locks the entire folder
    scan_calls = {"n": 0}
    orig_get = wf.backend.get_embedding

    def counted_emb():
        scan_calls["n"] += 1
        return orig_get()

    wf.backend.get_embedding = counted_emb
    face["emb"] = A_NOISY
    locked = wf.lock_folder("alice", folder)
    assert scan_calls["n"] == 1
    assert locked.name == "WorkFolder.folder.locked"
    assert locked.is_file()
    assert not folder.exists()
    assert len(db.list_locked_files(uid)) == 1

    # Re-enrollment must stay blocked while locked folder exists
    with pytest.raises(AuthError, match="locked files"):
        wf.reenroll("alice")

    # Unauthorized user (bob) cannot unlock alice's locked folder
    face["emb"] = B
    with pytest.raises(AuthError):
        wf.unlock_folder("bob", locked)
    assert locked.is_file()

    # Wrong face for alice fails
    with pytest.raises(AuthError):
        wf.unlock_folder("alice", locked)
    assert locked.is_file()

    # Alice unlocks with one scan -> restores nested + empty files/dirs and removes .folder.locked
    face["emb"] = A_NOISY
    restored = wf.unlock_folder("alice", locked)
    assert scan_calls["n"] == 4
    assert restored == folder
    assert (restored / "empty_sub").is_dir()
    assert (restored / "a.txt").read_text(encoding="utf-8") == "alpha"
    assert (restored / "nested" / "empty.txt").read_bytes() == b""
    assert not locked.exists()
    assert len(db.list_locked_files(uid)) == 0
    db.close()


def test_workflow_lock_folder_records_db_before_delete_and_handles_manifest_change_or_rmtree_fail(tmp_path, monkeypatch):
    import shutil
    wf, db, face, live, _ = setup(tmp_path)
    uid = db.get_user("alice")["id"]

    # Case 1: Folder changes right before deletion -> stops, keeps original, cleans .folder.locked + DB
    f1 = tmp_path / "ChangingDir"
    f1.mkdir()
    (f1 / "doc.txt").write_text("v1", encoding="utf-8")

    def mutate_before_verify(src_p, _manifest):
        (src_p / "extra.txt").write_text("new", encoding="utf-8")
        from crypto.folder_lock import verify_folder_matches_manifest as real_verify
        return real_verify(src_p, _manifest)

    monkeypatch.setattr("app.workflow.verify_folder_matches_manifest", mutate_before_verify)
    with pytest.raises(RuntimeError, match="changed while locking"):
        wf.lock_folder("alice", f1)
    assert f1.is_dir()
    assert (f1 / "extra.txt").exists()
    assert not (tmp_path / "ChangingDir.folder.locked").exists()
    assert len(db.list_locked_files(uid)) == 0

    # Case 2: Deleting original fails partway -> DB was already recorded, verified .folder.locked & entry kept
    monkeypatch.undo()
    f2 = tmp_path / "LockedOpenDir"
    f2.mkdir()
    (f2 / "doc.txt").write_text("keep", encoding="utf-8")

    seen_in_db_at_rmtree = {"count": 0}

    def fail_rmtree(_path):
        seen_in_db_at_rmtree["count"] = len(db.list_locked_files(uid))
        raise OSError("file in use by another process")

    monkeypatch.setattr(shutil, "rmtree", fail_rmtree)
    with pytest.raises(OSError, match="Both the original folder and 'LockedOpenDir.folder.locked' remain"):
        wf.lock_folder("alice", f2)
    assert seen_in_db_at_rmtree["count"] == 1
    assert f2.is_dir()
    assert (tmp_path / "LockedOpenDir.folder.locked").is_file()
    assert len(db.list_locked_files(uid)) == 1
    db.close()

def test_wrong_movements_give_new_ones_with_the_camera_on_then_a_90_second_break(tmp_path):
    from app.workflow import LivenessError

    now, told, tries = [1000.0], [], []
    good_after = [99]

    def check():
        tries.append(now[0])
        now[0] += 10
        if len(tries) <= good_after[0]:
            raise LivenessError("Liveness check: Time is up")
        return True

    backend = make_backend({"emb": A}, {"ok": True})
    backend.liveness_check, backend.try_again = check, lambda reason, left: told.append(left)
    wf = Workflow(Database(":memory:"), backend, clock=lambda: now[0])
    with pytest.raises(LockedOutError) as exc:
        wf.register("alice")
    assert len(tries) == 5 and told == [4, 3, 2, 1] and exc.value.seconds == 90
    now[0] += 60
    with pytest.raises(LockedOutError) as exc:
        wf.register("alice")
    assert len(tries) == 5 and exc.value.seconds == 30     # the camera was not even used
    now[0] += 31
    good_after[0], told[:] = 7, []
    wf.register("alice")                                   # two more wrong ones, then a good one
    assert len(tries) == 8 and told == [4, 3]

    good_after[0] = 12                                     # the same for an account that exists
    wf.authenticate("alice")
    good_after[0] = 99
    with pytest.raises(LockedOutError):
        wf.authenticate("alice")
    assert len(tries) == 18
