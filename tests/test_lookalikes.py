"""A brother was accepted in 26 of 30 webcam tries. Stronger model, PIN, register again."""
import hashlib
import json
import os

import numpy as np
import pytest

from app.workflow import AuthError, FaceBackend, OldFaceError, Workflow
from crypto import keys
from crypto.file_lock import lock_file
from eval import light_test
from face import face_key, match_model
from storage.db import Database
from tests.helpers import frames_of, new_person


def alike(person, rng, similarity):
    """Somebody whose face has exactly this similarity to `person`."""
    other = new_person(rng, person.size)
    other -= (other @ person) * person
    return similarity * person + np.sqrt(1 - similarity ** 2) * other / np.linalg.norm(other)


class Camera:
    """The person in front of the camera: `face` for the new model, `old` for the old one."""

    def __init__(self, rng):
        self.rng, self.face, self.old, self.used = rng, None, None, 0

    def look(self):
        self.used += 1
        return np.stack(frames_of(self.face, self.rng, 5, noise=0.05))

    def look_old(self):
        both = np.hstack([self.old, self.old])
        return np.stack([both] * 5)


@pytest.fixture
def world(rng, monkeypatch):
    device = keys.new_key()
    monkeypatch.setattr(keys, "load_device_key", lambda *a: device)
    db, cam = Database(":memory:"), Camera(rng)
    backend = FaceBackend(cam.look, lambda: True, face_key.enroll_key, face_key.reproduce_key,
                          is_old=face_key.is_old, old_embedding=cam.look_old,
                          prove_old=face_key.prove_old, store_face=face_key.store_face)
    cam.db, cam.device = db, device
    cam.wf = lambda pin=None: Workflow(db, backend, max_failures=99, pin=pin)
    cam.me, cam.me_old = new_person(rng, 512), new_person(rng, 128)
    return cam


def register(cam, name="me"):
    cam.face = cam.me
    wf = cam.wf()
    wf.register(name)
    return wf.last_backup_codes


def register_old(cam, version, name="me"):
    """A registration made by an earlier version of the app, and its key."""
    key = keys.new_key()
    data = {"v": version,
            "template": keys.encrypt(cam.device, cam.me_old.astype(np.float32).tobytes(), "template").hex(),
            "wrapped_match": keys.wrap_key(cam.device, key, "face-match").hex()}
    uid = cam.db.add_user(name)
    cam.db.save_template(uid, json.dumps(data).encode(), os.urandom(16),
                         hashlib.sha256(b"face-key-check:" + key).digest())
    return uid, key


def test_a_brother_is_refused_and_the_owner_is_not(world, rng):
    register(world)
    world.wf()._authenticate("me")
    world.face = alike(world.me, rng, 0.45)        # the closest brother/sister on public photos
    with pytest.raises(AuthError):
        world.wf()._authenticate("me")


def test_nothing_changes_the_stored_face_by_itself(world):
    register(world)
    before = bytes(world.db.get_template(1)["helper_data"])
    world.wf()._authenticate("me")
    assert bytes(world.db.get_template(1)["helper_data"]) == before


@pytest.mark.parametrize("version", [1, 2])
def test_old_registration_opens_nothing_but_can_register_again(world, rng, tmp_path, version):
    uid, key = register_old(world, version)
    (tmp_path / "a.txt").write_text("hello")
    locked, _ = lock_file(tmp_path / "a.txt", key, None)
    world.face, world.old = world.me, world.me_old
    with pytest.raises(OldFaceError):
        world.wf().unlock("me", locked, tmp_path / "out.txt")
    assert world.used == 0                         # said before the camera starts
    world.old = alike(world.me_old, rng, 0.683)    # the brother's best webcam score
    with pytest.raises(AuthError):
        world.wf().replace_face("me")
    assert face_key.is_old(world.db.get_template(uid)["helper_data"])
    world.old = world.me_old
    world.wf().replace_face("me")
    out = world.wf().unlock("me", locked, tmp_path / "out.txt")
    assert out.read_text() == "hello"


def test_a_backup_code_replaces_a_mixed_face_once(world, rng):
    codes = register(world)
    world.face = new_person(rng, 512)              # the stored face does not fit any more
    with pytest.raises(AuthError):
        world.wf().replace_face("me")
    with pytest.raises(AuthError):
        world.wf().replace_face("me", "WRONG-CODE")
    world.wf().replace_face("me", codes[0])
    world.wf()._authenticate("me")
    assert world.wf().codes_left("me") == 7
    with pytest.raises(AuthError):
        world.wf().replace_face("me", codes[0])


def test_pin_is_needed_besides_the_face(world, rng):
    codes = register(world)
    _, key = world.wf()._authenticate("me")
    with pytest.raises(ValueError):
        world.wf().set_pin("me", "12")
    world.wf().set_pin("me", "4821")
    assert face_key.has_pin(world.db.get_template(1)["helper_data"])
    for wrong in (None, "4822"):
        with pytest.raises(AuthError):
            world.wf(wrong)._authenticate("me")
    assert world.wf("4821")._authenticate("me") == (1, key)
    world.face = new_person(rng, 512)
    with pytest.raises(AuthError):                 # the PIN alone is not enough either
        world.wf("4821")._authenticate("me")
    world.face = world.me
    world.wf("4821").replace_face("me")            # keeps the PIN
    with pytest.raises(AuthError):
        world.wf()._authenticate("me")
    world.wf().replace_face("me", codes[0])        # forgotten PIN: a code removes it
    assert world.wf()._authenticate("me") == (1, key)


def test_turning_the_pin_off_needs_the_pin(world):
    register(world)
    world.wf().set_pin("me", "4821")
    with pytest.raises(AuthError):
        world.wf().set_pin("me", None)
    world.wf("4821").set_pin("me", None)
    world.wf()._authenticate("me")


def test_align_puts_the_eyes_where_the_model_expects_them():
    turn = np.array([[np.cos(0.3), -np.sin(0.3)], [np.sin(0.3), np.cos(0.3)]])
    five = match_model.PLACES @ turn.T * 2.5 + [300, 90]
    m = match_model._move_to_places(five)
    assert five @ m[:, :2].T + m[:, 2] == pytest.approx(match_model.PLACES, abs=1e-6)


def test_light_test_never_stores_a_face(world):
    register(world)
    session = type("S", (), {"get_embedding": lambda s: world.look(), "pictures": []})
    template = world.db.get_template(1)
    rows = light_test.run_tries(session, template, 3, report=lambda *_: None)
    assert [r[0] for r in rows] == [True] * 3
    assert bytes(world.db.get_template(1)["helper_data"]) == bytes(template["helper_data"])
