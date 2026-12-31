"""face/face_key.py - face -> 32-byte key, for app/workflow.py's FaceBackend (Member 3).

    enroll_key(embedding)                    -> (key32, helper_data, salt)
    reproduce_key(embedding, helper, salt)   -> key32, or None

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
# Cosine similarity needed for the template match. Tune it with eval/run_face_trials.py:
# pick the value where FAR and FRR are both lowest for YOUR data.
MATCH_THRESHOLD = 0.56

# What the last reproduce_key() call did, for the UI and the logs (no secrets in here).
last_result = {"method": None, "score": None}


def _as_list(embedding):
    arr = np.asarray(embedding, dtype=np.float64)
    return list(np.atleast_2d(arr))


def _unit(v):
    v = np.asarray(v, dtype=np.float64)
    return v / (np.linalg.norm(v) or 1.0)


def enroll_key(embedding, device_key=None):
    device_key = device_key or keys.load_device_key()
    embeddings = _as_list(embedding)
    key = keys.new_key()
    template = _unit(np.mean(np.stack(embeddings), axis=0))
    data = {"v": 1}

    if FACE_MODE in ("auto", "fuzzy"):
        helper, face_key = fuzzy.enrol_embeddings(embeddings)
        data["fuzzy"] = helper.decode()
        data["wrapped_fuzzy"] = keys.wrap_key(face_key, key, "face-fuzzy").hex()
    if FACE_MODE in ("auto", "template"):
        data["template"] = keys.encrypt(
            device_key, template.astype(np.float32).tobytes(), "template").hex()
        data["wrapped_match"] = keys.wrap_key(device_key, key, "face-match").hex()

    salt = bytes.fromhex(json.loads(data["fuzzy"])["salt"]) if "fuzzy" in data else os.urandom(16)
    return key, json.dumps(data).encode(), salt


def reproduce_key(embedding, helper_data, salt=None, device_key=None):
    last_result.update(method=None, score=None)
    try:
        data = json.loads(helper_data)
    except (ValueError, TypeError):
        return None
    embeddings = _as_list(embedding)

    # 1. fuzzy extractor
    if "fuzzy" in data and FACE_MODE in ("auto", "fuzzy"):
        face_key = fuzzy.reproduce_embeddings(embeddings, data["fuzzy"].encode())
        if face_key is not None:
            try:
                key = keys.unwrap_key(face_key, bytes.fromhex(data["wrapped_fuzzy"]), "face-fuzzy")
                last_result["method"] = "fuzzy"
                return key
            except keys.WrongKeyError:
                pass

    # 2. template match (backup plan)
    if "template" in data and FACE_MODE in ("auto", "template"):
        device_key = device_key or keys.load_device_key()
        try:
            template = np.frombuffer(
                keys.decrypt(device_key, bytes.fromhex(data["template"]), "template"),
                dtype=np.float32)
        except keys.WrongKeyError:
            return None
        score = float(np.dot(_unit(template), _unit(np.mean(np.stack(embeddings), axis=0))))
        last_result["score"] = round(score, 3)
        if score >= MATCH_THRESHOLD:
            last_result["method"] = "template"
            return keys.unwrap_key(device_key, bytes.fromhex(data["wrapped_match"]), "face-match")
    return None
