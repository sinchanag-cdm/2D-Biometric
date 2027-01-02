"""Backup password rules, locking again without a face, and the watcher (made-up windows)."""
import string
import threading
import time

import pytest

from app import workflow as wfm
from app.auto_lock import PROBLEM, WAITING, AutoLock
from app.viewer_watch import Window
from crypto import backup_password
from crypto.file_lock import WrongKeyError
from storage.db import Database
from tests.test_workflow import A, make_backend


GOOD = "aB3$xy"


@pytest.fixture
def wf():
    flow = wfm.Workflow(Database(":memory:"), make_backend({"emb": A}, {"ok": True}))
    flow.register("asha")
    flow.set_password("asha", flow.new_login, GOOD)
    return flow


def test_password_shape():
    seen = {backup_password.suggest() for _ in range(300)}
    assert len(seen) > 295
    for p in seen:
        assert len(p) == 6 and not backup_password.problem(p)
        assert any(c in string.ascii_letters for c in p)
        assert any(c in string.digits for c in p)
        assert any(not c.isalnum() for c in p)


def test_password_gives_the_same_key_as_the_face_and_is_not_stored(wf):
    password = GOOD
    assert wf.authenticate("asha", password) == wf.authenticate("asha")
    row = wf.db.get_backup(wf.db.get_user("asha")["id"])
    assert all(password.encode() not in bytes(row[c]) for c in ("salt", "wrapped"))


def test_password_is_bound_to_this_laptop_and_user():
    key = b"k" * 32
    salt, wrapped = backup_password.wrap(key, "aB3$xy", 1)
    assert backup_password.unwrap("aB3$xy", salt, wrapped, 1) == key
    for password, user in (("aB3$xY", 1), ("aB3$xy", 2)):
        with pytest.raises(WrongKeyError):
            backup_password.unwrap(password, salt, wrapped, user)


def test_five_wrong_passwords_lock_the_password_but_not_the_face(wf):
    good, now = GOOD, [time.time()]
    wf.clock = lambda: now[0]
    for _ in range(5):
        with pytest.raises(wfm.PasswordError, match="Wrong"):
            wf.authenticate("asha", "nope1!")
    with pytest.raises(wfm.PasswordError, match="Too many"):
        wf.authenticate("asha", good)
    wf.authenticate("asha")
    now[0] += wfm.PASSWORD_LOCKOUT_SECONDS + 1
    wf.authenticate("asha", good)


def _unlocked(wf, tmp_path, data=b"one"):
    f = tmp_path / "a.txt"
    f.write_bytes(data)
    return wf.unlock("asha", wf.lock("asha", f), f)


def test_relock_keeps_changes_and_needs_no_face(wf, tmp_path):
    f = _unlocked(wf, tmp_path)
    f.write_bytes(b"two")
    wf.backend.get_embedding = None             # a face check would crash
    locked = wf.relock(f)
    assert not f.exists() and not wf.can_relock(f)
    assert wf.relock(f) is None
    assert wf.unlock("asha", locked, f, password=GOOD).read_bytes() == b"two"


def test_file_in_use_stays_as_it_was(wf, tmp_path, monkeypatch):
    f = _unlocked(wf, tmp_path)
    real = type(f).unlink

    def _in_use(self, *a, **kw):
        if self == f:
            raise PermissionError("in use")
        return real(self, *a, **kw)
    monkeypatch.setattr(type(f), "unlink", _in_use)
    with pytest.raises(PermissionError):
        wf.relock(f)
    assert f.read_bytes() == b"one" and not (tmp_path / "a.txt.locked").exists()
    assert wf.can_relock(f) and not wf.db.list_locked_files(wf.db.get_user("asha")["id"])


def test_an_existing_locked_file_is_never_replaced(wf, tmp_path):
    f = _unlocked(wf, tmp_path)
    other = tmp_path / "a.txt.locked"
    other.write_bytes(b"something else")
    for again in (lambda: wf.relock(f), lambda: wf.lock("asha", f)):
        with pytest.raises(FileExistsError):
            again()
    assert other.read_bytes() == b"something else" and f.read_bytes() == b"one"


