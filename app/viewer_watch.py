"""Notices when you have closed a file you opened from FaceLock, so it can lock itself.

There is no single Windows call for "is somebody still looking at this file?", so three
signs are used together. The file counts as open while ANY of them says so:

  1. a window has the file's name in its title       (Photos, Notepad, Word, browsers ...)
  2. the window that came up when we opened the file is still there
                                                     (Explorer, Media Player ...)
  3. another program holds the file                  (Word, Excel, Acrobat, VLC ...)

When the window with the name is gone, the file was closed, and it is locked right away.
Word needs some seconds to let go of a file after its window is gone, and Windows Photos can
keep one for minutes. That does not stop the locking (HELD): the app locks the contents in,
and deletes the opened copy when the program lets go of it.

One program window can also hold many files in tabs. If the window is still there but shows
something else, that is taken as closed too for programs that only SHOW files (browsers,
Photos, PDF readers). For any other program the timer from Settings is used, because the
tab may still have typing in it that was not saved.

ViewerWatch only decides. It gets the windows from list_windows(), so the tests can use
made-up windows. Everything that talks to Windows is at the bottom.
"""
import re
import sys
import time
from collections import namedtuple
from pathlib import Path

# hwnd: window number, title: its text, exe: program name such as "photos.exe",
# front: True for the window the user is working in
Window = namedtuple("Window", "hwnd title exe front")

OPEN, CLOSED, UNSURE = "open", "closed", "unsure"
HELD = "held"        # closed by the user, but a program without a window still holds the file

