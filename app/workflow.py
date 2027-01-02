"""Registration / lock / unlock flows.

Face + fuzzy-extractor code plugs in through FaceBackend.
Everything needs a face check, or the password (crypto/backup_password.py) when the
camera doesn't recognise the person. OTP is used ONLY at registration.

After an unlock the key stays in memory (never on disk) until the file is locked again, so
that FaceVault can lock it by itself when it is closed: see relock() and app/auto_lock.py.
"""
import hashlib
import hmac
import os
import shutil
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional, Sequence, Tuple

FACE_MAX_FAILURES = 5        # wrong movements or a wrong face, one after the other ...
FACE_LOCKOUT_SECONDS = 90    # ... then wait this long before the next try
PASSWORD_MAX_FAILURES = 5
PASSWORD_LOCKOUT_SECONDS = 300

from crypto import backup_password
from crypto.file_lock import SUFFIX, WrongKeyError, lock_file, read_locked, unlock_file
from crypto.folder_lock import (
    FOLDER_SUFFIX,
    lock_folder_archive,
    unlock_folder_archive,
    validate_folder_for_lock,
    verify_folder_matches_manifest,
)
from otp.otp import generate_secret
from otp.service import OTPService
from app.open_items import OpenItems
from crypto import keys
from storage.db import Database, UsernameTaken, username_key
from storage.logs import Logger

NAME_TAKEN = str(UsernameTaken())
FACE_TAKEN = "This face is already registered with another account."
# The earlier face model mixes up brothers and sisters, so here the person gets other advice.
FACE_TAKEN_OLD = FACE_TAKEN + " (compared with an earlier scan)"
LONGEST_NAME = 40
# A refused face this similar is learned if the right password follows within LEARN_SECONDS.
LEARN_FROM = 0.42
LEARN_SECONDS = 180
SEALED = b"FVS1"             # helper data that starts with this is encrypted with data/device.key


class AuthError(Exception):
    """Authentication failed (face mismatch, liveness, wrong key, unknown user)."""


class LivenessError(AuthError):
    """A photo, or a person who was swapped for a photo. Counts as a failed try."""


class LockedOutError(AuthError):
    """Too many failed attempts. `seconds`: how long until the next try."""
    def __init__(self, message: str, seconds: float = 0):
        super().__init__(message)
        self.seconds = seconds


class PasswordError(AuthError):
    """Wrong password, or too many wrong ones."""


@dataclass
class FaceBackend:
    """The four functions your teammates provide."""
    get_embedding: Callable[[], Sequence[float]]    # camera -> face embedding
    liveness_check: Callable[[], bool]              # automatic, no user action
    enroll_key: Callable[[Sequence[float]], Tuple[bytes, bytes, bytes]]
    # enroll_key(embedding) -> (key32, helper_data, salt)
    reproduce_key: Callable[[Sequence[float], bytes, bytes], Optional[bytes]]
    # reproduce_key(embedding, helper_data, salt) -> key32, or None if it fails
    try_again: Optional[Callable[[str, int], None]] = None
    # try_again(reason, tries_left): the movements were wrong. Tell the person, and get ready for
    # the next liveness_check() with the camera still on. Without it, every check is one try.
    prepare: Optional[Callable[[str], None]] = None
    # prepare("register" | "check" | "open"): what the next liveness_check() is for. "open" is a file
    # of somebody who is logged in already and chose the shorter check.
    store_face: Optional[Callable] = None       # (key, embedding) -> (helper_data, salt), for the SAME key
    add_look: Optional[Callable] = None         # (key, embedding, helper_data) -> helper_data
    has_drawn_looks: Callable[[bytes], bool] = lambda helper: True    # see face/looks.py
    draw_looks: Callable[..., bytes] = None
    needs_new_scan: Callable[[bytes], bool] = lambda helper: False    # registered with the old face model


def _key_check(key: bytes) -> bytes:
    return hashlib.sha256(b"face-key-check:" + key).digest()


