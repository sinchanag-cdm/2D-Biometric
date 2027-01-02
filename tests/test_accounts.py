"""One account per name and per face, and accounts of earlier versions. Made-up faces, no camera."""
import json
import sqlite3
import threading

import numpy as np
import pytest

from app.workflow import FACE_TAKEN, NAME_TAKEN, SEALED, AuthError, FaceBackend, Workflow
from crypto import keys
from face import face_key, fuzzy
from storage.db import Database, UsernameTaken, username_key
from tests.helpers import frames_of, new_person

PASSWORD = "aB3$xy"


class Person:
    """Somebody in front of the camera: numbers of the new model and of the old one."""
    def __init__(self, rng, new=None, old=None):
        self.rng = rng
        self.new = new_person(rng, 512) if new is None else new
        self.old = new_person(rng, 128) if old is None else old

    def scan(self, noise=0.4):
        return face_key.Faces(frames_of(self.new, self.rng, 5, noise), lambda: frames_of(self.old, self.rng, 5, 0.25))

    def like(self, similarity):
        """Another person whose face has this similarity in the new model, and looks the same to the old one."""
        other = new_person(self.rng, 512)
        other -= other @ self.new * self.new
        other /= np.linalg.norm(other)
        return Person(self.rng, similarity * self.new + np.sqrt(1 - similarity ** 2) * other, self.old)


def _workflow(db):
    camera = {"who": None}
    wf = Workflow(db, FaceBackend(
        get_embedding=lambda: camera["who"].scan(), liveness_check=lambda: True,
        enroll_key=face_key.enroll_key, reproduce_key=face_key.reproduce_key, store_face=face_key.store_face,
        add_look=face_key.add_look, needs_new_scan=face_key.needs_new_scan))
    return wf, camera


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    wf, camera = _workflow(Database(tmp_path / "app.db"))
    return wf, camera


def _register(wf, camera, name, person):
    camera["who"] = person
    wf.register(name)
    wf.set_password(name, wf.new_login, PASSWORD)
    return wf.new_login


# ---------- names ----------
@pytest.mark.parametrize("again", ["Priya", "priya", "PRIYA", "  priya ", "Ｐriya"])
def test_a_name_can_be_used_once_whatever_the_capitals(setup, rng, again):
    wf, camera = setup
    _register(wf, camera, "Priya", Person(rng))
    camera["who"] = Person(rng)
    with pytest.raises(UsernameTaken, match="This username is already taken. Please choose another username."):
        wf.register(again)
    assert len(wf.db.list_users()) == 1
    assert NAME_TAKEN == str(UsernameTaken())


def test_the_database_itself_refuses_the_second_name(tmp_path):
    db = Database(tmp_path / "app.db")
    db.add_user("Priya")
    with pytest.raises(sqlite3.IntegrityError):
        db.add_user("pRIYA")
    with pytest.raises(sqlite3.IntegrityError):      # also without any code of FaceVault
        db._conn.execute("INSERT INTO users (username, username_key, created_at) VALUES ('PRIYA', 'priya', 0)")


def test_different_names_are_fine(setup, rng):
    wf, camera = setup
    for name in ("Priya", "Priya K", "Priyanka", "प्रिया"):
        _register(wf, camera, name, Person(rng))
    assert len(wf.db.list_users()) == 4


@pytest.mark.parametrize("bad", ["", "   ", "x" * 41, "a\nb\x00"])
def test_names_that_make_no_sense_are_refused(setup, rng, bad):
    wf, camera = setup
    camera["who"] = Person(rng)
    with pytest.raises(ValueError):
        wf.register(bad)


def test_old_database_with_two_spellings_keeps_both_and_takes_no_third(tmp_path):
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL UNIQUE, "
                 "created_at REAL NOT NULL)")
    conn.executemany("INSERT INTO users (username, created_at) VALUES (?, 1)", [("Priya",), ("priya",), ("Ravi",)])
    conn.commit()
    conn.close()
    for _ in range(2):                                # opening it again changes nothing either
        db = Database(path)
        assert [u["username"] for u in db.list_users()].__len__() == 3
        assert db.get_user("Priya")["id"] == 1 and db.get_user("priya")["id"] == 2
        for name in ("PRIYA", "ravi"):
            with pytest.raises(UsernameTaken):
                db.add_user(name)
        db.close()


