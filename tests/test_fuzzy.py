import json

import numpy as np

from crypto import keys
from face import fuzzy
from tests.helpers import frames_of, new_person


def test_same_person_reproduces_key(rng):
    me = new_person(rng)
    helper, key = fuzzy.enrol_embeddings(frames_of(me, rng, 10))
    assert len(key) == 32
    assert fuzzy.reproduce_embeddings(frames_of(me, rng, 5), helper) == key


def test_same_person_new_session_success_rate(rng):
    me = new_person(rng)
    helper, key = fuzzy.enrol_embeddings(frames_of(me, rng, 10))
    wins = sum(fuzzy.reproduce_embeddings(frames_of(me, rng, 5), helper) == key for _ in range(30))
    assert wins >= 27            # at least 90% with this (synthetic) noise level


def test_different_person_gets_none(rng):
    me = new_person(rng)
    helper, _ = fuzzy.enrol_embeddings(frames_of(me, rng, 10))
    for _ in range(30):
        other = new_person(rng)
        assert fuzzy.reproduce_embeddings(frames_of(other, rng, 5), helper) is None


def test_corrupted_helper_data_gives_none(rng):
    me = new_person(rng)
    helper, _ = fuzzy.enrol_embeddings(frames_of(me, rng, 10))
    probe = frames_of(me, rng, 5)
    assert fuzzy.reproduce_embeddings(probe, b"not json") is None
    h = json.loads(helper)
    h["check"] = keys.new_key().hex()            # wrong check value
    assert fuzzy.reproduce_embeddings(probe, json.dumps(h).encode()) is None
    h = json.loads(helper)
    h["offset"] = h["offset"][:10]                      # truncated
    assert fuzzy.reproduce_embeddings(probe, json.dumps(h).encode()) is None


def _flip_offset_bits(helper, count, rng):
    """Flipping helper bits has the same effect as the face giving `count` wrong bits."""
    h = json.loads(helper)
    bits = np.unpackbits(np.frombuffer(bytes.fromhex(h["offset"]), dtype=np.uint8))
    idx = rng.choice(h["bits"], size=count, replace=False)
    bits[idx] ^= 1
    h["offset"] = np.packbits(bits).tobytes().hex()
    return json.dumps(h).encode()


def test_flips_below_and_above_the_limit(rng):
    me = new_person(rng)
    enrol_frames = frames_of(me, rng, 10, noise=0.0)
    helper, key = fuzzy.enrol_embeddings(enrol_frames)
    t = fuzzy.correctable_bits()
    assert t == 27
    assert fuzzy.reproduce_embeddings(enrol_frames, _flip_offset_bits(helper, t, rng)) == key
    assert fuzzy.reproduce_embeddings(enrol_frames, _flip_offset_bits(helper, t + 15, rng)) is None


def test_helper_data_does_not_contain_the_key(rng):
    me = new_person(rng)
    helper, key = fuzzy.enrol_embeddings(frames_of(me, rng, 10))
    assert key.hex() not in helper.decode()
    assert set(json.loads(helper)) == {"v", "n", "k", "dims", "offset", "bits", "salt", "check"}


def test_512_numbers_use_four_blocks(rng):
    me = new_person(rng, dim=512)
    helper, key = fuzzy.enrol_embeddings(frames_of(me, rng, 10))
    assert json.loads(helper)["bits"] == 4 * fuzzy.BCH_N
    assert fuzzy.reproduce_embeddings(frames_of(me, rng, 5), helper) == key


def test_bit_error_rate(rng):
    me, other = new_person(rng), new_person(rng)
    same = fuzzy.bit_error_rate(*frames_of(me, rng, 2))
    diff = fuzzy.bit_error_rate(me, other)
    assert same < 0.2 < 0.35 < diff


def test_fast_code_is_the_same_as_galois(rng):
    """Faces registered with the galois version must keep opening their files."""
    fast, slow = fuzzy._code(127, 15), fuzzy._Galois(127, 15)
    assert fast.t == slow.t == 27
    for flips in [*range(0, 32), 45, 63] * 3:
        message = rng.integers(0, 2, 15, dtype=np.uint8)
        word = fast.encode(message)
        assert (word == slow.encode(message)).all()
        word[rng.choice(127, flips, replace=False)] ^= 1
        (m1, n1), (m2, n2) = fast.decode(word), slow.decode(word)
        assert n1 == n2 and (n1 < 0 or (m1 == m2).all())
        assert n1 == flips or flips > 27
