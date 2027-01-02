"""Files that are open in their program: they lock again, keep changes, and survive crashes."""
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from app import open_items as module
from app.open_items import OpenItems
from crypto import keys
from crypto.file_lock import WrongKeyError, lock_file, read_locked
from crypto.folder_lock import lock_folder_archive, unlock_folder_archive
from storage.db import Database
from storage.logs import Logger

KEY = bytes(range(32))


class NoWindows:
    """Stands for app/auto_lock.py: nothing is shown or held unless a test says so."""
    def __init__(self):
        self.held, self.watched = set(), []

    def busy(self, path):
        return Path(path).name in self.held

    def shown(self, path):
        return False

    def watch(self, path, opener, lock, gone, already_open=False):
        self.watched.append((Path(path), lock, already_open))


@pytest.fixture
def box(tmp_path):
    db = Database(tmp_path / "data" / "app.db")
    uid = db.add_user("asha")
    return OpenItems(db, Logger(db), tmp_path / "open_items"), db, uid, tmp_path


def _locked(box, name="note.txt", content=b"first"):
    items, db, uid, tmp = box
    docs = tmp / "docs"
    docs.mkdir(exist_ok=True)
    plain = docs / name
    plain.write_bytes(content)
    locked, nonce = lock_file(plain, KEY)
    plain.unlink()
    db.add_locked_file(uid, name, str(locked), nonce)
    return locked, plain


def _open(box, locked, original):
    items, _, uid, _ = box
    return items.open(uid, "asha", KEY, locked, original)


def _nothing_left(box):
    items, db, _, _ = box
    assert db.list_open_items() == []
    assert [p for p in items.folder.rglob("*") if p.name != ".owner"] == []


def test_opens_a_private_copy_and_keeps_the_locked_file(box):
    locked, original = _locked(box)
    copy = _open(box, locked, original)
    assert copy.name == "note.txt" and copy.read_bytes() == b"first" and locked.exists() and not original.exists()
    assert _open(box, locked, original) == copy                     # twice: the same copy
    row = box[1].get_open_item(copy)
    assert KEY not in bytes(row["sealed_key"]) and box[0].key_of(row) == KEY
    if os.name != "nt":
        assert copy.parent.stat().st_mode & 0o077 == 0


def test_closing_without_changes_only_removes_the_copy(box):
    locked, original = _locked(box)
    before = locked.read_bytes()
    result = box[0].close(_open(box, locked, original))
    assert result == {"locked": locked, "changed": False, "extra": []} and locked.read_bytes() == before
    _nothing_left(box)


def test_changes_are_kept(box):
    locked, original = _locked(box)
    copy = _open(box, locked, original)
    copy.write_bytes(b"second, and longer")
    assert box[0].close(copy)["changed"]
    assert read_locked(locked, KEY) == b"second, and longer"
    _nothing_left(box)
    assert box[0].close(copy) is None                                # the watcher and the button at once
    assert [Path(r["locked_path"]) for r in box[1].list_locked_files(box[2])] == [locked]


def test_program_still_holds_the_file(box, monkeypatch):
    locked, original = _locked(box)
    copy = _open(box, locked, original)
    copy.write_bytes(b"second")
    real = os.rename

    def refused(a, b):
        if Path(a) == copy:
            raise PermissionError("in use")
        real(a, b)
    monkeypatch.setattr(module.os, "rename", refused)
    with pytest.raises(PermissionError):
        box[0].close(copy)
    assert copy.read_bytes() == b"second" and read_locked(locked, KEY) == b"first"
    monkeypatch.setattr(module.os, "rename", real)
    box[0].close(copy)
    assert read_locked(locked, KEY) == b"second"


