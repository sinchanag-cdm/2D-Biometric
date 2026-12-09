"""
auth/stubs.py

STUBS = fake stand-ins for your teammates' modules, so you can build and
test the controller before their real code exists.

In Phase 5 these are replaced by the real functions:
    fake_liveness(...)  ->  Member 4's run_challenge()
    fake_face(...)      ->  Member 3's reproduce(frames, helper_data)
Both real versions will be used in exactly the same way, so the controller
itself does not need to change.
"""


def fake_liveness(passes: bool = True):
    """Returns a function that always says 'live person' (True) or 'not
    live' (False), like Member 4's run_challenge() would."""
    def check() -> bool:
        return passes
    return check


def fake_face(secret):
    """Returns a function that always gives back `secret` (bytes) as if the
    face was recognised, or None as if it was not, like Member 3's
    reproduce(...) would."""
    def check():
        return secret
    return check


# ---------------------------------------------------------------------------
# A fake version of Member 3's whole face module (enrol + reproduce), used by
# vault.py and main.py until the real one exists.
# ---------------------------------------------------------------------------

import hashlib
import os


class StubFaceModule:
    """
    Pretends to be Member 3's face module. It has the same two functions
    as the agreed interface:
        enrol(frames)                    -> (helper_data, key)
        reproduce(frames, helper_data)   -> key, or None if not recognised

    Set `recognises = False` to pretend the face is not recognised.
    NOT SECURE: here the key can be rebuilt from the stored helper data.
    That is fine for a stand-in, but the real module must not work this way.
    """

    def __init__(self, recognises: bool = True):
        self.recognises = recognises

    @staticmethod
    def _key_from(helper_data: bytes) -> bytes:
        return hashlib.sha256(b"stub-face-key" + helper_data).digest()

    def enrol(self, frames):
        helper_data = os.urandom(32)
        return helper_data, self._key_from(helper_data)

    def reproduce(self, frames, helper_data):
        if not self.recognises:
            return None
        return self._key_from(helper_data)


def fake_capture_frames():
    """Stands in for the camera. The real version returns camera frames."""
    return ["fake frame"]