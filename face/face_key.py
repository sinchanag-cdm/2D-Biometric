"""face/face_key.py - face -> 32-byte key, for app/workflow.py's FaceBackend (Member 3).

    enroll_key(faces)                  -> (key32, helper_data, salt)       a new random key
    store_face(key, faces)             -> (helper_data, salt)              another scan for the SAME key
    add_look(key, faces, helper_data)  -> helper_data                      one more look, such as glasses
    reproduce_key(faces, helper, salt) -> key32, or None

The key is RANDOM (os.urandom, 256 bits). It is never made from a name and never stored. The
face is a way to get it back, in two steps:

  1. Fuzzy extractor (face/fuzzy.py): the face rebuilds a secret through the error-correcting
     code; that secret, together with data/device.key, unwraps the key.
  2. Template match, if too many bits differ: the face is compared with the stored average face.
     At MATCH_THRESHOLD or above, the copy of the key wrapped with data/device.key is released.

The secret of step 1 is short (15 bits per block of 127), so alone it could be guessed. That is
why the device key is part of both steps, and why app/workflow.py stores all of helper_data
encrypted with the device key: the database alone is not enough to start guessing.

Which model made the numbers matters. "arcface" (face/match_model.py, 512 numbers) is used for
everything new. Accounts of earlier versions were registered with "facenet" (128 numbers). That
model let a brother in, so needs_new_scan() tells the app to ask for one new scan; the key, and
so every locked file, stays the same.

`faces`: a Faces object from the camera, or an array with one row per picture.
Liveness is checked by the workflow BEFORE any of this, so a photo does not get here.
"""
import json
import os

import numpy as np

from crypto import keys
from face import fuzzy, looks

# "auto": fuzzy first, then template match.  "fuzzy": fuzzy only.  "template": match only.
FACE_MODE = "auto"
VERSION = 3
MODELS = {512: "arcface", 128: "facenet"}
# Similarity needed for the template match. arcface: brothers, sisters and strangers stayed at or
# below 0.45 on public photos and a real brother at 0.37 on the webcam. See eval/results/RESULTS.md.
MATCH_THRESHOLDS = {"arcface": 0.50, "facenet": 0.70}
MATCH_THRESHOLD = MATCH_THRESHOLDS["facenet"]      # the name earlier scripts use
# A new look must still be recognisably the same person, even if it is too different to open files.
LOOK_THRESHOLD = 0.40
# Almost good enough: compare once more with glasses drawn on the new pictures, see face/looks.py.
TRY_GLASSES = 0.30
MAX_LOOKS = 3

# What the last reproduce_key() call did, for the logs (no secrets in here).
last_result = {"method": None, "score": None}


class Faces:
    """The pictures of one check. `rows`: numbers of the new model. `older()`: of FaceNet, calculated
    only when an account of an earlier version has to be compared. `drawn(style)`: of the new model, for the
    same pictures with glasses or a fringe drawn on (face/looks.py)."""
    def __init__(self, rows, older=None, drawn=None):
        self.rows = np.atleast_2d(np.asarray(rows, dtype=np.float64))
        self._make, self._older = older, None
        self._draw, self._drawn = drawn, {}

    def drawn(self, style):
        """Rows, or None if the pictures are not there (any more)."""
        if style not in self._drawn and self._draw is not None:
            self._drawn[style] = np.atleast_2d(np.asarray(self._draw(style), dtype=np.float64))
        return self._drawn.get(style)

    def older(self):
        if self._older is None and self._make is not None:
            self._older = np.atleast_2d(np.asarray(self._make(), dtype=np.float64))
        return self._older


class NotTheSamePerson(ValueError):
    pass


def _unit(v):
    v = np.asarray(v, dtype=np.float64)
    return v / (np.linalg.norm(v) or 1.0)


def _average(rows):
    return _unit(np.mean(rows, axis=0))


def _rows(faces, model="arcface"):
    """The numbers made by `model`, or None if there are none."""
    if isinstance(faces, Faces):
        return faces.rows if model == "arcface" else faces.older()
    rows = np.atleast_2d(np.asarray(faces, dtype=np.float64))
    return rows if MODELS.get(rows.shape[1], "facenet") == model else None


def _own_model(faces):
    if isinstance(faces, Faces):
        return "arcface"
    return MODELS.get(np.atleast_2d(np.asarray(faces)).shape[1], "facenet")


def _data(helper_data) -> dict:
    try:
        data = json.loads(helper_data)
        return data if isinstance(data, dict) else {}
    except (ValueError, TypeError):
        return {}


def needs_new_scan(helper_data) -> bool:
    """True for an account of an earlier version, registered with the old face model."""
    data = _data(helper_data)
    return bool(data) and data.get("model", "facenet") != "arcface"


def count_looks(helper_data) -> int:
    return sum("made" not in look for look in _data(helper_data).get("looks", [])) or 1


def has_drawn_looks(helper_data) -> bool:
    return any("made" in look for look in _data(helper_data).get("looks", []))


def _bound(face_secret: bytes, device_key: bytes) -> bytes:
    return keys.hkdf(face_secret + device_key, "face-and-device")


def _drawn_looks(key, faces, device_key) -> list:
    """Looks with glasses and other hair, from the pictures of one scan. Compared by template only."""
    if not isinstance(faces, Faces) or FACE_MODE == "fuzzy":
        return []
    rows = [(style, faces.drawn(style)) for style in looks.STYLES]
    return [{**_make_look(key, r, device_key, with_fuzzy=False), "made": style} for style, r in rows if r is not None]


