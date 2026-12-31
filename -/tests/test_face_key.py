import json

import numpy as np

from face import face_key, fuzzy
from tests.helpers import frames_of, new_person


def test_same_person_gets_key_back_through_fuzzy(rng, monkeypatch):
    monkeypatch.setattr(face_key, "FACE_MODE", "auto")
    me = new_person(rng)
    key, helper, salt = face_key.enroll_key(frames_of(me, rng, 10))
    assert len(key) == 32 and len(salt) == 16
    assert face_key.reproduce_key(frames_of(me, rng, 5), helper, salt) == key
    assert face_key.last_result["method"] == "fuzzy"


def test_single_embedding_works_too(rng):
    me = new_person(rng)
    key, helper, salt = face_key.enroll_key(np.mean(frames_of(me, rng, 10), axis=0))
    assert face_key.reproduce_key(np.mean(frames_of(me, rng, 5), axis=0), helper, salt) == key


def test_template_fallback_when_bits_too_noisy(rng, monkeypatch):
    me = new_person(rng)
    key, helper, salt = face_key.enroll_key(frames_of(me, rng, 10))
    monkeypatch.setattr(fuzzy, "reproduce_embeddings", lambda e, h: None)
    assert face_key.reproduce_key(frames_of(me, rng, 5), helper, salt) == key
    assert face_key.last_result["method"] == "template"
    assert face_key.last_result["score"] > face_key.MATCH_THRESHOLD


def test_stranger_gets_nothing(rng):
    key, helper, salt = face_key.enroll_key(frames_of(new_person(rng), rng, 10))
    for _ in range(20):
        assert face_key.reproduce_key(frames_of(new_person(rng), rng, 5), helper, salt) is None


def test_template_is_encrypted_and_key_not_stored(rng):
    me = new_person(rng)
    key, helper, _ = face_key.enroll_key(frames_of(me, rng, 10))
    data = json.loads(helper)
    assert key.hex() not in helper.decode()
    raw = np.float32(me).tobytes().hex()[:32]
    assert raw not in data["template"]


def test_other_laptop_cannot_use_template_fallback(rng, tmp_path, monkeypatch):
    me = new_person(rng)
    key, helper, salt = face_key.enroll_key(frames_of(me, rng, 10))
    monkeypatch.setattr(fuzzy, "reproduce_embeddings", lambda e, h: None)
    other_device = b"\x01" * 32
    assert face_key.reproduce_key(frames_of(me, rng, 5), helper, salt, device_key=other_device) is None


def test_template_only_mode(rng, monkeypatch):
    monkeypatch.setattr(face_key, "FACE_MODE", "template")
    me = new_person(rng)
    key, helper, salt = face_key.enroll_key(frames_of(me, rng, 10))
    assert "fuzzy" not in json.loads(helper)
    assert face_key.reproduce_key(frames_of(me, rng, 5), helper, salt) == key


def test_garbage_helper(rng):
    assert face_key.reproduce_key(frames_of(new_person(rng), rng, 5), b"{bad", b"") is None
