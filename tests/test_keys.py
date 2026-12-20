import pytest

from crypto import keys
from crypto.file_lock import WrongKeyError


def test_wrap_round_trip_and_label():
    kek, k = keys.new_key(), keys.new_key()
    blob = keys.wrap_key(kek, k, "face")
    assert keys.unwrap_key(kek, blob, "face") == k
    with pytest.raises(WrongKeyError):
        keys.unwrap_key(kek, blob, "other")
    with pytest.raises(WrongKeyError):
        keys.unwrap_key(keys.new_key(), blob, "face")


def test_device_key_is_stable(tmp_path):
    p = tmp_path / "d.key"
    assert keys.load_device_key(p) == keys.load_device_key(p)
    assert len(keys.load_device_key(p)) == 32
# Run from the project folder:   python -m unittest tests.test_keys -v
import os
import unittest

from core.crypto import DecryptionError, KEY_SIZE
from core.keys import (
    generate_master_key, wrap_key, unwrap_key,
    wrap_key_with_password, unwrap_key_with_password,
)


class TestMasterKey(unittest.TestCase):

    def test_master_key_is_right_size_and_random(self):
        a = generate_master_key()
        b = generate_master_key()
        self.assertEqual(len(a), KEY_SIZE)
        self.assertNotEqual(a, b)


class TestWrapping(unittest.TestCase):

    def test_face_and_password_both_unwrap_the_same_master_key(self):
        master = generate_master_key()
        face_secret = os.urandom(32)          # stands in for Member 3's face key

        wrapped_for_face = wrap_key(master, face_secret)
        wrapped_for_password = wrap_key_with_password(master, "my strong password")

        self.assertEqual(unwrap_key(wrapped_for_face, face_secret), master)
        self.assertEqual(unwrap_key_with_password(wrapped_for_password, "my strong password"), master)

    def test_wrong_secret_fails(self):
        master = generate_master_key()
        wrapped = wrap_key(master, os.urandom(32))
        with self.assertRaises(DecryptionError):
            unwrap_key(wrapped, os.urandom(32))

    def test_tampered_wrapped_key_fails(self):
        master = generate_master_key()
        secret = os.urandom(32)
        wrapped = bytearray(wrap_key(master, secret))
        wrapped[-1] ^= 0xFF
        with self.assertRaises(DecryptionError):
            unwrap_key(bytes(wrapped), secret)

    def test_wrapping_twice_gives_different_bytes_but_same_master(self):
        master = generate_master_key()
        secret = os.urandom(32)
        first = wrap_key(master, secret)
        second = wrap_key(master, secret)
        self.assertNotEqual(first, second)
        self.assertEqual(unwrap_key(first, secret), master)
        self.assertEqual(unwrap_key(second, secret), master)

    def test_bad_inputs_are_rejected(self):
        with self.assertRaises(ValueError):
            wrap_key(b"too short", os.urandom(32))
        with self.assertRaises(ValueError):
            wrap_key(generate_master_key(), b"")


class TestPasswordWrapping(unittest.TestCase):

    def test_wrong_password_fails(self):
        master = generate_master_key()
        blob = wrap_key_with_password(master, "right password")
        with self.assertRaises(DecryptionError):
            unwrap_key_with_password(blob, "wrong password")

    def test_too_short_blob_fails_cleanly(self):
        with self.assertRaises(DecryptionError):
            unwrap_key_with_password(b"abc", "any password")


if __name__ == "__main__":
    unittest.main(verbosity=2)