def test_full_disk_loses_nothing(box, monkeypatch):
    locked, original = _locked(box)
    copy = _open(box, locked, original)
    copy.write_bytes(b"second")
    real = module.lock_file
    monkeypatch.setattr(module, "lock_file", lambda *a: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(OSError):
        box[0].close(copy)
    assert copy.read_bytes() == b"second" and read_locked(locked, KEY) == b"first"
    assert not list(locked.parent.glob(".facevault*"))
    monkeypatch.setattr(module, "lock_file", real)
    assert box[0].close(copy)["changed"]


def test_saved_with_another_name_is_locked_too_and_temporary_files_are_not(box):
    locked, original = _locked(box)
    copy = _open(box, locked, original)
    copy.with_name("note v2.txt").write_bytes(b"saved as")
    copy.with_name("~$note.docx").write_bytes(b"word's own")
    extra = box[0].close(copy)["extra"]
    assert [p.name for p in extra] == ["note v2.txt.locked"] and read_locked(extra[0], KEY) == b"saved as"
    assert len(box[1].list_locked_files(box[2])) == 2
    _nothing_left(box)


def test_locked_file_was_deleted_or_moved_meanwhile(box):
    locked, original = _locked(box)
    copy = _open(box, locked, original)
    locked.unlink()
    box[0].close(copy)                                              # unchanged, but it must not disappear
    assert read_locked(locked, KEY) == b"first"


def test_folder_is_gone_when_the_usb_stick_was_pulled_out(box):
    locked, original = _locked(box)
    copy = _open(box, locked, original)
    copy.write_bytes(b"second")
    locked.unlink()
    locked.parent.rmdir()
    place = box[0].close(copy)["locked"]
    assert place.parent.name == "kept_files" and read_locked(place, KEY) == b"second"


def test_somebody_elses_file_in_that_place_is_not_replaced(box):
    locked, original = _locked(box)
    copy = _open(box, locked, original)
    copy.write_bytes(b"second")
    original.write_bytes(b"theirs")
    lock_file(original, b"\x09" * 32)
    place = box[0].close(copy)["locked"]
    assert place.name == "note (2).txt.locked" and read_locked(place, KEY) == b"second"
    assert read_locked(locked, b"\x09" * 32) == b"theirs"


def test_wrong_key_leaves_nothing_behind(box):
    locked, original = _locked(box)
    with pytest.raises(WrongKeyError):
        box[0].open(box[2], "asha", b"\x01" * 32, locked, original)
    _nothing_left(box)


def test_folder_opens_and_locks_with_changes(box):
    items, db, uid, tmp = box
    album = tmp / "docs" / "album"
    (album / "sub").mkdir(parents=True)
    (album / "sub" / "a.txt").write_text("one")
    locked, nonce, _ = lock_folder_archive(album, KEY)
    db.add_locked_file(uid, "album", str(locked), nonce)
    import shutil
    shutil.rmtree(album)
    copy = _open(box, locked, album)
    (copy / "sub" / "b.txt").write_text("two")
    assert items.close(copy)["changed"]
    _nothing_left(box)
    out = unlock_folder_archive(locked, KEY, out_dir=str(tmp / "out"))
    assert {p.name for p in out.rglob("*.txt")} == {"a.txt", "b.txt"}


def test_leave_it_unlocked(box):
    locked, original = _locked(box)
    copy = _open(box, locked, original)
    copy.write_bytes(b"second")
    original.write_bytes(b"another file with this name")
    target = box[0].keep_unlocked(copy)
    assert target.name == "note (unlocked).txt" and target.read_bytes() == b"second"
    assert not locked.exists() and box[1].list_locked_files(box[2]) == []
    _nothing_left(box)


# ---------- crashes ----------
def _restart(box):
    """A new FaceVault with the same database and folder."""
    items, db, uid, tmp = box
    db.close()
    fresh = Database(db.path)
    return OpenItems(fresh, Logger(fresh), items.folder), fresh, uid, tmp


def test_after_a_crash_changes_are_locked_without_the_person(box):
    locked, original = _locked(box)
    _open(box, locked, original).write_bytes(b"typed before the crash")
    box = _restart(box)
    done = box[0].recover(NoWindows())
    assert [d["changed"] for d in done] == [True] and read_locked(locked, KEY) == b"typed before the crash"
    _nothing_left(box)


@pytest.mark.parametrize("step", ["while opening", "after locking"])
def test_crash_in_the_middle(box, step, monkeypatch):
    locked, original = _locked(box)
    copy = _open(box, locked, original)
    if step == "while opening":                       # written down, but the copy is only half there
        copy.write_bytes(b"fi")
        box[1]._conn.execute("UPDATE open_items SET fingerprint = x''")
        box[1]._conn.commit()
        expected = b"first"
    else:                                             # the new locked file is in place, the copy not yet removed
        copy.write_bytes(b"second")
        monkeypatch.setattr(box[0], "_remove", lambda c: (_ for _ in ()).throw(OSError("power cut")))
        with pytest.raises(OSError):
            box[0].close(copy)
        assert copy.with_name("note.txt.closing").exists()
        expected = b"second"
    box = _restart(box)
    box[0].recover(NoWindows())
    assert read_locked(locked, KEY) == expected
    _nothing_left(box)


def test_still_open_in_its_program_after_a_restart(box):
    locked, original = _locked(box)
    copy = _open(box, locked, original)
    box, auto = _restart(box), NoWindows()
    auto.held.add("note.txt")
    assert box[0].recover(auto) == [] and copy.exists()
    path, lock, already_open = auto.watched[0]
    assert path == copy and already_open
    lock()
    _nothing_left(box)


def test_one_file_that_fails_does_not_stop_the_others(box, monkeypatch):
    bad, good = _open(box, *_locked(box, "bad.txt")), _open(box, *_locked(box, "good.txt"))
    close = box[0].close
    monkeypatch.setattr(box[0], "close", lambda p: close(p) if p != bad else (_ for _ in ()).throw(ValueError("x")))
    box[0].recover(NoWindows())
    assert bad.exists() and not good.exists()
    assert any(r["event"] == "APP_ERROR" for r in box[0].log.recent(5))


def test_only_one_process_looks_after_the_files(box):
    other = OpenItems(box[1], box[0].log, box[0].folder)
    assert box[0].claim() and not other.claim()
    box[0].release()
    assert other.claim()
    other.release()


def test_guard_locks_what_is_open_when_facevault_is_killed(box):
    """Two real processes: one opens a file and is killed, the guard it started does the rest."""
    locked, original = _locked(box)
    items, db, uid, tmp = box
    script = f"""
import sys, time
from pathlib import Path
from crypto import keys
from storage.db import Database
from storage.logs import Logger
from app.open_items import OpenItems
keys.DEVICE_KEY_PATH = Path({str(tmp / 'data' / 'device.key')!r})
db = Database({db.path!r})
items = OpenItems(db, Logger(db), {str(items.folder)!r}, guard=True)
items.claim()
copy = items.open({uid}, "asha", bytes(range(32)), {str(locked)!r}, {str(original)!r})
copy.write_bytes(b"typed before it was killed")
print(copy, flush=True)
time.sleep(60)
"""
    root = Path(__file__).resolve().parents[1]
    first = subprocess.Popen([sys.executable, "-c", script], stdout=subprocess.PIPE, text=True,
                             cwd=tmp, env={**os.environ, "PYTHONPATH": str(root)})
    copy = Path(first.stdout.readline().strip())
    assert copy.read_bytes() == b"typed before it was killed"
    time.sleep(1.5)
    assert copy.exists()                              # the guard leaves it alone while FaceVault runs
    first.kill()
    first.wait()
    end = time.time() + 30
    while copy.parent.exists() and time.time() < end:
        time.sleep(0.2)
    assert not copy.parent.exists() and read_locked(locked, KEY) == b"typed before it was killed"
