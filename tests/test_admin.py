"""The admin page's numbers and its warnings: app/admin.py."""
import time

import pytest

from app.admin import AdminView, failed_check, suspicious
from app.sessions import Sessions
from app.workflow import Workflow
from storage import logs
from storage.db import Database
from tests.test_workflow import A, B, make_backend

PIN = "admin-pin-2026"


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("FACEVAULT_ADMIN_PIN", PIN)
    monkeypatch.setattr(logs, "_PIN_FAIL_STATE", {})
    face = {"emb": A}
    wf = Workflow(Database(tmp_path / "app.db"), make_backend(face, {"ok": True}))
    wf.sessions = Sessions()
    wf.register("asha")
    face["emb"] = B
    wf.register("ravi")
    return wf, face, AdminView(wf, wf.log.verify_admin_pin(PIN, session_id="tab"), "tab")


def test_everything_needs_the_admin_pin(setup):
    wf, _, view = setup
    for token, tab in ((None, "tab"), ("made up", "tab"), (view._who["admin_token"], "another tab")):
        nobody = AdminView(wf, token, tab)
        for ask in (nobody.users, nobody.overview, nobody.registrations, nobody.times, nobody.active, nobody.rows,
                    lambda: nobody.delete_user("asha", "asha")):
            with pytest.raises(logs.AdminAccessError):
                ask()
    wf.log.revoke_admin_token(view._who["admin_token"], session_id="tab")
    with pytest.raises(logs.AdminAccessError):
        view.overview()
    assert len(wf.db.list_users()) == 2


def test_numbers_cover_all_accounts(setup, tmp_path):
    wf, face, view = setup
    note = tmp_path / "ravi.txt"
    note.write_bytes(b"what is inside")
    locked = wf.lock("ravi", note)
    copy = wf.open_item("ravi", locked)
    with pytest.raises(Exception):
        wf.authenticate("asha")                       # Ravi's face on Asha's account
    with pytest.raises(Exception):
        wf.register("somebody")                       # a second account with the same face
    uid = wf.db.get_user("ravi")["id"]
    wf.sessions.start("ravi", (uid, b"k" * 32))
    now = view.overview()
    assert (now["users"], now["locked"], now["unlocked"], now["open"], now["auth_failed"]) == (2, 1, 1, 1, 1)
    assert now["auth_ok"] == 2 and [a["username"] for a in now["active"]] == ["ravi"]
    people = {u["username"]: u for u in view.users()}
    assert people["ravi"]["online"] and people["ravi"]["files"] == 1 and people["ravi"]["open"] == 1
    assert not people["asha"]["online"] and people["asha"]["failed"] == 1
    assert [(r["username"], r["event"]) for r in view.registrations()] == [
        ("somebody", "REGISTER_FAIL"), ("ravi", "REGISTER"), ("asha", "REGISTER")]
    assert view.times()["check"][0] == 3
    everything = str([now, people, view.registrations(), view.rows()])
    assert "what is inside" not in everything and "helper" not in everything and "kkkk" not in everything
    wf.items.close(copy)


def test_deleting_an_account_logs_it_out(setup):
    wf, _, view = setup
    uid = wf.db.get_user("asha")["id"]
    ticket = wf.sessions.start("asha", (uid, b"k" * 32))
    view.delete_user("asha", "asha")
    assert wf.sessions.login(ticket, "asha") is None and wf.db.get_user("asha") is None
    assert view.registrations()[0]["event"] == "USER_DELETED"
    assert any(r["event"] == "REGISTER" and r["username"] == "asha" for r in view.registrations())


def _row(n, event, minutes, who="asha", detail="", status="Failed"):
    return {"id": n, "ts": 1_000_000 + 60 * minutes, "user_id": {"asha": 1, "ravi": 2}.get(who), "username": who,
            "event": event, "detail": detail, "status": status}


def test_what_counts_as_suspicious():
    calm = [_row(1, "UNLOCK_FAIL", 0), _row(2, "UNLOCK_FAIL", 30), _row(3, "PASSWORD_FAIL", 60),
            _row(4, "UNLOCK_FAIL", 61, "ravi"), _row(5, "AUTH_OK", 62, status="Success"),
            _row(6, "FACE_NOT_DETECTED", 62), _row(7, "LOCK_FAIL", 62, detail="plan.txt: empty file (0 bytes)")]
    assert suspicious(calm) == []
    many = suspicious([_row(1, "UNLOCK_FAIL", 0), _row(2, "PASSWORD_FAIL", 1), _row(3, "PASSWORD_FAIL", 4)])
    assert [(f["title"], f["detail"]) for f in many] == [
        ("3 failed tries in 4 min", "1 x face check, 2 x wrong password")]
    others = suspicious([
        _row(1, "LOCKED_OUT", 0), _row(2, "REGISTER_FAIL", 20, "bob", "duplicate face blocked (uid=1)"),
        _row(3, "LIVENESS_FAIL", 40, detail="The face changed during the check"),
        _row(4, "REENROL", 60, detail="one more look: not the same person"),
        _row(5, "UNLOCK_FAIL", 80, "ravi", "a.txt: wrong key (tampered or another user's file)"),
        _row(6, "ADMIN_ACCESS_FAIL", 100, None, "invalid admin PIN"),
        _row(7, "ADMIN_ACCESS_FAIL", 101, None, "invalid admin PIN")])
    assert [f["title"] for f in others] == ["Wrong admin PIN", "File of somebody else", "New scan by another person",
                                            "The face changed during a check", "Second account with a known face",
                                            "Face check paused"]
    assert others[0]["detail"].endswith("(2 times)")


def test_wrong_face_while_locking_is_a_failed_check():
    assert failed_check(_row(1, "LOCK_FAIL", 0, detail="face mismatch (check=fuzzy+template, score=0.1)"))
    assert not failed_check(_row(1, "LOCK_FAIL", 0, detail="plan.txt: disk full"))