def test_two_registrations_at_the_same_moment(setup, rng):
    wf, camera = setup
    camera["who"] = person = Person(rng)
    scans, results = [Person(rng).scan() for _ in range(6)], []
    wf.backend.get_embedding = lambda: scans.pop()

    def go():
        try:
            results.append(wf.register("Priya"))
        except UsernameTaken:
            results.append(None)
    threads = [threading.Thread(target=go) for _ in range(6)]
    [t.start() for t in threads], [t.join() for t in threads]
    assert len([r for r in results if r]) == 1 and len(wf.db.list_templates()) == 1

    wf.backend.get_embedding, names = person.scan, iter("abcdef")
    results.clear()

    def same_face():
        try:
            results.append(wf.register(next(names)))
        except AuthError as exc:
            assert str(exc) == FACE_TAKEN
    threads = [threading.Thread(target=same_face) for _ in range(5)]
    [t.start() for t in threads], [t.join() for t in threads]
    assert len(results) == 1


# ---------- faces ----------
def test_same_face_gets_no_second_account(setup, rng):
    wf, camera = setup
    me = Person(rng)
    _register(wf, camera, "asha", me)
    camera["who"] = me
    with pytest.raises(AuthError, match="^This face is already registered with another account.$"):
        wf.register("somebody")
    assert wf.db.get_user("somebody") is None and len(wf.db.list_templates()) == 1
    assert any(r["event"] == "REGISTER_FAIL" and "duplicate face" in r["detail"] for r in wf.log.recent(5))


@pytest.mark.parametrize("similarity", [0.0, 0.2, 0.37, 0.43])
def test_a_different_person_is_not_refused_even_if_they_look_alike(setup, rng, similarity):
    """0.37 is what a real brother reached on the webcam."""
    wf, camera = setup
    me = Person(rng)
    login = _register(wf, camera, "asha", me)
    other = _register(wf, camera, "brother", me.like(similarity))
    assert other[1] != login[1]
    for name, who, key in (("asha", me, login[1]), ("brother", camera["who"], other[1])):
        camera["who"] = who
        assert wf.authenticate(name)[1] == key
    camera["who"] = me
    with pytest.raises(AuthError, match="face mismatch"):
        wf.authenticate("brother")


# ---------- the key and the stored face data ----------
def test_keys_are_random_and_nothing_readable_is_stored(setup, rng, tmp_path):
    wf, camera = setup
    me = Person(rng)
    first = _register(wf, camera, "asha", me)
    stored = bytes(wf.db.get_template(first[0])["helper_data"])
    wf.db.delete_user(first[0])
    second = _register(wf, camera, "asha", me)               # same name, same face
    assert first[1] != second[1] and len(second[1]) == 32
    raw = (tmp_path / "app.db").read_bytes()
    assert stored.startswith(SEALED) and b'"template"' not in raw and b"wrapped_fuzzy" not in raw
    for secret in (second[1], second[1].hex().encode(), PASSWORD.encode(), np.float32(me.new).tobytes()[:24]):
        assert secret not in raw
    assert all(second[1].hex() not in str(r) for r in wf.log.recent(100))


def test_database_of_another_laptop_opens_nothing(setup, rng, monkeypatch, tmp_path):
    wf, camera = setup
    _register(wf, camera, "asha", Person(rng))
    monkeypatch.setattr(keys, "DEVICE_KEY_PATH", tmp_path / "other.key")
    with pytest.raises(AuthError):
        wf.authenticate("asha")
    with pytest.raises(AuthError):
        wf.authenticate("asha", PASSWORD)


def _old_account(wf, name, person, rng):
    """Exactly what FaceVault 3 stored: the FaceNet model and a readable helper."""
    key, device = keys.new_key(), keys.load_device_key()
    rows = frames_of(person.old, rng, 5, 0.25)
    helper, secret = fuzzy.enrol_embeddings(rows)
    template = np.mean(rows, axis=0)
    data = {"v": 1, "fuzzy": helper.decode(), "wrapped_fuzzy": keys.wrap_key(secret, key, "face-fuzzy").hex(),
            "template": keys.encrypt(device, (template / np.linalg.norm(template)).astype(np.float32).tobytes(),
                                     "template").hex(),
            "wrapped_match": keys.wrap_key(device, key, "face-match").hex()}
    from app.workflow import _key_check
    uid = wf.db.add_user(name)
    wf.db.save_template(uid, json.dumps(data).encode(), bytes.fromhex(json.loads(data["fuzzy"])["salt"]),
                        _key_check(key))
    wf.set_password(name, (uid, key), PASSWORD)
    return uid, key


