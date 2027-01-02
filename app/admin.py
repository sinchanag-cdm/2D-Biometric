"""What the admin page shows, for all accounts. Every function checks the admin token first.

It reads the accounts list, the log and how long checks took. It never touches face data, keys,
passwords or files, so there is nothing of that kind to show by mistake.
"""
import time
from collections import Counter

from storage import logs

CLOSE_TOGETHER = 10 * 60        # failed tries with at most this much time between them belong together
MANY = 3                        # from this many on they are shown as suspicious

_ALWAYS_FAILED = ("PASSWORD_FAIL", "AUTH_FAIL", "UNLOCK_FAIL")
# Problems with a file, not with the person: these are not failed logins.
_NOT_THE_PERSON = ("empty file", "wrong key", "original not removed", "could not")
LOCK_EVENTS = ("LOCK_FILE", "UNLOCK_OK", "VIEW_FILE", "LEFT_UNLOCKED")


def failed_check(row) -> bool:
    """One wrong face, wrong movement or wrong password. Each is logged once with these events."""
    detail = row["detail"] or ""
    if row["event"] == "LOCK_FAIL":
        return not any(words in detail for words in _NOT_THE_PERSON) and ": " not in detail.split("(")[0]
    return row["event"] in _ALWAYS_FAILED and not any(words in detail for words in _NOT_THE_PERSON)


def _groups(rows):
    """Rows (oldest first) that follow each other closely."""
    group = []
    for row in rows:
        if group and row["ts"] - group[-1]["ts"] > CLOSE_TOGETHER:
            yield group
            group = []
        group.append(row)
    if group:
        yield group


def suspicious(rows) -> list[dict]:
    """rows: log rows in any order. Newest first: {ts, username, title, detail}."""
    rows = sorted(rows, key=lambda r: (r["ts"], r["id"] or 0))
    found = []

    def add(last, title, detail):
        found.append({"ts": last["ts"], "username": last["username"], "title": title, "detail": detail})

    people = {}
    for r in rows:
        if failed_check(r):
            people.setdefault(r["user_id"] if r["user_id"] is not None else r["username"], []).append(r)
    for own in people.values():
        for group in _groups(own):
            if len(group) >= MANY:
                kinds = Counter("wrong password" if r["event"] == "PASSWORD_FAIL" else "face check" for r in group)
                minutes = max(1, round((group[-1]["ts"] - group[0]["ts"]) / 60))
                add(group[-1], f"{len(group)} failed tries in {minutes} min",
                    ", ".join(f"{n} x {kind}" for kind, n in kinds.items()))

    def each(title, explain, wanted, per_person=True):
        sets = {}
        for r in rows:
            if wanted(r):
                sets.setdefault(r["username"] if per_person else None, []).append(r)
        for own in sets.values():
            for group in _groups(own):
                add(group[-1], title, explain + (f" ({len(group)} times)" if len(group) > 1 else ""))

    def says(r, *words):
        return any(w in (r["detail"] or "").lower() for w in words)

    each("Face check paused", "Too many wrong tries, so there was a break", lambda r: r["event"] == "LOCKED_OUT")
    each("Second account with a known face", "The face already belongs to an account, so nothing was created",
         lambda r: r["status"] == "Failed" and says(r, "duplicate face"))
    each("The face changed during a check", "For example a photo was held up after the movements",
         lambda r: r["status"] == "Failed" and r["event"] == "LIVENESS_FAIL" and says(r, "face changed"))
    each("New scan by another person", "A different face tried to get added to this account",
         lambda r: r["event"] == "REENROL" and says(r, "not the same person"))
    each("File of somebody else", "Somebody tried to open a file that isn't theirs, or that was changed",
         lambda r: r["status"] == "Failed" and says(r, "wrong key"))
    each("Wrong admin PIN", "Somebody typed a wrong PIN for this page",
         lambda r: r["event"] == "ADMIN_ACCESS_FAIL", per_person=False)
    return sorted(found, key=lambda f: -f["ts"])


class AdminView:
    def __init__(self, wf, token, session_id):
        self._wf, self._who = wf, {"admin_token": token, "session_id": session_id}

    def _check(self) -> None:
        self._wf.log.require_admin_token(self._who["admin_token"], session_id=self._who["session_id"])

    def rows(self, **filters) -> list[dict]:
        return self._wf.log.query_logs(scope="all", **self._who, **filters)

    def users(self) -> list[dict]:
        """One line per account: when it was made, last login, failed checks, files."""
        users = self._wf.log.list_users_for_admin(**self._who)
        online = {s["user_id"] for s in self._wf.sessions.active()}
        everything = self.rows(limit=100_000)
        for u in users:
            own = [r for r in everything if r["user_id"] == u["id"]]
            u["online"] = u["id"] in online
            u["last_login"] = next((r["ts"] for r in own if r["event"] == "LOGIN"), None)
            u["failed"] = sum(failed_check(r) for r in own)
            u["files"] = len(self._wf.db.list_locked_files(u["id"]))
            u["open"] = len(self._wf.db.list_open_items(u["id"]))
        return users

    def overview(self) -> dict:
        rows = self.rows(limit=100_000)
        return {
            "users": len(self._wf.log.list_users_for_admin(**self._who)),
            "active": self.active(),
            "auth_ok": sum(r["event"] == logs.AUTH_OK for r in rows),
            "auth_failed": sum(failed_check(r) for r in rows),
            "locked": sum(r["event"] == logs.LOCK_FILE for r in rows),
            "unlocked": sum(r["event"] in (logs.UNLOCK_OK, "VIEW_FILE") for r in rows),
            "open": len(self._wf.db.list_open_items()),
            "suspicious": [f for f in suspicious(rows) if f["ts"] > time.time() - 30 * 86400],
        }

    def active(self) -> list[dict]:
        """Who is logged in now."""
        self._check()
        return self._wf.sessions.active()

    def registrations(self) -> list[dict]:
        """New accounts, refused ones and new face scans, newest first. Deleted accounts stay listed."""
        return [r for r in self.rows(limit=100_000)
                if r["event"] in (logs.REGISTER, logs.REGISTER_FAIL, logs.REENROL, logs.USER_DELETED)]

    def times(self) -> dict:
        """{purpose: (how many, typical seconds for all, typical seconds to compare)} on this computer."""
        self._check()
        out = {}
        for purpose in ("check", "open", "register"):
            rows = [r for r in self._wf.db.check_times() if r["purpose"] == purpose]
            if rows:
                middle = len(rows) // 2
                out[purpose] = (len(rows), sorted(r["seconds"] for r in rows)[middle],
                                sorted(r["compare"] for r in rows)[middle])
        return out

    def delete_user(self, username: str, confirm: str) -> None:
        user = self._wf.db.get_user(username)
        self._wf.admin_delete_user(username, confirm_username=confirm, **self._who)
        self._wf.sessions.end_user(user["id"])