def draw_looks(key, embedding, helper_data, device_key=None) -> bytes:
    """Add those looks to an account that was scanned before they existed."""
    data = _data(helper_data)
    device_key = device_key or keys.load_device_key()
    data["looks"] = [x for x in data["looks"] if "made" not in x] + _drawn_looks(key, embedding, device_key)
    return json.dumps(data).encode()


def _make_look(key, rows, device_key, with_fuzzy=True) -> dict:
    look = {}
    if with_fuzzy and FACE_MODE in ("auto", "fuzzy"):
        helper, secret = fuzzy.enrol_embeddings(list(rows))
        look["fuzzy"] = helper.decode()
        look["wrapped_fuzzy"] = keys.wrap_key(_bound(secret, device_key), key, "face-fuzzy-2").hex()
    if FACE_MODE in ("auto", "template"):
        look["template"] = keys.encrypt(device_key, _average(rows).astype(np.float32).tobytes(), "template").hex()
        look["wrapped_match"] = keys.wrap_key(device_key, key, "face-match").hex()
    return look


def enroll_key(embedding, device_key=None):
    key = keys.new_key()
    return (key, *store_face(key, embedding, device_key))


def store_face(key, embedding, device_key=None):
    """(helper_data, salt) that gives `key` back for this face."""
    device_key = device_key or keys.load_device_key()
    model = _own_model(embedding)
    look = _make_look(key, _rows(embedding, model), device_key)
    data = {"v": VERSION, "model": model, "looks": [look, *_drawn_looks(key, embedding, device_key)]}
    salt = bytes.fromhex(json.loads(look["fuzzy"])["salt"]) if "fuzzy" in look else os.urandom(16)
    return json.dumps(data).encode(), salt


def add_look(key, embedding, helper_data, device_key=None) -> bytes:
    """Remember one more look of the SAME person. The newest ones are kept, and always the first."""
    device_key = device_key or keys.load_device_key()
    data = _data(helper_data)
    rows = _rows(embedding, data.get("model"))
    best = max((_score(rows, look, device_key) for look in data.get("looks", [])), default=-1.0)
    if rows is None or best < LOOK_THRESHOLD:
        raise NotTheSamePerson("This doesn't look like the person of this account")
    real = [x for x in data["looks"] if "made" not in x] + [_make_look(key, rows, device_key)]
    data["looks"] = (real[:1] + real[1:][-(MAX_LOOKS - 1):]) + [x for x in data["looks"] if "made" in x]
    return json.dumps(data).encode()


def _score(rows, look, device_key) -> float:
    try:
        template = np.frombuffer(keys.decrypt(device_key, bytes.fromhex(look["template"]), "template"),
                                 dtype=np.float32)
    except (keys.WrongKeyError, KeyError, ValueError):
        return -1.0
    face = _average(rows)
    return float(np.dot(_unit(template), face)) if template.size == face.size else -1.0


def _by_fuzzy(rows, look, device_key, old):
    if "fuzzy" not in look or FACE_MODE not in ("auto", "fuzzy"):
        return None
    secret = fuzzy.reproduce_embeddings(list(rows), look["fuzzy"].encode())
    if secret is None:
        return None
    try:
        if old:
            return keys.unwrap_key(secret, bytes.fromhex(look["wrapped_fuzzy"]), "face-fuzzy")
        return keys.unwrap_key(_bound(secret, device_key), bytes.fromhex(look["wrapped_fuzzy"]), "face-fuzzy-2")
    except keys.WrongKeyError:
        return None


def reproduce_key(embedding, helper_data, salt=None, device_key=None):
    last_result.update(method=None, score=None)
    data = _data(helper_data)
    if not data:
        return None
    model, old = data.get("model", "facenet"), "looks" not in data
    rows = _rows(embedding, model)
    if rows is None:
        return None
    device_key = device_key or keys.load_device_key()
    known = [data] if old else data["looks"]                # the old form holds one look itself
    scores = [_score(rows, look, device_key) for look in known]
    best = int(np.argmax(scores))
    if model == "arcface" and isinstance(embedding, Faces) and TRY_GLASSES <= scores[best] < MATCH_THRESHOLDS[model]:
        # Registered with glasses and not wearing them now? Only looks that were really scanned count here:
        # comparing drawn glasses with drawn glasses would make everybody a bit more alike.
        for style in looks.GLASSES:
            drawn = embedding.drawn(style)
            for i, look in enumerate(known if drawn is not None else ()):
                if "made" not in look and (score := _score(drawn, look, device_key)) > scores[best]:
                    scores[i], best, rows = score, i, drawn
    if scores[best] > -1:
        last_result["score"] = round(scores[best], 3)
    enough = scores[best] >= MATCH_THRESHOLDS[model]

    # The fuzzy key may never let in a face that the comparison refuses (except in "fuzzy" mode,
    # and for accounts of earlier versions, which worked like that).
    if enough or old or FACE_MODE == "fuzzy":
        key = _by_fuzzy(rows, known[best], device_key, old)
        if key is not None:
            last_result["method"] = "fuzzy"
            return key
    if enough and FACE_MODE in ("auto", "template"):
        try:
            key = keys.unwrap_key(device_key, bytes.fromhex(known[best]["wrapped_match"]), "face-match")
        except (keys.WrongKeyError, KeyError):
            return None
        last_result["method"] = "template"
        return key
    return None
