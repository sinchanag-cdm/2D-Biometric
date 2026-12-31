"""Files lock themselves again when the program that shows them is closed."""
from pathlib import Path

import pytest

import app.workflow as w
from app.viewer_watch import CLOSED, HELD, OPEN, UNSURE, ViewerWatch, Window
from tests.test_workflow import setup

OTHER = Window(1, "Inbox - Google Chrome", "chrome.exe", False)


def win(hwnd, title, exe="photos.exe", front=True):
    return Window(hwnd, title, exe, front)


class Clock:
    """Runs check() once a second, like the app does."""

    def __init__(self, path, before=(OTHER,), names=None):
        self.now = 1000
        self.watch = ViewerWatch(path, names or [Path(path).name], list(before), self.now)

    def run(self, seconds, *windows, busy=False):
        out = []
        for _ in range(seconds):
            self.now += 1
            out.append(self.watch.check(list(windows), lambda: busy, self.now))
        return out


@pytest.mark.parametrize("title,exe", [
    ("photo.jpg \u200e- Photos", "photos.exe"),
    ("Photos - photo.jpg", "applicationframehost.exe"),
    ("*photo - Notepad", "notepad.exe"),                 # endings hidden, not saved yet
])
def test_locks_soon_after_the_window_is_closed(title, exe):
    c = Clock("photo.jpg")
    assert set(c.run(300, OTHER, win(5, title, exe))) == {OPEN}      # looking for 5 minutes
    assert CLOSED in c.run(4, OTHER)


def test_program_that_starts_slowly_with_a_logo_window():
    c = Clock("notes.docx")
    assert CLOSED not in c.run(4, OTHER)
    assert CLOSED not in c.run(4, OTHER, win(5, "Opening - Word", "winword.exe"))
    assert CLOSED not in c.run(5, OTHER)
    assert set(c.run(60, OTHER, win(6, "notes.docx - Word", "winword.exe"), busy=True)) == {OPEN}
    assert CLOSED in c.run(4, OTHER)


def test_viewer_without_the_name_in_its_title():
    c = Clock("song.mp3")
    assert set(c.run(100, OTHER, win(5, "Media Player"))) == {OPEN}
    assert CLOSED in c.run(4, OTHER)


def test_pdf_tab_with_its_own_title_in_a_browser_that_was_open():
    c = Clock("scan.pdf")
    c.run(2, win(1, "scan.pdf - Google Chrome", "chrome.exe"))
    assert set(c.run(200, win(1, "Yearly report - Google Chrome", "chrome.exe"))) == {OPEN}
    after = c.run(20, OTHER)                              # the tab was closed
    assert CLOSED in after[:2]


def test_other_tab_in_an_editor_uses_the_timer_not_the_lock():
    c = Clock("notes.txt")
    c.run(30, OTHER, win(5, "notes.txt - Notepad", "notepad.exe"))
    assert set(c.run(60, OTHER, win(5, "todo.txt - Notepad", "notepad.exe"))) == {UNSURE}


def test_photo_locks_one_second_after_closing_even_if_photos_keeps_the_file():
    for busy, answer in [(False, CLOSED), (True, HELD)]:
        c = Clock("photo.jpg")
        c.run(30, OTHER, win(5, "photo.jpg - Photos"), busy=busy)
        assert answer in c.run(2, OTHER, busy=busy)                     # window gone
        c = Clock("photo.jpg")
        c.run(30, OTHER, win(5, "Photos"), busy=busy)                   # name not in the title
        assert answer in c.run(2, OTHER, busy=busy)


def test_quick_look_then_another_program():
    """Closed after 3 seconds, then the Snipping Tool or a chat page comes to the front."""
    c = Clock("photo.jpg")
    c.run(3, OTHER, win(5, "photo.jpg - Photos"))
    assert CLOSED in c.run(4, win(1, "(1) Inbox - Google Chrome", "chrome.exe"),
                           win(8, "Snipping Tool", "snippingtool.exe"))


def test_word_is_locked_at_once_even_if_it_holds_the_file_a_bit_longer():
    c = Clock("a.docx")
    word = win(5, "a.docx - Word", "winword.exe")
    c.run(30, OTHER, word, busy=True)
    assert c.run(1, OTHER, busy=True) == [HELD]
    assert c.watch.showing([OTHER, word]) and not c.watch.showing([OTHER])


def test_document_closed_but_the_program_stays_open():
    c = Clock("a.pdf")
    c.run(30, OTHER, win(5, "a.pdf - Adobe Acrobat", "acrobat.exe"), busy=True)
    assert CLOSED in c.run(5, OTHER, win(5, "Adobe Acrobat", "acrobat.exe"))


def test_virus_scan_does_not_count_as_opening_and_closing():
    c = Clock("photo.jpg")
    c.run(3, OTHER, busy=True)
    assert set(c.run(60, OTHER)) == {UNSURE}


def test_windows_that_were_already_there_do_not_count():
    same = win(7, "photo.jpg - Paint", "mspaint.exe", front=False)
    c = Clock("photo.jpg", before=(OTHER, same))
    c.run(20, OTHER, same, win(5, "photo.jpg - Photos"))
    assert CLOSED in c.run(5, OTHER, same)


