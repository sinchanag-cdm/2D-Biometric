"""
test_vault.py

Run it with:   python -m unittest tests.test_vault -v

The full flow, end to end, using the stubs for face and liveness:
set up -> locked -> unlock by each method -> lock again.
"""

import hashlib
import os
import tempfile
import unittest

from auth.controller import Reason
from auth.stubs import StubFaceModule
from storage.json_store import JsonStore
from vault import Vault, VaultError, folder_id_for


def make_folder(base):
    folder = os.path.join(base, "Private")
    os.makedirs(os.path.join(folder, "sub"))
    with open(os.path.join(folder, "notes.txt"), "w") as f:
        f.write("top secret")
    with open(os.path.join(folder, "sub", "data.bin"), "wb") as f:
        f.write(os.urandom(10_000))
    return folder


def fingerprint(folder):
    out = {}
    for root, _, files in os.walk(folder):
        for name in files:
            p = os.path.join(root, name)
            with open(p, "rb") as f:
                out[os.path.relpath(p, folder)] = hashlib.sha256(f.read()).hexdigest()
    return out


class FakeClock:
    def __init__(self):
        self.t = 1_000_000.0

    def __call__(self):
        return self.t


class VaultTestBase(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base = self._tmp.name
        self.store_path = os.path.join(self.base, "store", "vault.json")
        self.folder = make_folder(self.base)
        self.before = fingerprint(self.folder)
        self.face = StubFaceModule()
        self.clock = FakeClock()
        self.log = []
        self.vault = self.new_vault()

    def tearDown(self):
        self._tmp.cleanup()

    def new_vault(self, live=True):
        """A fresh Vault on the same store, like restarting the app."""
        return Vault(store=JsonStore(self.store_path), face_module=self.face,
                     liveness_check=lambda: live, capture_frames=lambda: ["frame"],
                     on_attempt=lambda *a: self.log.append(a), clock=self.clock)


class TestSetupAndUnlock(VaultTestBase):

    def test_setup_locks_folder_and_returns_recovery_code(self):
        result = self.vault.setup(self.folder, password="pw")
        self.assertEqual(len(result.recovery_code), 24)
        self.assertEqual(self.vault.status(self.folder), "locked")
        self.assertFalse(os.path.exists(self.folder))

    def test_store_holds_no_plain_secrets(self):
        code = self.vault.setup(self.folder, password="hunter2pw").recovery_code
        with open(self.store_path, encoding="utf-8") as f:
            text = f.read()
        self.assertNotIn("hunter2pw", text)
        self.assertNotIn(code, text)

    def test_face_unlock_after_restart_and_relock(self):
        self.vault.setup(self.folder, password="pw")
        v2 = self.new_vault()                         # app restarted
        result = v2.unlock(self.folder, "face")
        self.assertTrue(result.success, result.reason)
        self.assertEqual(fingerprint(self.folder), self.before)
        v2.lock(self.folder)                          # no second face scan needed
        self.assertEqual(v2.status(self.folder), "locked")

    def test_password_unlock(self):
        self.vault.setup(self.folder, password="pw")
        v = self.new_vault()
        self.assertFalse(v.unlock(self.folder, "password", "bad").success)
        self.assertTrue(v.unlock(self.folder, "password", "pw").success)
        self.assertEqual(fingerprint(self.folder), self.before)

    def test_recovery_code_is_replaced_after_use(self):
        old = self.vault.setup(self.folder, password="pw").recovery_code
        v = self.new_vault()
        result = v.unlock(self.folder, "recovery_code", old)
        self.assertTrue(result.success)
        self.assertIsNotNone(result.new_recovery_code)
        v.lock(self.folder)
        v = self.new_vault()
        self.assertFalse(v.unlock(self.folder, "recovery_code", old).success)
        self.assertTrue(v.unlock(self.folder, "recovery_code", result.new_recovery_code).success)

    def test_temp_passkey_works_once(self):
        self.vault.setup(self.folder, password="pw")
        passkey = self.vault.make_temp_passkey(self.folder, 3600)
        v = self.new_vault()
        self.assertIn("temp_passkey", v.methods_available(self.folder))
        self.assertTrue(v.unlock(self.folder, "temp_passkey", passkey).success)
        v.lock(self.folder)
        v = self.new_vault()
        r = v.unlock(self.folder, "temp_passkey", passkey)
        self.assertFalse(r.success)
        self.assertEqual(r.reason, Reason.NOT_SET_UP)

    def test_password_only_setup(self):
        v = Vault(store=JsonStore(self.store_path), clock=self.clock)   # no face module
        v.setup(self.folder, password="pw", use_face=False)
        self.assertEqual(v.methods_available(self.folder), ["password", "recovery_code"])
        self.assertTrue(v.unlock(self.folder, "password", "pw").success)


class TestFailuresAndLockout(VaultTestBase):

    def test_spoof_is_refused_and_logged(self):
        self.vault.setup(self.folder, password="pw")
        r = self.new_vault(live=False).unlock(self.folder, "face")
        self.assertFalse(r.success)
        self.assertEqual(r.reason, Reason.NOT_LIVE)
        self.assertEqual(self.vault.status(self.folder), "locked")
        self.assertEqual(self.log[-1][1:3], ("face", False))

    def test_unknown_face_refused(self):
        self.vault.setup(self.folder, password="pw")
        self.face.recognises = False
        r = self.new_vault().unlock(self.folder, "face")
        self.assertEqual(r.reason, Reason.FACE_NOT_RECOGNISED)

    def test_lockout_survives_restart(self):
        self.vault.setup(self.folder, password="pw")
        for _ in range(5):
            self.new_vault().unlock(self.folder, "password", "wrong")
        r = self.new_vault().unlock(self.folder, "password", "pw")
        self.assertEqual(r.reason, Reason.LOCKED_OUT)
        self.clock.t += 301
        self.assertTrue(self.new_vault().unlock(self.folder, "password", "pw").success)


class TestManagement(VaultTestBase):

    def test_lock_needs_authentication_after_restart(self):
        self.vault.setup(self.folder, password="pw")
        v = self.new_vault()
        v.unlock(self.folder, "password", "pw")
        v.close()                                     # forgets keys
        with self.assertRaises(VaultError):
            v.lock(self.folder)
        v.authenticate(self.folder, "password", "pw")
        v.lock(self.folder)
        self.assertEqual(v.status(self.folder), "locked")

    def test_change_password_and_reenrol_face(self):
        self.vault.setup(self.folder, password="old")
        v = self.new_vault()
        v.unlock(self.folder, "face")
        v.change_password(self.folder, "new")
        v.reenrol_face(self.folder)
        v.lock(self.folder)
        v = self.new_vault()
        self.assertFalse(v.authenticate(self.folder, "password", "old").success)
        self.assertTrue(v.authenticate(self.folder, "password", "new").success)
        self.assertTrue(v.unlock(self.folder, "face").success)

    def test_refuses_double_setup_and_unknown_folder(self):
        self.vault.setup(self.folder, password="pw")
        with self.assertRaises(VaultError):
            self.vault.setup(self.folder, password="pw")
        with self.assertRaises(VaultError):
            self.vault.unlock(os.path.join(self.base, "nope"), "password", "pw")

    def test_remove_protection(self):
        self.vault.setup(self.folder, password="pw")
        with self.assertRaises(VaultError):
            self.vault.remove_protection(self.folder)          # still locked
        self.vault.unlock(self.folder, "password", "pw")
        self.vault.remove_protection(self.folder)
        self.assertEqual(self.vault.status(self.folder), "not protected")
        self.assertEqual(fingerprint(self.folder), self.before)

    def test_folder_id_ignores_path_spelling(self):
        self.assertEqual(folder_id_for(self.folder), folder_id_for(self.folder + os.sep))


if __name__ == "__main__":
    unittest.main(verbosity=2)
