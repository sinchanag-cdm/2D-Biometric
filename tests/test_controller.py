"""
test_controller.py

Run it with:   python -m unittest tests.test_controller -v

Phase 4 is done when the controller passes with fake inputs (stubs for
liveness and face, a fake clock for the lockout).
"""

import os
import unittest

from auth.controller import AuthController, InMemoryCounterStore, Reason
from auth.stubs import fake_liveness, fake_face
from core.keys import generate_master_key, wrap_key, wrap_key_with_password
from core.recovery import generate_recovery_code, wrap_with_recovery_code, create_temp_passkey


class FakeClock:
    def __init__(self, t=1_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


class ControllerTestBase(unittest.TestCase):

    def setUp(self):
        self.master = generate_master_key()
        self.face_secret = os.urandom(32)
        self.wrapped_face = wrap_key(self.master, self.face_secret)
        self.clock = FakeClock()
        self.counters = InMemoryCounterStore()

    def make(self, live=True, face=None, **kwargs):
        face = self.face_secret if face is None else face
        return AuthController(fake_liveness(live), fake_face(face),
                              counters=self.counters, clock=self.clock, **kwargs)


class TestFaceUnlock(ControllerTestBase):

    def test_success_returns_the_master_key(self):
        result = self.make().unlock_with_face(self.wrapped_face)
        self.assertTrue(result.success)
        self.assertEqual(result.master_key, self.master)
        self.assertEqual(result.method, "face")

    def test_liveness_failure_stops_before_face_check(self):
        called = []

        def face():
            called.append(True)
            return self.face_secret

        c = AuthController(fake_liveness(False), face, counters=self.counters, clock=self.clock)
        result = c.unlock_with_face(self.wrapped_face)
        self.assertFalse(result.success)
        self.assertEqual(result.reason, Reason.NOT_LIVE)
        self.assertEqual(called, [])                      # identity never checked
        self.assertIsNone(result.master_key)

    def test_unrecognised_face(self):
        c = AuthController(fake_liveness(True), fake_face(None), counters=self.counters, clock=self.clock)
        result = c.unlock_with_face(self.wrapped_face)
        self.assertEqual(result.reason, Reason.FACE_NOT_RECOGNISED)

    def test_wrong_face_secret_fails_at_key_step(self):
        result = self.make(face=os.urandom(32)).unlock_with_face(self.wrapped_face)
        self.assertFalse(result.success)
        self.assertEqual(result.reason, Reason.WRONG_SECRET)

    def test_camera_crash_is_not_counted_as_a_failure(self):
        def broken():
            raise RuntimeError("camera unplugged")
        c = AuthController(broken, fake_face(self.face_secret), counters=self.counters, clock=self.clock)
        result = c.unlock_with_face(self.wrapped_face)
        self.assertEqual(result.reason, Reason.DEVICE_ERROR)
        self.assertEqual(c.failures(), 0)

    def test_face_not_set_up(self):
        result = self.make().unlock_with_face(None)
        self.assertEqual(result.reason, Reason.NOT_SET_UP)


class TestLockout(ControllerTestBase):

    def test_lockout_after_max_failures_then_expires(self):
        bad = self.make(live=False, max_failures=3, lockout_seconds=60)
        for _ in range(2):
            self.assertEqual(bad.unlock_with_face(self.wrapped_face).reason, Reason.NOT_LIVE)
        third = bad.unlock_with_face(self.wrapped_face)
        self.assertEqual(third.retry_after, 60)

        # even the correct face is refused while locked out
        good = self.make(max_failures=3, lockout_seconds=60)
        blocked = good.unlock_with_face(self.wrapped_face)
        self.assertEqual(blocked.reason, Reason.LOCKED_OUT)
        self.assertFalse(blocked.success)

        self.clock.t += 61
        self.assertTrue(good.unlock_with_face(self.wrapped_face).success)
        self.assertEqual(good.failures(), 0)               # success resets

    def test_lockout_applies_to_every_method(self):
        pw_blob = wrap_key_with_password(self.master, "pw")
        c = self.make(max_failures=2, lockout_seconds=60)
        c.unlock_with_password(pw_blob, "nope")
        c.unlock_with_password(pw_blob, "nope")
        self.assertEqual(c.unlock_with_password(pw_blob, "pw").reason, Reason.LOCKED_OUT)
        self.assertEqual(c.unlock_with_face(self.wrapped_face).reason, Reason.LOCKED_OUT)

    def test_lockouts_get_longer(self):
        c = self.make(live=False, max_failures=2, lockout_seconds=60)
        c.unlock_with_face(self.wrapped_face)
        self.assertEqual(c.unlock_with_face(self.wrapped_face).retry_after, 60)
        self.clock.t += 61
        c.unlock_with_face(self.wrapped_face)
        self.assertEqual(c.unlock_with_face(self.wrapped_face).retry_after, 120)

    def test_locked_out_attempts_do_not_extend_the_lockout(self):
        c = self.make(live=False, max_failures=1, lockout_seconds=60)
        c.unlock_with_face(self.wrapped_face)
        for _ in range(10):
            c.unlock_with_face(self.wrapped_face)
        self.assertEqual(c.failures(), 1)


class TestBackupMethods(ControllerTestBase):

    def test_password(self):
        blob = wrap_key_with_password(self.master, "correct horse")
        c = self.make()
        self.assertEqual(c.unlock_with_password(blob, "wrong").reason, Reason.WRONG_PASSWORD)
        ok = c.unlock_with_password(blob, "correct horse")
        self.assertTrue(ok.success)
        self.assertEqual(ok.master_key, self.master)

    def test_recovery_code(self):
        code = generate_recovery_code()
        blob = wrap_with_recovery_code(self.master, code)
        c = self.make()
        self.assertEqual(c.unlock_with_recovery_code(blob, "AAAA-AAAA").reason, Reason.WRONG_CODE)
        ok = c.unlock_with_recovery_code(blob, code.lower().replace("-", " "))
        self.assertTrue(ok.success)
        self.assertEqual(ok.master_key, self.master)

    def test_temp_passkey_works_then_expires(self):
        passkey, record = create_temp_passkey(self.master, valid_for_seconds=3600, now=self.clock.t)
        c = self.make()
        self.assertEqual(c.unlock_with_temp_passkey(record, "WRONG-KEY").reason, Reason.WRONG_PASSKEY)
        self.assertEqual(c.unlock_with_temp_passkey(record, passkey).master_key, self.master)
        self.clock.t += 3601
        self.assertEqual(c.unlock_with_temp_passkey(record, passkey).reason, Reason.PASSKEY_EXPIRED)


if __name__ == "__main__":
    unittest.main(verbosity=2)