class Workflow:
    def __init__(self, db: Database, backend: FaceBackend,
                 max_failures: int = FACE_MAX_FAILURES,
                 lockout_seconds: int = FACE_LOCKOUT_SECONDS,
                 clock: Callable[[], float] = time.time):
        self.db = db
        self.backend = backend
        self.log = Logger(db)
        self.otp = OTPService(db, self.log)
        self.max_failures = max_failures
        self.lockout_seconds = lockout_seconds
        self.clock = clock
        self.new_login = None           # (user_id, key) made by the last register()/reenroll()
        self._open_keys = {}            # unlocked path -> (user_id, username, key), memory only
        self._open_lock = threading.RLock()
        self._register_lock = threading.RLock()
        self._old_scan_matched = False
        self._refused = {}              # user_id -> (when, face), memory only, see _learn_look()
        self.learned = False            # did the last password login teach FaceVault a new look?
        self.items = OpenItems(db, self.log)
        self._seal_old()

    # ---------- face data at rest ----------
    def _seal(self, user_id: int, helper: bytes) -> bytes:
        return SEALED + keys.encrypt(keys.load_device_key(), helper, f"face-data:{user_id}")

    def _helper(self, user_id: int, stored: bytes) -> bytes:
        stored = bytes(stored)
        if not stored.startswith(SEALED):
            return stored
        try:
            return keys.decrypt(keys.load_device_key(), stored[len(SEALED):], f"face-data:{user_id}")
        except WrongKeyError:              # a database from another laptop: no face can match
            return b""

    def _seal_old(self) -> None:
        """Encrypt face data that an earlier version stored readable. Keys and files stay the same."""
        if not keys.DEVICE_KEY_PATH.exists():
            return                         # never make a new device key for accounts that had another one
        done = 0
        for row in self.db.list_templates():
            old = bytes(row["helper_data"])
            if not old.startswith(SEALED):
                new = self._seal(row["user_id"], old)
                if self._helper(row["user_id"], new) == old:
                    done += self.db.replace_helper(row["user_id"], new, old)
        if done:
            self.db.vacuum()               # so that no old copy is left in unused parts of the file

    def needs_new_scan(self, username: str) -> bool:
        user = self.db.get_user(username)
        row = self.db.get_template(user["id"]) if user is not None else None
        return row is not None and self.backend.needs_new_scan(self._helper(user["id"], row["helper_data"]))

    def _prepare(self, purpose: str) -> None:
        if self.backend.prepare is not None:
            self.backend.prepare(purpose)

    # ---------- movements, with several tries ----------
    def _tries(self, uid, events):
        return self.log.tries_left(uid, events, self.max_failures, self.lockout_seconds, now=self.clock())

    def _check_wait(self, uid, username, events) -> None:
        wait = self._tries(uid, events)[1]
        if wait > 0:
            self.db.log_event("LOCKED_OUT", uid, "too many failed attempts",
                              username=username, status="Failed", ts=self.clock())
            raise LockedOutError(f"Too many failed attempts, try again in {wait:.0f} seconds", wait)

    def _movements(self, uid, username, where: str, events, on_fail=lambda reason: None) -> None:
        """The liveness check. After wrong movements the person gets other ones right away, with the
        camera still on, until the tries are used up. Every wrong one is logged and counted."""
        while True:
            self._check_wait(uid, username, events)
            try:
                if self.backend.liveness_check():
                    self.log.log_liveness_ok(uid, where, username=username)
                    return
                error = LivenessError("Liveness check failed")
            except LivenessError as exc:
                error = exc
            self.log.log_liveness_fail(uid, f"{where}: {error}", username=username, ts=self.clock())
            on_fail(str(error))
            self._check_wait(uid, username, events)
            if self.backend.try_again is None:
                raise error
            self.backend.try_again(str(error), self._tries(uid, events)[0])

    # ---------- registration (face + OTP, once) ----------
    def register(self, username: str, otp_kind: str = "TOTP") -> Tuple[int, str]:
        """Returns (user_id, otp_secret). Show the secret to the user once."""
        username = " ".join(username.split())
        if not username_key(username) or len(username) > LONGEST_NAME or not username.isprintable():
            raise ValueError(f"Use a username of 1 to {LONGEST_NAME} letters, numbers or symbols.")
        if self.db.name_taken(username):
            self.log.log_register(None, f"duplicate username: {username}", ok=False, username=username)
            raise UsernameTaken()
        began = time.perf_counter()
        try:
            self._prepare("register")
            self._movements(None, username, "registration", ("LIVENESS_FAIL",))
            embedding = self.backend.get_embedding()
        except LivenessError:
            self.log.log_register(None, "liveness failed", ok=False, username=username)
            raise
        except AuthError as exc:
            low = str(exc).lower()
            if "no clear face" in low or "no face" in low:
                self.log.log_face_not_detected(None, str(exc), username=username)
            if "liveness" not in low:
                self.log.log_register(None, str(exc), ok=False, username=username)
            raise
        except Exception as exc:
            self.log.log_app_error(None, f"registration error: {exc}", username=username)
            raise

        compared = time.perf_counter()
        with self._register_lock:          # two people at the same moment: one after the other
            dup_matched, dup_detail = self._check_duplicate_face(embedding)
            if dup_matched:
                msg = f"duplicate face blocked ({dup_detail})" if dup_detail else "duplicate face blocked"
                self.log.log_register(None, msg, ok=False, username=username)
                raise AuthError(FACE_TAKEN_OLD if self._old_scan_matched else FACE_TAKEN)

            key, helper_data, salt = self.backend.enroll_key(embedding)
            otp_secret = generate_secret()
            try:
                user_id = self.db.add_account(
                    username, lambda uid: (self._seal(uid, helper_data), salt, _key_check(key)),
                    (otp_kind, otp_secret))
            except UsernameTaken:          # somebody took it while this person was in front of the camera
                self.log.log_register(None, f"duplicate username: {username}", ok=False, username=username)
                raise
        self.new_login = user_id, key
        self.db.add_check_time("register", True, time.perf_counter() - began, time.perf_counter() - compared)
        ok_msg = f"face + {otp_kind} ({dup_detail})" if dup_detail else f"face + {otp_kind}"
        self.log.log_register(user_id, ok_msg, ok=True, username=username)
        return user_id, otp_secret

    def scan_again(self, username: str, login, *, add: bool = False) -> None:
        """A new face scan for the SAME key, so locked files and the password keep working.

        login: (user_id, key), which the caller got with the password just now. add: keep the earlier
        looks and add this one (with glasses, for example). Otherwise this scan replaces them."""
        if not self.key_fits(username, login):
            raise AuthError("Please log in again")
        uid, key = login
        what = "one more look" if add else "new scan"
        try:
            self._prepare("register")
            self._movements(uid, username, what, ("LIVENESS_FAIL",))
            embedding = self.backend.get_embedding()
        except AuthError as exc:
            self.log.log_reenrol(uid, f"{what}: {exc}", ok=False, username=username)
            raise
        with self._register_lock:
            if self._check_duplicate_face(embedding, exclude_user_id=uid)[0]:
                self.log.log_reenrol(uid, f"{what}: duplicate face blocked", ok=False, username=username)
                raise AuthError(FACE_TAKEN_OLD if self._old_scan_matched else FACE_TAKEN)
            row = self.db.get_template(uid)
            if add:
                try:
                    helper = self.backend.add_look(key, embedding, self._helper(uid, row["helper_data"]))
                except ValueError as exc:
                    self.log.log_reenrol(uid, f"{what}: not the same person", ok=False, username=username)
                    raise AuthError(str(exc)) from exc
                salt = row["salt"]
            else:
                helper, salt = self.backend.store_face(key, embedding)
            if self.db.get_user(username) is None or not self.key_fits(username, login):
                raise AuthError("Please log in again")
            self.db.save_template(uid, self._seal(uid, helper), salt, _key_check(key))
        self.log.log_reenrol(uid, what, ok=True, username=username)

    def reenroll(self, username: str, otp_kind: str = "TOTP") -> Tuple[int, str]:
        """Safely replace an existing user's face template and OTP only after new capture succeeds."""
        user = self.db.get_user(username)
        if user is None:
            raise AuthError("Unknown user")
        uid = user["id"]

        if self.db.list_locked_files(uid):
            self.log.log_reenrol(uid, "blocked: locked files exist", ok=False, username=username)
            raise AuthError(
                "Cannot re-enroll while locked files exist. Unlock your files first, "
                "because a new face key may not open them."
            )

        try:
            self._prepare("register")
            self._movements(uid, username, "re-enrollment", ("LIVENESS_FAIL",))
            embedding = self.backend.get_embedding()
        except LivenessError:
            self.log.log_reenrol(uid, "liveness failed", ok=False, username=username)
            raise
        except AuthError as exc:
            low = str(exc).lower()
            if "no clear face" in low or "no face" in low:
                self.log.log_face_not_detected(uid, str(exc), username=username)
            if "liveness" not in low:
                self.log.log_reenrol(uid, str(exc), ok=False, username=username)
            raise
        except Exception as exc:
            self.log.log_app_error(uid, f"re-enrollment error: {exc}", username=username)
            raise

        dup_matched, dup_detail = self._check_duplicate_face(embedding, exclude_user_id=uid)
        if dup_matched:
            msg = f"duplicate face blocked ({dup_detail})" if dup_detail else "duplicate face blocked"
            self.log.log_reenrol(uid, msg, ok=False, username=username)
            raise AuthError(FACE_TAKEN)

        key, helper_data, salt = self.backend.enroll_key(embedding)
        self.db.save_template(uid, self._seal(uid, helper_data), salt, _key_check(key))
        self.db.delete_backup(uid)       # it opens the old key; the person chooses one for the new key
        self.new_login = uid, key
        otp_secret = self.otp.enroll(uid, otp_kind)
        ok_msg = f"face + {otp_kind} ({dup_detail})" if dup_detail else f"face + {otp_kind}"
        self.log.log_reenrol(uid, ok_msg, ok=True, username=username)
        return uid, otp_secret

    def _check_duplicate_face(self, embedding, exclude_user_id: Optional[int] = None) -> tuple[bool, str]:
        """Check whether `embedding` matches any already-enrolled face template (returns (matched, score_summary))."""
        checks = []
        for t in self.db.list_templates():
            if exclude_user_id is not None and t["user_id"] == exclude_user_id:
                continue
            matched_key = self.backend.reproduce_key(embedding, self._helper(t["user_id"], t["helper_data"]), t["salt"])
            method, score = self._face_check_detail()
            if matched_key is not None and hmac.compare_digest(_key_check(matched_key), t["key_check"]):
                tag = f"uid={t['user_id']}:match:{method or 'ok'}"
                if score is not None:
                    tag += f" score={score}"
                checks.append(tag)
                self._old_scan_matched = self.backend.needs_new_scan(self._helper(t["user_id"], t["helper_data"]))
                return True, ", ".join(checks)
            if score is not None:
                checks.append(f"uid={t['user_id']}:fuzzy=fail score={score}")
            elif method is not None:
                checks.append(f"uid={t['user_id']}:{method}")
        return False, ", ".join(checks)

    def _face_check_detail(self) -> tuple[Optional[str], Optional[float]]:
        """Read non-sensitive method/score from face.face_key when using the real face module."""
        if getattr(self.backend.reproduce_key, "__module__", "") != "face.face_key":
            return None, None
        try:
            from face import face_key
            return face_key.last_result.get("method"), face_key.last_result.get("score")
        except Exception:
            return None, None

    # ---------- password ----------
    def set_password(self, username: str, login, password: str) -> None:
        """Save the password this person chose. login: (user_id, key). It replaces the old one."""
        if not self.key_fits(username, login):
            raise AuthError("Please log in again")
        wrong = backup_password.problem(password)
        if wrong:
            raise ValueError(wrong)
        user_id, key = login
        self.db.save_backup(user_id, *backup_password.wrap(key, password, user_id))
        self.db.log_event("BACKUP_PASSWORD", user_id, "new password", username=username)

    def own_password(self, username: str) -> bool:
        """Did this person choose their password? Earlier versions made one for them."""
        user = self.db.get_user(username)
        saved = self.db.get_backup(user["id"]) if user is not None else None
        return saved is not None and bool(saved["own"])

    def has_backup(self, username: str) -> bool:
        user = self.db.get_user(username)
        return user is not None and self.db.get_backup(user["id"]) is not None

    def _by_password(self, username: str, password: str) -> Tuple[int, bytes]:
        user = self.db.get_user(username)
        if user is None:
            raise AuthError("Unknown user")
        uid = user["id"]
        if self.log.count_events_since("PASSWORD_FAIL", uid, PASSWORD_LOCKOUT_SECONDS,
                                       now=self.clock()) >= PASSWORD_MAX_FAILURES:
            raise PasswordError("Too many wrong passwords, try again in 5 minutes")
        saved, template = self.db.get_backup(uid), self.db.get_template(uid)
        if saved is None:
            raise PasswordError("This account has no password yet")
        try:
            key = backup_password.unwrap(password, saved["salt"], saved["wrapped"], uid)
        except WrongKeyError:
            key = None
        if key is None or not hmac.compare_digest(_key_check(key), template["key_check"]):
            self.db.log_event("PASSWORD_FAIL", uid, "wrong password", username=username, ts=self.clock())
            raise PasswordError("Wrong password")
        self.log.log_auth_ok(uid, "password", username=username)
        self._learn_look(username, (uid, key))
        return uid, key

    def _draw_looks(self, username: str, login, face) -> None:
        """An account from before face/looks.py gets those looks at its next good face check, in the background."""
        uid, key = login
        helper = self._helper(uid, self.db.get_template(uid)["helper_data"])
        if self.needs_new_scan(username) or self.backend.has_drawn_looks(helper):
            return

        def _work():
            try:
                with self._register_lock:
                    row = self.db.get_template(uid)
                    if row is not None and bytes(row["key_check"]) == _key_check(key):
                        new = self.backend.draw_looks(key, face, self._helper(uid, row["helper_data"]))
                        self.db.save_template(uid, self._seal(uid, new), row["salt"], row["key_check"])
            except Exception as exc:             # the next check tries again
                self.log.log_app_error(uid, f"looks not added: {type(exc).__name__}", username=username)
        threading.Thread(target=_work, name="draw-looks", daemon=True).start()

    def _learn_look(self, username: str, login) -> None:
        """The camera just said "almost, but not sure", and now the right password was typed. Then it is
        the same person with other glasses or other hair: remember this look, so that it works next time.
        A face that isn't clearly similar is never kept, whatever password is typed."""
        uid, self.learned = login[0], False
        when, face = self._refused.pop(uid, (0, None))
        if face is None or self.clock() - when > LEARN_SECONDS:
            return
        try:
            with self._register_lock:
                if self.needs_new_scan(username) or self._check_duplicate_face(face, exclude_user_id=uid)[0]:
                    return
                row = self.db.get_template(uid)
                helper = self.backend.add_look(login[1], face, self._helper(uid, row["helper_data"]))
                self.db.save_template(uid, self._seal(uid, helper), row["salt"], row["key_check"])
        except Exception as exc:       # the password was right, so the login itself goes on
            self.log.log_app_error(uid, f"look not learned: {type(exc).__name__}", username=username)
            return
        self.learned = True
        self.db.log_event("NEW_LOOK", uid, "face almost recognised, then the password", username=username)

    def key_fits(self, username: str, login) -> bool:
        """Is `login` (user_id, key) still right for this user? Not after a new face scan."""
        user = self.db.get_user(username)
        if user is None or login is None or login[0] != user["id"]:
            return False
        return hmac.compare_digest(_key_check(login[1]), self.db.get_template(user["id"])["key_check"])

    def _for_locking(self, username, password, login) -> Tuple[int, bytes]:
        """Locking needs no new check when the person is logged in: `login` holds their key."""
        if login is not None:
            if not self.key_fits(username, login):
                raise AuthError("Please log in again")
            return login
        return self._authenticate(username, fail_event="LOCK_FAIL", password=password)

    def authenticate(self, username: str, password: Optional[str] = None) -> Tuple[int, bytes]:
        """(user_id, key), by face, or by password if one is given."""
        return self._authenticate(username, password=password)

    # ---------- face authentication ----------
    def _fail(self, user_id: int, reason: str, log_detail: Optional[str] = None,
              *, fail_event: str = "UNLOCK_FAIL", username: Optional[str] = None):
        if fail_event == "LOCK_FAIL":
            self.log.log_lock_fail(user_id, log_detail or reason, username=username, ts=self.clock())
        else:
            self.log.log_unlock_fail(user_id, log_detail or reason, username=username, ts=self.clock())
        raise AuthError(reason)

    def _authenticate(self, username: str, *, fail_event: str = "UNLOCK_FAIL",
                      password: Optional[str] = None, quick_login=None) -> Tuple[int, bytes]:
        """quick_login: the (user_id, key) of a person who is logged in and wants the shorter check."""
        if password is not None:
            return self._by_password(username, password)
        user = self.db.get_user(username)
        if user is None:
            if fail_event == "LOCK_FAIL":
                self.log.log_lock_fail(None, f"unknown user: {username}", username=username, ts=self.clock())
            else:
                self.log.log_unlock_fail(None, f"unknown user: {username}", username=username, ts=self.clock())
            raise AuthError("Unknown user")
        uid, began = user["id"], time.perf_counter()

        events = ("UNLOCK_FAIL", "LOCK_FAIL")
        self._check_wait(uid, username, events)
        self.log.log_auth_start(uid, "face authentication", username=username)
        log_fail = self.log.log_lock_fail if fail_event == "LOCK_FAIL" else self.log.log_unlock_fail
        try:
            quick = quick_login is not None and self.key_fits(username, quick_login)
            self._prepare("open" if quick else "check")
            self._movements(uid, username, "automatic liveness", events,
                            lambda reason: log_fail(uid, reason, username=username, ts=self.clock()))
            moved = time.perf_counter()
        except (LivenessError, LockedOutError):
            raise
        except AuthError as exc:          # nobody in front of the camera: not a failed try
            self.log.log_face_not_detected(uid, str(exc), username=username)
            raise
        except Exception as exc:
            self.log.log_app_error(uid, f"camera/liveness error: {exc}", username=username)
            raise

        try:
            embedding = self.backend.get_embedding()
        except LivenessError as exc:      # the person was swapped for a photo
            self.log.log_liveness_fail(uid, str(exc), username=username)
            self._fail(uid, str(exc), fail_event=fail_event, username=username)
        except AuthError as exc:
            low = str(exc).lower()
            if "no clear face" in low or "no face" in low:
                self.log.log_face_not_detected(uid, str(exc), username=username)
            elif fail_event == "LOCK_FAIL":
                self.log.log_lock_fail(uid, str(exc), username=username, ts=self.clock())
            else:
                self.log.log_auth_fail(uid, str(exc), username=username)
            raise
        except Exception as exc:
            self.log.log_app_error(uid, f"capture error: {exc}", username=username)
            raise

        t = self.db.get_template(uid)
        key = self.backend.reproduce_key(embedding, self._helper(uid, t["helper_data"]), t["salt"])
        method, score = self._face_check_detail()
        fits = key is not None and hmac.compare_digest(_key_check(key), t["key_check"])
        self.db.add_check_time("open" if quick else "check", fits, time.perf_counter() - began,
                               time.perf_counter() - moved)
        self._refused.pop(uid, None)
        if not fits:
            if method is None and score is not None and score >= LEARN_FROM:
                self._refused[uid] = self.clock(), embedding
            if score is not None:
                detail = f"face mismatch (check=fuzzy+template, score={score})"
            elif method is None and getattr(self.backend.reproduce_key, "__module__", "") == "face.face_key":
                detail = "face mismatch (check=fuzzy+template)"
            else:
                detail = "face mismatch"
            self._fail(uid, "face mismatch", log_detail=detail, fail_event=fail_event, username=username)

        self._draw_looks(username, (uid, key), embedding)
        if method == "template" and score is not None:
            ok_detail = f"face verified (check=template, score={score})"
        elif method:
            ok_detail = f"face verified (check={method})"
        else:
            ok_detail = "face verified"
        self.log.log_auth_ok(uid, ok_detail, username=username)
        return uid, key

    # ---------- lock / unlock (no OTP, no typing) ----------
    @staticmethod
    def _refuse_overwrite(out: Path) -> None:
        """Another locked file with this name may hold something else, even somebody else's."""
        if out.exists():
            raise FileExistsError(f"There is already a locked file called {out.name} in that folder. "
                                  "Unlock or move that one first.")

    def lock(self, username: str, path, out_dir=None, delete_original: bool = True,
             password: Optional[str] = None, login=None) -> Path:
        orig_p = Path(path)
        name = orig_p.name
        user_row = self.db.get_user(username)
        uid_hint = user_row["id"] if user_row else None
        if orig_p.is_file() and orig_p.stat().st_size == 0:
            self.log.log_lock_fail(uid_hint, f"{name}: empty file (0 bytes)", username=username, ts=self.clock())
            raise ValueError(f"Cannot lock '{name}': file is empty (0 bytes). File was NOT locked.")
        self._refuse_overwrite(Path(out_dir or orig_p.parent) / (name + SUFFIX))

        self.log.log_lock_request(uid_hint, name, username=username)
        try:
            uid, key = self._for_locking(username, password, login)
        except PasswordError:
            raise
        except LockedOutError as exc:
            raise LockedOutError(f"{exc}. File was NOT locked.", exc.seconds) from exc
        except AuthError as exc:
            raise AuthError(f"{exc}. File was NOT locked.") from exc
        try:
            locked, nonce = lock_file(path, key, out_dir)
        except Exception as exc:
            self.log.log_lock_fail(uid, f"{name}: {exc}", username=username, ts=self.clock())
            raise type(exc)(f"{exc}. File was NOT locked.") from exc
        self.db.add_locked_file(uid, name, str(locked), nonce)

        locked_p = Path(locked)
        if (delete_original and locked_p.is_file() and locked_p.stat().st_size > 0
                and locked_p.resolve() != orig_p.resolve()):
            try:
                orig_p.unlink()
            except OSError as exc:
                self.log.log_app_error(uid, f"could not remove original ({name}): {exc}", username=username)
                raise OSError(f"Encrypted copy verified, but could not remove original file: {exc}") from exc

        self.forget_open(path)
        self.log.log_lock_file(uid, name, username=username)
        return locked

    def view(self, username: str, locked_path, password: Optional[str] = None, quick_login=None):
        """(content, login) after a check. Nothing is written to disk and the file stays locked."""
        name = Path(locked_path).name
        uid, key = self._authenticate(username, password=password, quick_login=quick_login)
        try:
            data = read_locked(locked_path, key)
        except WrongKeyError:
            self.log.log_unlock_fail(uid, f"{name}: wrong key (tampered or another user's file)", username=username, ts=self.clock())
            raise
        self.db.log_event("VIEW_FILE", uid, name, username=username, status="Success")
        return data, (uid, key)

    def unlock(self, username: str, locked_path, out_path, password: Optional[str] = None, login=None,
               quick_login=None) -> Path:
        """login: (user_id, key) from view(), so that the same file needs no second check."""
        name = Path(locked_path).name
        user_row = self.db.get_user(username)
        self.log.log_unlock_request(user_row["id"] if user_row else None, name, username=username)
        try:
            uid, key = (login if login is not None and self.key_fits(username, login)
                        else self._authenticate(username, password=password, quick_login=quick_login))
        except LockedOutError as exc:
            self.log.log_unlock_denied(user_row["id"] if user_row else None, f"{name}: {exc}", username=username)
            raise
        try:
            out = unlock_file(locked_path, key, out_path)
        except WrongKeyError:
            self._fail(uid, "wrong key for this file")
        except Exception as exc:
            self.log.log_app_error(uid, f"unlock error ({name}): {exc}", username=username)
            raise
        locked_p, out_p = Path(locked_path), Path(out)
        if out_p.is_file() and locked_p.resolve() != out_p.resolve():
            locked_p.unlink(missing_ok=True)
        self.db.remove_locked_file(uid, str(locked_path))
        self.log.log_unlock_ok(uid, name, username=username)
        self.remember_open(out, username, key)
        return out

    def open_item(self, username: str, locked_path, original=None, password: Optional[str] = None,
                  login=None, quick_login=None) -> Path:
        """Unlock a file or folder for use in its program. The locked one stays where it is, and the copy
        locks itself again: see app/open_items.py. Returns the path of the copy."""
        name = Path(locked_path).name
        user_row = self.db.get_user(username)
        self.log.log_unlock_request(user_row["id"] if user_row else None, name, username=username)
        try:
            uid, key = (login if login is not None and self.key_fits(username, login)
                        else self._authenticate(username, password=password, quick_login=quick_login))
        except LockedOutError as exc:
            self.log.log_unlock_denied(user_row["id"] if user_row else None, f"{name}: {exc}", username=username)
            raise
        plain = Path(locked_path)
        original = original or plain.with_name(name.removesuffix(SUFFIX).removesuffix(".folder"))
        try:
            copy = self.items.open(uid, username, key, locked_path, original)
        except WrongKeyError:
            self._fail(uid, "wrong key for this file")
        except Exception as exc:
            self.log.log_app_error(uid, f"unlock error ({name}): {exc}", username=username)
            raise
        self.log.log_unlock_ok(uid, name, username=username)
        return copy

    # ---------- lock again without a new face check ----------
    def remember_open(self, path, username: str, key: bytes) -> None:
        with self._open_lock:
            self._open_keys[str(path)] = (self.db.get_user(username)["id"], username, key)

    def forget_open(self, path) -> None:
        with self._open_lock:
            self._open_keys.pop(str(path), None)

    def can_relock(self, path) -> bool:
        with self._open_lock:
            return str(path) in self._open_keys

    def relock(self, path) -> Optional[Path]:
        """Lock a file or folder that was unlocked since FaceVault started, as it is now.

        Returns None if somebody else just locked it. If it is still in use this raises
        PermissionError, and the unlocked copy stays exactly as it was."""
        src = Path(path)
        with self._open_lock:                     # one at a time: the page and the watcher both call this
            if str(path) not in self._open_keys:
                return None
            uid, username, key = self._open_keys[str(path)]
            locked = self._relock_folder(src, uid, key) if src.is_dir() else self._relock_file(src, uid, key)
            del self._open_keys[str(path)]
        self.log.log_lock_file(uid, src.name, username=username)
        return locked

    def _relock_file(self, src: Path, uid: int, key: bytes) -> Path:
        self._refuse_overwrite(src.with_name(src.name + SUFFIX))
        before = src.stat()
        locked, nonce = lock_file(src, key)
        self.db.add_locked_file(uid, src.name, str(locked), nonce)
        try:
            now = src.stat()
            if (now.st_mtime_ns, now.st_size) != (before.st_mtime_ns, before.st_size):
                raise PermissionError(f"{src.name} was saved just now")
            src.unlink()
        except OSError:
            locked.unlink(missing_ok=True)
            self.db.remove_locked_file(uid, str(locked))
            raise
        return locked

    def _relock_folder(self, src: Path, uid: int, key: bytes) -> Path:
        self._refuse_overwrite(src.with_name(src.name + FOLDER_SUFFIX))
        locked, nonce, manifest = lock_folder_archive(src, key)
        self.db.add_locked_file(uid, src.name, str(locked), nonce)
        aside = src.with_name(f".{src.name}.locking")
        try:
            verify_folder_matches_manifest(src, manifest)
            os.rename(src, aside)                 # fails as a whole if anything in it is in use
        except (OSError, RuntimeError) as exc:
            locked.unlink(missing_ok=True)
            self.db.remove_locked_file(uid, str(locked))
            raise PermissionError(f"{src.name} is still in use: {exc}") from exc
        try:
            shutil.rmtree(aside)
        except OSError as exc:                    # locked and safe, but an open copy is left over
            self.log.log_app_error(uid, f"could not remove {aside}: {exc}")
        return locked

    def lock_folder(self, username: str, folder_path, out_dir=None, delete_original: bool = True,
                    password: Optional[str] = None, login=None) -> Path:
        """Validate, face-authenticate once (or use the login), encrypt folder to .folder.locked, record in DB, then remove original."""
        src, manifest = validate_folder_for_lock(folder_path)
        name = src.name
        user_row = self.db.get_user(username)
        uid_hint = user_row["id"] if user_row else None
        self._refuse_overwrite(Path(out_dir or src.parent) / (name + FOLDER_SUFFIX))

        self.log.log_lock_request(uid_hint, name, username=username)
        try:
            uid, key = self._for_locking(username, password, login)
        except PasswordError:
            raise
        except LockedOutError as exc:
            raise LockedOutError(f"{exc}. Folder was NOT locked.", exc.seconds) from exc
        except AuthError as exc:
            raise AuthError(f"{exc}. Folder was NOT locked.") from exc

        try:
            locked, nonce, checked_manifest = lock_folder_archive(
                src, key, out_dir=out_dir, manifest=manifest
            )
        except Exception as exc:
            self.log.log_lock_fail(uid, f"{name}: {exc}", username=username, ts=self.clock())
            raise type(exc)(f"{exc}. Folder was NOT locked.") from exc

        # Record in DB BEFORE deleting the original folder
        self.db.add_locked_file(uid, name, str(locked), nonce)

        # Re-check live folder against manifest just before deletion
        try:
            verify_folder_matches_manifest(src, checked_manifest)
        except Exception as exc:
            Path(locked).unlink(missing_ok=True)
            self.db.remove_locked_file(uid, str(locked))
            self.log.log_lock_fail(uid, f"{name}: {exc}", username=username, ts=self.clock())
            raise

        if delete_original and Path(locked).is_file() and Path(locked).stat().st_size > 0:
            try:
                shutil.rmtree(src)
            except OSError as exc:
                self.log.log_app_error(
                    uid,
                    f"could not remove original folder ({name}): {exc}",
                    username=username,
                )
                raise OSError(
                    f"Verified encrypted archive '{Path(locked).name}' was saved and recorded, "
                    f"but could not remove original folder '{name}': {exc}. "
                    f"Both the original folder and '{Path(locked).name}' remain."
                ) from exc

        self.forget_open(folder_path)
        self.log.log_lock_file(uid, name, username=username)
        return locked

    def unlock_folder(self, username: str, locked_path, out_dir=None, password: Optional[str] = None,
                      quick_login=None) -> Path:
        """Face-authenticate once, decrypt .folder.locked to staging, verify, move into place, then clean up."""
        name = Path(locked_path).name
        user_row = self.db.get_user(username)
        self.log.log_unlock_request(user_row["id"] if user_row else None, name, username=username)
        try:
            uid, key = self._authenticate(username, password=password, quick_login=quick_login)
        except LockedOutError as exc:
            self.log.log_unlock_denied(user_row["id"] if user_row else None, f"{name}: {exc}", username=username)
            raise
        try:
            out = unlock_folder_archive(locked_path, key, out_dir=out_dir)
        except WrongKeyError:
            self._fail(uid, "wrong key for this file")
        except Exception as exc:
            self.log.log_app_error(uid, f"unlock folder error ({name}): {exc}", username=username)
            raise
        self.db.remove_locked_file(uid, str(locked_path))
        self.log.log_unlock_ok(uid, name, username=username)
        self.remember_open(out, username, key)
        return out

    # ---------- admin user management ----------
    def admin_delete_user(
        self,
        username: str,
        *,
        confirm_username: str,
        admin_token: Optional[str] = None,
        session_id: Optional[str] = None,
    ) -> None:
        """Admin-only deletion: removes face template & OTP keys, keeps audit logs."""
        self.log.require_admin_token(admin_token, session_id=session_id)
        user = self.db.get_user(username)
        if user is None:
            raise AuthError("Unknown user")
        if (confirm_username or "").strip() != username:
            raise ValueError("Type the exact username to confirm deletion.")
        uid = user["id"]
        if self.db.list_locked_files(uid):
            raise AuthError(
                f"Cannot delete '{username}' while locked files exist. Unlock their files first."
            )
        self.db.delete_user(uid)
        self.log.log_user_deleted(username, "deleted by admin")