def test_account_of_an_earlier_version_keeps_working_and_moves_to_the_new_model(setup, rng, tmp_path):
    wf, camera = setup
    me = Person(rng)
    uid, key = _old_account(wf, "asha", me, rng)
    note = tmp_path / "note.txt"
    note.write_bytes(b"locked with the old version")
    locked = wf.lock("asha", note, login=(uid, key))
    device = keys.DEVICE_KEY_PATH.read_bytes()

    wf, camera = _workflow(Database(tmp_path / "app.db"))      # the new version starts
    assert bytes(wf.db.get_template(uid)["helper_data"]).startswith(SEALED)
    assert b'"wrapped_fuzzy"' not in (tmp_path / "app.db").read_bytes()
    camera["who"] = me
    assert wf.needs_new_scan("asha") and wf.authenticate("asha") == (uid, key)

    wf.scan_again("asha", wf.authenticate("asha", PASSWORD))
    assert not wf.needs_new_scan("asha")
    assert wf.authenticate("asha") == (uid, key) == wf.authenticate("asha", PASSWORD)
    camera["who"] = me.like(0.37)                              # the old model can't tell them apart
    with pytest.raises(AuthError, match="face mismatch"):
        wf.authenticate("asha")
    camera["who"] = me
    assert wf.unlock("asha", locked, tmp_path / "back.txt").read_bytes() == b"locked with the old version"
    assert keys.DEVICE_KEY_PATH.read_bytes() == device


def test_old_scan_that_matches_gives_other_advice(setup, rng):
    from ui.state import friendly_error
    wf, camera = setup
    me = Person(rng)
    _old_account(wf, "asha", me, rng)
    camera["who"] = me.like(0.3)
    with pytest.raises(AuthError, match="already registered with another account") as err:
        wf.register("brother")
    title, tip = friendly_error(str(err.value))
    assert title == FACE_TAKEN and "log in once" in tip and "asha" not in title + tip


def test_scan_again_needs_the_right_key(setup, rng):
    wf, camera = setup
    uid, key = _register(wf, camera, "asha", Person(rng))
    before = tuple(wf.db.get_template(uid))
    for login in (None, (uid, keys.new_key()), (uid + 1, key)):
        with pytest.raises(AuthError, match="log in again"):
            wf.scan_again("asha", login)
    other = Person(rng)
    _register(wf, camera, "ravi", other)
    camera["who"] = other                                      # Ravi's face can't be put on Asha's account
    with pytest.raises(AuthError, match="already registered"):
        wf.scan_again("asha", (uid, key))
    assert tuple(wf.db.get_template(uid)) == before


def test_another_look_is_added_and_the_first_one_stays(setup, rng):
    wf, camera = setup
    me = Person(rng)
    login = _register(wf, camera, "asha", me)
    glasses = me.like(0.45)
    glasses.old = new_person(rng, 128)
    camera["who"] = glasses
    with pytest.raises(AuthError):
        wf.authenticate("asha")
    wf.scan_again("asha", login, add=True)
    for who in (glasses, me):
        camera["who"] = who
        assert wf.authenticate("asha") == login
    camera["who"] = Person(rng)                                # a stranger can't be added as a look
    with pytest.raises(AuthError, match="doesn't look like"):
        wf.scan_again("asha", login, add=True)
    for _ in range(4):
        camera["who"] = me.like(0.6)
        wf.scan_again("asha", login, add=True)
    helper = wf._helper(login[0], wf.db.get_template(login[0])["helper_data"])
    assert face_key.count_looks(helper) == face_key.MAX_LOOKS
    camera["who"] = me
    assert wf.authenticate("asha") == login


def test_how_long_checks_take_is_kept_without_names(setup, rng):
    wf, camera = setup
    _register(wf, camera, "asha", Person(rng))
    wf.authenticate("asha")
    rows = wf.db.check_times()
    assert [r["purpose"] for r in rows] == ["check", "register"] and all(r["seconds"] >= r["compare"] >= 0 for r in rows)
    assert set(rows[0].keys()) == {"id", "purpose", "ok", "seconds", "compare", "ts"}