BROWSERS = {"chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "vivaldi.exe"}
PICKERS = {"openwith.exe"}               # Windows asking "How do you want to open this file?"

VIEWERS = BROWSERS | {"photos.exe", "microsoft.photos.exe", "acrobat.exe", "acrord32.exe",
                      "foxitpdfreader.exe", "sumatrapdf.exe", "vlc.exe", "wmplayer.exe",
                      "microsoft.media.player.exe", "i_view64.exe"}

PHOTOS = {"photos.exe", "microsoft.photos.exe"}     # keeps files after you close it

STARTING = 20        # seconds in which the program that shows the file may still come up
SETTLE = 6           # seconds in which a new window may still change its title
CLOSED_AFTER = 0.5   # the window must be gone this long
JUST_OPENED = 4      # in the first seconds a program may still swap its window ...
CLOSED_JUST_OPENED = 2     # ... so wait a little longer then
CLOSED_AFTER_LOGO = 8      # only a window without the file's name was seen (Word's logo)
TAB_CLOSED_AFTER = 1       # viewer still there, but it shows something else
DOC_CLOSED_AFTER = 2       # Word and others still there, but they let go of the file
REAL_USE = 5         # a virus scan also holds the file, but only for a moment


def _clean(title: str) -> str:
    return re.sub("[\u200e\u200f\u202a-\u202e\u2066-\u2069]", "", title).casefold()


class ViewerWatch:
    """Watches one opened file or folder. Make it BEFORE the file is opened, so that it
    knows which windows were already there."""

    def __init__(self, path: Path, names, windows, now=None):
        self.folder = Path(path).is_dir()
        self.before = {w.hwnd: w.title for w in windows}
        self.patterns = []
        self.set_names(names)
        self.shown = {}                  # hwnd -> when we first saw it showing the file
        self.front = None                # (hwnd, title, is_new) of a window without the name
        self.busy_since = None
        self.held = False                # does its program keep hold of it while it is open?
        self.photos = False              # is Windows Photos the one showing it?
        self.named = False               # did a window ever have the file's name in its title?
        self.why = ""                    # the last sign that was found, for the log
        self.seen = False                # was there ever a real sign of it being open?
        self.reopened(now)

    def reopened(self, now=None):
        """The file was sent to its program (again)."""
        now = time.time() if now is None else now
        self.started = self.last_open = now
        self.adopt_until = now + STARTING

    def set_names(self, names):
        """Names to look for in titles. Windows may hide the ending (.jpg), so the name
        without it counts too, unless it is so short that it would match anything."""
        words = set()
        for name in names:
            words.add(_clean(name))
            stem = _clean(Path(name).stem)
            if len(stem) >= 4 or not self.folder:
                words.add(stem)
        self.patterns = [re.compile(r"(?<!\w)" + re.escape(w) + r"(?!\w)") for w in words if w]

    def _has_name(self, title):
        title = _clean(title)
        return any(p.search(title) for p in self.patterns)

    def showing(self, windows) -> list:
        """The windows with the file's name in their title."""
        return [w for w in windows
                if self._has_name(w.title) and self.before.get(w.hwnd) != w.title]

    def check(self, windows, is_busy, now=None):
        """OPEN, CLOSED or UNSURE. is_busy() says if another program holds the file."""
        now = time.time() if now is None else now
        alive = {w.hwnd: w for w in windows}

        named = self.showing(windows)
        if named:
            for w in named:
                self.shown.setdefault(w.hwnd, now)
            self.photos = all(w.exe in PHOTOS for w in named)
            self.front, self.named = None, True
            # while it starts, stay out of the way of the program that is opening the file
            if not self.held and now - self.started > 2:
                self._holding(is_busy, now, 2)
            return self._open(now, "window with the name: " + named[0].exe)

        self._adopt(windows, now)
        if self.front is not None:
            hwnd, title, is_new = self.front
            w = alive.get(hwnd)
            if w is not None and (w.title == title or (is_new and w.exe not in BROWSERS)):
                return self._open(now, "window that came up: " + w.exe)

        left = [alive[h] for h in self.shown if h in alive]
        if self.folder and any(w.exe == "explorer.exe" and w.hwnd not in self.before
                               for w in left):
            return self._open(now, "inside the folder")

        gone = now - self.last_open
        if self._holding(is_busy, now):
            self.why = "a program holds the file"
            if self.photos and all(w.exe in PHOTOS for w in left):
                return HELD if gone >= CLOSED_AFTER else OPEN
            if self.named and not left:             # its window is gone, so the user closed it
                return HELD if gone >= CLOSED_AFTER else OPEN
            self.last_open = now
            return OPEN
        if not self.seen:
            self.why = "no sign of it being open"
            return UNSURE
        if left and not self.held:                  # same window, but it shows something else
            self.why = "other contents in: " + left[0].exe
            if all(w.exe in VIEWERS for w in left):
                return CLOSED if gone >= TAB_CLOSED_AFTER else OPEN
            return UNSURE
        self.why = "window gone"
        if left:
            wait = DOC_CLOSED_AFTER                 # it also lets go for a moment while saving
        elif self.named:
            wait = CLOSED_JUST_OPENED if now - self.started < JUST_OPENED else CLOSED_AFTER
        else:
            wait = CLOSED_AFTER_LOGO if now - self.started < STARTING else CLOSED_AFTER
        return CLOSED if gone >= wait else OPEN

    def _open(self, now, why):
        self.seen, self.last_open, self.why = True, now, why
        return OPEN

    def _holding(self, is_busy, now, long_enough=REAL_USE) -> bool:
        if not is_busy():
            self.busy_since = None
            return False
        if self.busy_since is None:
            self.busy_since = now
        if now - self.busy_since >= long_enough:
            self.held = self.seen = True
        return True

    def _adopt(self, windows, now):
        """Just after opening: the window in front that is new, or that changed its title,
        is the one showing the file, even if the file's name is not in its title (a browser
        shows the title written inside a PDF instead, a moment after the name)."""
        alive = {w.hwnd for w in windows}
        for w in windows:
            if not w.front or self.before.get(w.hwnd) == w.title:
                continue
            if w.hwnd in self.shown:
                if now - self.shown[w.hwnd] > SETTLE:
                    continue
            elif self.named or now > self.adopt_until or any(h in alive for h in self.shown):
                # (once the name was seen, a window you open next has nothing to do with it)
                continue
            if w.exe in PICKERS:                    # the real program comes after this
                self.adopt_until = now + STARTING
                continue
            self.front = (w.hwnd, w.title, w.hwnd not in self.before)
            self.photos = w.exe in PHOTOS
            self.shown.setdefault(w.hwnd, now)


# ------------------------------------------------------------------ asking Windows
IS_WINDOWS = sys.platform.startswith("win")
# the desktop, taskbar and start menu are windows too, but never show a file
_SYSTEM_WINDOWS = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd",
                   "XamlExplorerHostIslandWindow", "MultitaskingViewFrame"}
_SYSTEM_PROGRAMS = {"searchhost.exe", "startmenuexperiencehost.exe", "shellexperiencehost.exe",
                    "textinputhost.exe", "lockapp.exe"}
_api = None