def test_choosing_a_program_first():
    c = Clock("x.abc")
    c.run(60, OTHER, win(5, "Pick an app", "openwith.exe"))
    assert CLOSED not in c.run(6, OTHER)
    c.run(20, OTHER, win(6, "Some viewer", "viewer.exe"))
    assert CLOSED in c.run(9, OTHER)


def test_folder_stays_open_while_looking_inside(tmp_path):
    folder = tmp_path / "trip"
    folder.mkdir()
    c = Clock(folder, names=["trip", "beach.jpg"])
    c.run(30, OTHER, win(5, "trip - File Explorer", "explorer.exe"))
    assert set(c.run(60, OTHER, win(5, "day 2 - File Explorer", "explorer.exe"))) == {OPEN}
    assert set(c.run(30, OTHER, win(6, "beach.jpg - Photos"))) == {OPEN}    # Explorer closed
    assert CLOSED in c.run(5, OTHER)


# ---------- nothing is lost when a file is still in use ----------
@pytest.fixture
def opened(tmp_path, monkeypatch):
    monkeypatch.setattr(w, "OPEN_DIR", tmp_path / "open")
    wf, *_ = setup(tmp_path)
    folder = tmp_path / "docs"
    folder.mkdir()
    for name in "abc":
        (folder / f"{name}.txt").write_text(name)
    locked = wf.lock("alice", folder, delete_original=True)
    return wf, locked, wf.open_locked("alice", locked)


def test_folder_in_use_loses_no_files(opened, monkeypatch):
    wf, locked, item = opened
    real = w.os.rename

    def in_use(a, b):
        raise PermissionError(13, "in use")

    monkeypatch.setattr(w.os, "rename", in_use)            # what Windows does
    with pytest.raises(PermissionError):
        wf.close_opened(item)
    assert len(list(item.opened_path.iterdir())) == 3 and not item.saved
    monkeypatch.setattr(w.os, "rename", real)
    wf.close_opened(item)
    assert not item.work_dir.exists()
    assert len(list(wf.open_locked("alice", locked).opened_path.iterdir())) == 3


def test_failed_save_keeps_the_opened_copy_in_place(opened, monkeypatch):
    wf, _locked, item = opened
    path = item.opened_path
    monkeypatch.setattr(w, "write_safely", lambda *a: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(OSError):
        wf.close_opened(item)
    assert item.opened_path == path and len(list(path.iterdir())) == 3


def test_leftover_copy_never_overwrites_what_was_saved(opened, monkeypatch):
    wf, locked, item = opened
    real = w.shutil.rmtree

    def half(path, *a, **k):
        if Path(path) == item.work_dir and not a and not k:
            (item.opened_path / "a.txt").unlink()
            raise PermissionError(13, "in use")
        return real(path, *a, **k)

    monkeypatch.setattr(w.shutil, "rmtree", half)
    with pytest.raises(PermissionError):
        wf.close_opened(item)
    monkeypatch.setattr(w.shutil, "rmtree", real)
    wf.close_opened(item)                                  # the next try
    assert len(list(wf.open_locked("alice", locked).opened_path.iterdir())) == 3


# ---------- a program without a window still holds the file ----------
def no_rename(monkeypatch):
    def in_use(a, b):
        raise PermissionError(13, "in use")
    monkeypatch.setattr(w.os, "rename", in_use)


def reopen(wf, locked):
    return {p.name: p.read_text() for p in wf.open_locked("alice", locked).opened_path.iterdir()}


@pytest.mark.parametrize("edit_later", [False, True])
def test_held_copy_is_locked_in_first_and_deleted_later(opened, monkeypatch, edit_later):
    wf, locked, item = opened
    real = w.os.rename
    (item.opened_path / "a.txt").write_text("edited")
    no_rename(monkeypatch)
    wf.save_while_held(item)
    with pytest.raises(PermissionError):
        wf.finish_held(item)
    assert len(list(item.opened_path.iterdir())) == 3            # nothing half deleted
    if edit_later:
        (item.opened_path / "a.txt").write_text("edited again")
    monkeypatch.setattr(w.os, "rename", real)
    wf.finish_held(item)
    assert list(w.OPEN_DIR.iterdir()) == []
    assert reopen(wf, locked) == {"a.txt": "edited again" if edit_later else "edited",
                                  "b.txt": "b", "c.txt": "c"}


def test_next_start_deletes_copies_without_changes(opened, monkeypatch):
    wf, locked, item = opened
    monkeypatch.setattr(w, "facelock_runs", lambda pid: True)
    assert wf.clean_leftovers() == [] and item.opened_path.exists()   # open in another window
    monkeypatch.setattr(w, "facelock_runs", lambda pid: False)
    (item.opened_path / "a.txt").write_text("not saved yet")
    assert wf.clean_leftovers() == [item.work_dir] and item.opened_path.exists()
    wf.save_while_held(item)
    assert wf.clean_leftovers() == []
    assert list(w.OPEN_DIR.iterdir()) == []


def test_copy_without_a_note_is_kept_and_reported(opened):
    wf, _locked, item = opened
    wf._marker(item.work_dir).unlink()
    assert wf.clean_leftovers() == [item.work_dir] and item.opened_path.exists()
