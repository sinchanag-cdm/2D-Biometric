"""Locks a file again by itself when you close it.

watch() is called at the moment a file is unlocked. It opens the file in its program, and a
small background thread then asks app/viewer_watch.py every half second if it is still open.
When it was closed, `lock` is called. If a program still holds the file (Windows Photos can do
that for minutes), the thread keeps trying and the file is locked when the program lets go.

It runs as long as FaceVault runs (the black window), also after logging out.
"""
import logging
import os
import threading
import time
from pathlib import Path

from app.viewer_watch import CLOSED, HELD, OPEN, ViewerWatch, file_is_busy, list_windows

EVERY = 0.5             # seconds between two looks
NO_SIGN = 180           # never seen open, or an editor shows another tab: lock after this long
GONE = 15               # the file itself is missing this long: it was moved or deleted
MAX_NAMES = 300         # files in a folder whose names are looked for in window titles

WATCHING, WAITING, PROBLEM = "watching", "waiting", "problem"
_log = logging.getLogger(__name__)


def _files_in(path: Path) -> list:
    if not path.is_dir():
        return [path]
    return [Path(root) / name for root, _dirs, names in os.walk(path) for name in names]


class AutoLock:
    def __init__(self, windows=list_windows, is_busy=file_is_busy, clock=time.time, every=EVERY):
        self._windows, self._is_busy, self._clock, self._every = windows, is_busy, clock, every
        self._items = {}                # path -> {"state", "why", "stop"}
        self._guard = threading.Lock()

    def state(self, path):
        """(WATCHING | WAITING | PROBLEM, why), or None if this file is not watched."""
        with self._guard:
            item = self._items.get(str(path))
            return (item["state"], item["why"]) if item else None

    def busy(self, path) -> bool:
        return any(self._is_busy(f) for f in _files_in(Path(path)))

    def shown(self, path) -> bool:
        """Is there a window with this file's name?"""
        windows = self._windows()
        return bool(ViewerWatch(Path(path), [Path(path).name], [], self._clock()).showing(windows))

    def stop(self, path) -> None:
        with self._guard:
            item = self._items.pop(str(path), None)
        if item:
            item["stop"].set()

    def watch(self, path, opener, lock, gone, already_open: bool = False) -> None:
        """Open the file with opener(), call lock() once it was closed, or gone() if it vanished.

        lock() raises PermissionError while the file is in use: then it is tried again.
        already_open: its program may be showing it since before (FaceVault was started again)."""
        path = Path(path)
        names = [path.name] + [f.name for f in _files_in(path)[:MAX_NAMES] if path.is_dir()]
        watcher = ViewerWatch(path, names, self._windows(), self._clock())
        if already_open:
            watcher.before = {w.hwnd: w.title for w in self._windows() if not watcher.has_name(w.title)}
        self.stop(path)
        item = {"state": WATCHING, "why": "", "stop": threading.Event()}
        with self._guard:
            self._items[str(path)] = item
        threading.Thread(target=self._run, args=(path, item, watcher, lock, gone),
                         name=f"auto-lock {path.name}", daemon=True).start()
        opener()

    def _run(self, path, item, watcher, lock, gone) -> None:
        last_sign = last_there = self._clock()
        while not item["stop"].wait(self._every):
            try:
                now = self._clock()
                if path.exists():
                    last_there = now
                else:                               # Word swaps the file for a moment while saving
                    if now - last_there > GONE:
                        gone()
                        self.stop(path)
                    continue
                answer = watcher.check(self._windows(), lambda: self.busy(path), now)
                if answer == OPEN:
                    last_sign = now
                    item["state"] = WATCHING
                    continue
                if answer not in (CLOSED, HELD) and now - last_sign < NO_SIGN:
                    continue
                if self.busy(path):
                    item["state"] = WAITING
                    continue
                if item["stop"].is_set():
                    return
                lock()
                self.stop(path)
            except PermissionError:
                item["state"] = WAITING
                item["stop"].wait(10 * self._every)
            except Exception as exc:                # for example: a folder that grew over the limit
                _log.warning("auto-lock of %s stopped: %s", path, exc)
                item.update(state=PROBLEM, why=str(exc))
                return