def _load_api():
    """The Windows functions, with their argument types (needed on 64-bit)."""
    global _api
    if _api is None:
        import ctypes
        from ctypes import wintypes as t

        user, kernel = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32", use_last_error=True)
        callback = ctypes.WINFUNCTYPE(t.BOOL, t.HWND, t.LPARAM)
        for fn, result, args in [
            (user.EnumWindows, t.BOOL, [callback, t.LPARAM]),
            (user.IsWindowVisible, t.BOOL, [t.HWND]),
            (user.GetWindowTextW, ctypes.c_int, [t.HWND, t.LPWSTR, ctypes.c_int]),
            (user.GetClassNameW, ctypes.c_int, [t.HWND, t.LPWSTR, ctypes.c_int]),
            (user.GetForegroundWindow, t.HWND, []),
            (user.IsIconic, t.BOOL, [t.HWND]),
            (user.GetWindowThreadProcessId, t.DWORD, [t.HWND, ctypes.POINTER(t.DWORD)]),
            (kernel.OpenProcess, t.HANDLE, [t.DWORD, t.BOOL, t.DWORD]),
            (kernel.QueryFullProcessImageNameW, t.BOOL,
             [t.HANDLE, t.DWORD, t.LPWSTR, ctypes.POINTER(t.DWORD)]),
            (kernel.CloseHandle, t.BOOL, [t.HANDLE]),
            (kernel.CreateFileW, t.HANDLE,
             [t.LPCWSTR, t.DWORD, t.DWORD, t.LPVOID, t.DWORD, t.DWORD, t.HANDLE]),
        ]:
            fn.restype, fn.argtypes = result, args
        try:
            cloaked = ctypes.WinDLL("dwmapi").DwmGetWindowAttribute
            cloaked.restype = ctypes.c_long
            cloaked.argtypes = [t.HWND, t.DWORD, t.LPVOID, t.DWORD]
        except (OSError, AttributeError):
            cloaked = None
        _api = (ctypes, t, user, kernel, callback, cloaked)
    return _api


def _exe_of(pid: int) -> str:
    ctypes, t, _user, kernel, _callback, _cloaked = _load_api()
    process = kernel.OpenProcess(0x1000, False, pid)        # PROCESS_QUERY_LIMITED_INFORMATION
    if not process:
        return ""
    try:
        size = t.DWORD(1024)
        text = ctypes.create_unicode_buffer(size.value)
        ok = kernel.QueryFullProcessImageNameW(process, 0, text, ctypes.byref(size))
        return text.value.replace("/", "\\").rsplit("\\", 1)[-1].lower() if ok else ""
    finally:
        kernel.CloseHandle(process)


def facelock_runs(pid: int) -> bool:
    """Is the FaceLock that opened a file still running? (There can be two of them: one
    more starts when you double-click a .locked file.)"""
    import os
    if IS_WINDOWS:
        return pid != os.getpid() and _exe_of(pid).startswith("python")
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return pid != os.getpid()


def list_windows() -> list:
    """Every window with a title, except FaceLock's own. Empty if this is not Windows."""
    if not IS_WINDOWS:
        return []
    import os
    ctypes, t, user, _kernel, callback, cloaked = _load_api()
    found, exes, front = [], {}, user.GetForegroundWindow()

    def look(hwnd, _):
        if not user.IsWindowVisible(hwnd):
            return True
        text = ctypes.create_unicode_buffer(512)
        if not user.GetWindowTextW(hwnd, text, 512):
            return True
        kind = ctypes.create_unicode_buffer(128)
        user.GetClassNameW(hwnd, kind, 128)
        if kind.value in _SYSTEM_WINDOWS:
            return True
        pid = t.DWORD(0)
        user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value == os.getpid():
            return True
        if pid.value not in exes:
            exes[pid.value] = _exe_of(pid.value)
        exe = exes[pid.value]
        if cloaked and not user.IsIconic(hwnd):              # minimised is not closed
            # Photos and store apps only hide their window when you close it, and Windows
            # still calls it visible. (2 = hidden by Windows itself, which for a normal
            # program just means that it is on another desktop.)
            hidden = t.DWORD(0)
            store = (exe in VIEWERS - BROWSERS or kind.value in
                     ("ApplicationFrameWindow", "Windows.UI.Core.CoreWindow"))
            if cloaked(hwnd, 14, ctypes.byref(hidden), 4) == 0 and (
                    hidden.value & 5 or (hidden.value and store)):
                return True
        if exe not in _SYSTEM_PROGRAMS:
            found.append(Window(hwnd, text.value, exe, hwnd == front))
        return True

    user.EnumWindows(callback(look), 0)
    return found


def file_is_busy(path) -> bool:
    """True if any other program has the file open. Nothing is changed or renamed."""
    if not IS_WINDOWS:
        return False
    ctypes, _t, _user, kernel, _callback, _cloaked = _load_api()
    # ask to read it while sharing it with nobody: refused if someone else has it open
    handle = kernel.CreateFileW(str(path), 0x80000000, 0, None, 3, 0, None)
    if handle is None or handle == ctypes.c_void_p(-1).value:
        return ctypes.get_last_error() in (32, 33)          # sharing / lock violation
    kernel.CloseHandle(handle)
    return False
