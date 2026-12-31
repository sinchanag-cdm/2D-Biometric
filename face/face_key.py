"""face/face_key.py - face -> 32-byte key, for app/workflow.py's FaceBackend (Member 3).

    enroll_key(embedding)                    -> (key32, helper_data, salt)
    reproduce_key(embedding, helper, salt, pin=...) -> key32, or None

The key itself is RANDOM (a proper 256-bit key). The face is one of the ways to get it back:

  1. Fuzzy extractor (face/fuzzy.py): the face rebuilds a secret through the error-
     correcting code; that secret unwraps the key. The face really is the key.
  2. Template match (the backup plan, section 11.5 of the notes): if the bits are too
     noisy, compare the face with the stored average face. If similarity is above
     MATCH_THRESHOLD, the key stored wrapped with this laptop's device key is released.
     More reliable with a 2D webcam, but the binding between face and key is weaker.

Liveness is checked by the workflow BEFORE either of these, so a photo cannot pass.

helper_data is JSON. The face template inside it is encrypted with the device key.
`embedding` may be one embedding or a list of embeddings (several frames).
"""
import json
import os

import numpy as np

from crypto import keys
from face import fuzzy

# "auto": fuzzy first, then template match.  "fuzzy": fuzzy only.  "template": match only.
# "template" was chosen from the face trials: the fuzzy key worked in 37.5% of the tries
# (0% in dim light), the template match in all of them.
FACE_MODE = "template"
# Similarity needed for the template match, with the model in face/match_model.py.
# Public photos: brothers, sisters and strangers stayed at or below 0.45, identical twins
# reached 0.64, and the right person was normally 0.55 to 0.85. Tune it for YOUR data with
# eval/run_face_trials.py, but never below 0.45.
MATCH_THRESHOLD = 0.50
VERSION = 3                 # 1 and 2 = registered with FaceNet, which mixed up brothers

# A face registered with FaceNet is never good enough to open files. It may only be used
# ONCE, with a clearly higher score, to register the face again (see prove_old()).
OLD_PROOF_SCORE = 0.72
OLD_SIZE = 128
MIN_PIN = 4

# What the last reproduce_key() call did, for the UI and the logs (no secrets in here).
last_result = {"method": None, "score": None}


def _unit(v):
    v = np.asarray(v, dtype=np.float64)
    return v / (np.linalg.norm(v) or 1.0)


def _data(helper_data):
    try:
        data = json.loads(helper_data)
        return data if isinstance(data, dict) else {}
    except (ValueError, TypeError):
        return {}


def is_old(helper_data) -> bool:
    """True if this face was registered with the old model and must be registered again."""
    return _data(helper_data).get("v", VERSION) < VERSION


def has_pin(helper_data) -> bool:
    return "pin_salt" in _data(helper_data)


def _with_pin(secret, pin, pin_salt):
    """The PIN becomes part of the key, so a right face with a wrong PIN opens nothing."""
    return keys.hkdf(secret + keys.key_from_password(pin, pin_salt), "facelock-pin", pin_salt)


def enroll_key(embedding, device_key=None):
    key = keys.new_key()
    return (key, *store_face(key, embedding, device_key))


def store_face(key, embedding, device_key=None, pin=None):
    """(helper_data, salt) that gives `key` back for this face, and for this PIN if given."""
    device_key = device_key or keys.load_device_key()
    embeddings = list(np.atleast_2d(np.asarray(embedding, dtype=np.float64)))
    data = {"v": VERSION}
    lock = lambda secret: secret                                                  # noqa: E731
    if pin:
        if len(pin) < MIN_PIN:
            raise ValueError(f"The PIN needs at least {MIN_PIN} characters")
        pin_salt = os.urandom(16)
        data["pin_salt"] = pin_salt.hex()
        lock = lambda secret: _with_pin(secret, pin, pin_salt)                    # noqa: E731

    if FACE_MODE in ("auto", "fuzzy"):
        helper, face_key = fuzzy.enrol_embeddings(embeddings)
        data["fuzzy"] = helper.decode()
        data["wrapped_fuzzy"] = keys.wrap_key(lock(face_key), key, "face-fuzzy").hex()
    if FACE_MODE in ("auto", "template"):
        template = _unit(np.mean(np.stack(embeddings), axis=0))
        data["template"] = keys.encrypt(
            device_key, template.astype(np.float32).tobytes(), "template").hex()
        data["wrapped_match"] = keys.wrap_key(lock(device_key), key, "face-match").hex()

    salt = bytes.fromhex(json.loads(data["fuzzy"])["salt"]) if "fuzzy" in data else os.urandom(16)
    return json.dumps(data).encode(), salt


def reproduce_key(embedding, helper_data, salt=None, device_key=None, pin=None):
    last_result.update(method=None, score=None)
    data = _data(helper_data)
    if not data or is_old(helper_data):
        return None
    embeddings = list(np.atleast_2d(np.asarray(embedding, dtype=np.float64)))

    def unlock(secret, field, label, method):
        if "pin_salt" in data:
            secret = _with_pin(secret, pin or "", bytes.fromhex(data["pin_salt"]))
        try:
            key = keys.unwrap_key(secret, bytes.fromhex(data[field]), label)
        except keys.WrongKeyError:
            last_result["method"] = "wrong pin" if "pin_salt" in data else None
            return None
        last_result["method"] = method
        return key

    # 1. fuzzy extractor
    if "fuzzy" in data and FACE_MODE in ("auto", "fuzzy"):
        face_key = fuzzy.reproduce_embeddings(embeddings, data["fuzzy"].encode())
        key = unlock(face_key, "wrapped_fuzzy", "face-fuzzy", "fuzzy") if face_key else None
        if key:
            return key

    # 2. template match (backup plan)
    if "template" in data and FACE_MODE in ("auto", "template"):
        device_key = device_key or keys.load_device_key()
        if _score(embeddings, data, device_key) >= MATCH_THRESHOLD:
            return unlock(device_key, "wrapped_match", "face-match", "template")
    return None


def _score(embeddings, data, device_key):
    try:
        template = np.frombuffer(
            keys.decrypt(device_key, bytes.fromhex(data["template"]), "template"), dtype=np.float32)
    except keys.WrongKeyError:
        return -1.0
    face = _unit(np.mean(np.stack(embeddings), axis=0))
    if template.size != face.size:
        return -1.0
    score = float(np.dot(_unit(template), face))
    last_result["score"] = round(score, 3)
    return score


def prove_old(embedding, helper_data, device_key=None):
    """The key of a face registered with FaceNet, or None. Only for registering again.

    embedding: rows from embed.embed_for_match(), [version 2 numbers | version 1 numbers].
    """
    last_result.update(method=None, score=None)
    data = _data(helper_data)
    if not is_old(helper_data) or "template" not in data:
        return None
    rows = np.atleast_2d(np.asarray(embedding, dtype=np.float64))
    rows = rows[:, OLD_SIZE:] if data.get("v", 1) == 1 else rows[:, :OLD_SIZE]
    device_key = device_key or keys.load_device_key()
    if _score(list(rows), data, device_key) < OLD_PROOF_SCORE:
        return None
    return keys.unwrap_key(device_key, bytes.fromhex(data["wrapped_match"]), "face-match")
