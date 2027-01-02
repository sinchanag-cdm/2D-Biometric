"""Who is logged in right now. Kept in the memory of FaceVault only, never on the disk.

Every browser tab gets its own random ticket at login. The file key of that person is kept here,
under the ticket, and not in the page. After logging out, or after IDLE_MINUTES without using the page, the
ticket is worth nothing and the key is gone, also for a page that is still open somewhere.
"""
import secrets
import threading
import time
from dataclasses import dataclass, field

IDLE_MINUTES = 30


@dataclass
class _Session:
    username: str
    user_id: int
    key: bytes = field(repr=False)
    since: float
    seen: float


class Sessions:
    def __init__(self, idle_seconds: float = IDLE_MINUTES * 60, clock=time.time, on_expired=lambda username, user_id: None):
        self._idle, self._clock, self._on_expired = idle_seconds, clock, on_expired
        self._all: dict[str, _Session] = {}
        self._lock = threading.RLock()

    def start(self, username: str, login) -> str:
        """login: (user_id, key). Returns the ticket."""
        ticket, now = secrets.token_urlsafe(32), self._clock()
        with self._lock:
            self._all[ticket] = _Session(username, login[0], login[1], now, now)
        return ticket

    def _drop_old(self) -> None:
        now = self._clock()
        for ticket, s in list(self._all.items()):
            if now - s.seen > self._idle:
                del self._all[ticket]
                self._on_expired(s.username, s.user_id)

    def login(self, ticket, username: str):
        """(user_id, key), or None if this ticket is not a current login of `username`."""
        with self._lock:
            self._drop_old()
            s = self._all.get(ticket) if ticket else None
            return (s.user_id, s.key) if s is not None and s.username == username else None

    def touch(self, ticket) -> None:
        """The person used the page."""
        with self._lock:
            self._drop_old()
            if ticket in self._all:
                self._all[ticket].seen = self._clock()

    def end(self, ticket) -> bool:
        with self._lock:
            return self._all.pop(ticket, None) is not None

    def end_user(self, user_id: int) -> None:
        with self._lock:
            for ticket in [t for t, s in self._all.items() if s.user_id == user_id]:
                del self._all[ticket]

    def active(self) -> list[dict]:
        """For the admin page: who, since when and last used. No tickets and no keys."""
        with self._lock:
            self._drop_old()
            return [{"username": s.username, "user_id": s.user_id, "since": s.since, "seen": s.seen}
                    for s in sorted(self._all.values(), key=lambda s: -s.seen)]
