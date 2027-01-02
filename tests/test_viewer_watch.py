"""Files lock themselves again when the program that shows them is closed."""
from pathlib import Path

import pytest

from app.viewer_watch import CLOSED, HELD, OPEN, UNSURE, ViewerWatch, Window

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
