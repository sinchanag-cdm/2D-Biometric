"""Other glasses and hair from ONE scan: face/looks.py, face/face_key.py and the workflow. Made-up numbers."""
import json

import numpy as np
import pytest

from app.workflow import LEARN_FROM, LEARN_SECONDS, AuthError, FaceBackend, Workflow
from face import face_key, looks
from storage.db import Database
from tests.helpers import new_person


def _unit(v):
    return v / np.linalg.norm(v)


class Person:
    def __init__(self, rng):
        self.face, self.worn = new_person(rng, 512), {s: new_person(rng, 512) for s in looks.STYLES}

    def wearing(self, style, strength):
        return _unit(self.face * np.sqrt(1 - strength ** 2) + self.worn[style] * strength) if style else self.face

    def scan(self, style=None, strength=0.9, camera=True):
        own = self.wearing(style, strength)

        def drawn(new):
            return np.stack([_unit(own * np.sqrt(1 - strength ** 2) + self.worn[new] * strength)] * 3)
        return face_key.Faces(np.stack([own] * 5), None, drawn if camera else None)


@pytest.fixture
def key32():
    from crypto import keys
    return keys.new_key()


@pytest.mark.parametrize("style", looks.STYLES)
def test_one_scan_is_enough_for_glasses_and_hair(rng, key32, style):
    me = Person(rng)
    helper, salt = face_key.store_face(key32, me.scan())
    assert float(me.face @ me.wearing(style, 0.9)) < 0.5                  # the plain scan alone would refuse it
    assert face_key.reproduce_key(me.scan(style), helper, salt) == key32
    assert face_key.count_looks(helper) == 1 and face_key.has_drawn_looks(helper)
    for s in (None, *looks.STYLES):
        assert face_key.reproduce_key(Person(rng).scan(s), helper, salt) is None


def test_registered_with_glasses_and_checked_without(rng, key32):
    me = Person(rng)
    me.worn = {s: me.worn["thin round"] for s in looks.STYLES}
    helper, salt = face_key.store_face(key32, me.scan("thin round", camera=False))      # only the real look
    assert face_key.reproduce_key(me.scan(camera=False), helper, salt) is None
    assert face_key.reproduce_key(me.scan(), helper, salt) == key32


def test_drawn_glasses_are_not_compared_with_drawn_glasses(rng, key32):
    """Two people with the same drawn glasses must not become alike."""
    me, other = Person(rng), Person(rng)
    other.worn = me.worn
    helper, salt = face_key.store_face(key32, me.scan())
    other.face = _unit(0.35 * me.face + np.sqrt(1 - 0.35 ** 2) * other.face)
    assert face_key.reproduce_key(other.scan(), helper, salt) is None


def test_looks_are_encrypted_and_learned_ones_dont_push_them_out(rng, key32):
    me = Person(rng)
    helper, _ = face_key.store_face(key32, me.scan())
    assert np.float32(me.wearing("fringe", 0.9)).tobytes().hex()[:32] not in helper.decode()
    for _ in range(4):
        helper = face_key.add_look(key32, me.scan(), helper)
    made = [x["made"] for x in json.loads(helper)["looks"] if "made" in x]
    assert made == list(looks.STYLES) and face_key.count_looks(helper) == face_key.MAX_LOOKS


def test_drawing_changes_only_a_copy():
    face = np.full((112, 112, 3), 170, np.uint8)
    for style in looks.STYLES:
        new = looks.draw(face, style)
        assert new.shape == face.shape and new.dtype == np.uint8 and (new != face).any()
        assert (new[75:] == 170).mean() > 0.95                            # mouth and chin stay as they are
    assert (face == 170).all()


# ---------- workflow ----------
def _workflow(tmp_path, draws=True):
    camera, now = {}, [1000.0]
    wf = Workflow(Database(tmp_path / "app.db"), FaceBackend(
        lambda: camera["scan"], lambda: True, face_key.enroll_key, face_key.reproduce_key,
        store_face=face_key.store_face, add_look=face_key.add_look, needs_new_scan=face_key.needs_new_scan,
        has_drawn_looks=face_key.has_drawn_looks, draw_looks=face_key.draw_looks), clock=lambda: now[0])
    return wf, camera, now


def _similar(me, rng, how):
    other = new_person(rng, 512)
    other = _unit(other - other @ me.face * me.face)
    return face_key.Faces(np.stack([how * me.face + np.sqrt(1 - how ** 2) * other] * 5))


def test_account_without_drawn_looks_gets_them_at_the_next_check(tmp_path, rng):
    import threading
    wf, camera, _ = _workflow(tmp_path)
    me = Person(rng)
    camera["scan"] = me.scan(camera=False)
    wf.register("asha")
    login = wf.new_login
    camera["scan"] = me.scan("fringe")
    with pytest.raises(AuthError):
        wf.authenticate("asha")
    camera["scan"] = me.scan()
    assert wf.authenticate("asha") == login
    [t.join() for t in threading.enumerate() if t.name == "draw-looks"]
    camera["scan"] = me.scan("fringe")
    assert wf.authenticate("asha") == login


def test_almost_recognised_then_the_password_teaches_the_look(tmp_path, rng):
    wf, camera, now = _workflow(tmp_path)
    me = Person(rng)
    camera["scan"] = me.scan(camera=False)
    wf.register("asha")
    login = wf.new_login
    wf.set_password("asha", login, "aB3$xy")
    today = _similar(me, rng, 0.46)

    def refused(scan):
        camera["scan"] = scan
        with pytest.raises(AuthError):
            wf.authenticate("asha")

    refused(today)
    with pytest.raises(AuthError):
        wf.authenticate("asha", "wrong1")                                # a wrong password teaches nothing
    now[0] += LEARN_SECONDS + 1
    wf.authenticate("asha", "aB3$xy")
    assert not wf.learned                                                # too long ago
    refused(_similar(me, rng, LEARN_FROM - 0.05))
    wf.authenticate("asha", "aB3$xy")
    assert not wf.learned                                                # not similar enough, like a brother
    refused(today)
    assert wf.authenticate("asha", "aB3$xy") == login and wf.learned
    assert wf.authenticate("asha") == login                              # the same look works now