# ---------- the watcher ----------
class _Desk:
    """A made-up desktop."""
    def __init__(self):
        self.windows, self.held, self.calls = [], False, []
        self.done = threading.Event()
        self.auto = AutoLock(lambda: list(self.windows), lambda p: self.held, every=0.02)

    def watch(self, f, lock=None):
        def _lock():
            self.calls.append("lock")
            if lock:
                lock()
            self.done.set()
        self.auto.watch(f, lambda: self.windows.append(Window(1, f"{f.name} - Word", "winword.exe", True)),
                        _lock, lambda: (self.calls.append("gone"), self.done.set()))


def _until(check):
    end = time.time() + 8
    while not check():
        assert time.time() < end
        time.sleep(0.01)


def test_watcher_waits_until_the_program_lets_go(tmp_path):
    f = tmp_path / "a.docx"
    f.write_bytes(b"x")
    desk = _Desk()
    desk.held = True
    desk.watch(f)
    time.sleep(0.5)
    assert not desk.calls
    desk.windows.clear()
    _until(lambda: desk.auto.state(f)[0] == WAITING)
    assert not desk.calls
    desk.held = False
    assert desk.done.wait(8) and desk.calls == ["lock"]
    _until(lambda: desk.auto.state(f) is None)


def test_watcher_reports_a_problem_and_can_be_stopped(tmp_path):
    f = tmp_path / "a.docx"
    f.write_bytes(b"x")

    def _fail():
        raise FileExistsError("already there")
    desk = _Desk()
    desk.watch(f, _fail)
    time.sleep(0.3)
    desk.windows.clear()
    _until(lambda: desk.auto.state(f)[0] == PROBLEM)
    assert desk.auto.state(f)[1] == "already there"

    desk = _Desk()
    desk.watch(f)
    desk.auto.stop(f)
    desk.windows.clear()
    time.sleep(0.4)
    assert not desk.calls and desk.auto.state(f) is None


def test_watcher_forgets_a_file_that_was_deleted(tmp_path, monkeypatch):
    monkeypatch.setattr("app.auto_lock.GONE", 0.2)
    f = tmp_path / "a.docx"
    f.write_bytes(b"x")
    desk = _Desk()
    desk.watch(f)
    f.unlink()
    assert desk.done.wait(8) and desk.calls == ["gone"]


def test_bad_or_foreign_passwords_are_not_saved(wf):
    login = wf.authenticate("asha")
    for bad in ("", "aB3$x", "aB3$xyz", "abcdef", "ab12cd", "12$%34", "aB3 $x", "aé3$xy"):
        with pytest.raises(ValueError):
            wf.set_password("asha", login, bad)
    with pytest.raises(wfm.AuthError):
        wf.set_password("asha", (login[0], b"x" * 32), "zZ9@ab")
    assert wf.authenticate("asha", GOOD) == login


def test_new_scan_removes_the_password_of_the_old_one(wf):
    wf.reenroll("asha")
    assert not wf.has_backup("asha")


def test_database_from_the_earlier_version(tmp_path):
    import sqlite3
    path = tmp_path / "old.db"
    Database(path).close()
    c = sqlite3.connect(path)
    c.executescript("DROP TABLE backup_passwords; CREATE TABLE backup_passwords (user_id INTEGER PRIMARY KEY, "
                    "salt BLOB NOT NULL, wrapped BLOB NOT NULL, created_at REAL NOT NULL);"
                    "INSERT INTO users (id, username, created_at) VALUES (1, 'asha', 0);"
                    "INSERT INTO backup_passwords VALUES (1, x'00', x'00', 0);")
    c.close()
    flow = wfm.Workflow(Database(path), make_backend({"emb": A}, {"ok": True}))
    assert flow.has_backup("asha") and not flow.own_password("asha")


def test_shorter_check_only_for_the_person_who_is_logged_in(wf, tmp_path):
    seen = []
    wf.backend.prepare = seen.append
    login = wf.authenticate("asha")
    f = tmp_path / "a.txt"
    f.write_bytes(b"one")
    locked = wf.lock("asha", f, login=login)
    wf.view("asha", locked)
    wf.view("asha", locked, quick_login=login)
    wf.view("asha", locked, quick_login=(login[0], b"x" * 32))
    wf.view("asha", locked, quick_login=(login[0] + 1, login[1]))
    assert seen == ["check", "check", "open", "check", "check"]
