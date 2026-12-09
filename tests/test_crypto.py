# Run from the project folder:   python -m unittest tests.test_crypto -v
import os
import unittest

from core.crypto import (
    encrypt, decrypt, DecryptionError,
    derive_key_from_password, derive_key_hkdf,
    generate_salt, KEY_SIZE,
)


class TestEncryptDecrypt(unittest.TestCase):

    def test_round_trip(self):
        key = os.urandom(KEY_SIZE)
        original = b"these are the secret file bytes"
        blob = encrypt(original, key)
        recovered = decrypt(blob, key)
        self.assertEqual(recovered, original)

    def test_round_trip_empty_and_large(self):
        key = os.urandom(KEY_SIZE)
        self.assertEqual(decrypt(encrypt(b"", key), key), b"")
        big = os.urandom(1_000_000)
        self.assertEqual(decrypt(encrypt(big, key), key), big)

    def test_wrong_key_fails(self):
        key = os.urandom(KEY_SIZE)
        wrong_key = os.urandom(KEY_SIZE)
        blob = encrypt(b"secret data", key)
        with self.assertRaises(DecryptionError):
            decrypt(blob, wrong_key)

    def test_tampered_data_detected(self):
        key = os.urandom(KEY_SIZE)
        blob = bytearray(encrypt(b"do not modify me", key))
        blob[-1] ^= 0xFF
        with self.assertRaises(DecryptionError):
            decrypt(bytes(blob), key)


class TestKeyDerivation(unittest.TestCase):

    def test_password_key_is_deterministic(self):
        salt = generate_salt()
        key1 = derive_key_from_password("correct horse battery staple", salt)
        key2 = derive_key_from_password("correct horse battery staple", salt)
        self.assertEqual(key1, key2)
        self.assertEqual(len(key1), KEY_SIZE)

    def test_password_key_differs_for_different_passwords(self):
        salt = generate_salt()
        key1 = derive_key_from_password("password one", salt)
        key2 = derive_key_from_password("password two", salt)
        self.assertNotEqual(key1, key2)

    def test_hkdf_is_deterministic_and_correct_length(self):
        secret = os.urandom(32)
        salt = generate_salt()
        key1 = derive_key_hkdf(secret, salt=salt, info=b"folder-key")
        key2 = derive_key_hkdf(secret, salt=salt, info=b"folder-key")
        self.assertEqual(key1, key2)
        self.assertEqual(len(key1), KEY_SIZE)

    def test_hkdf_different_info_gives_different_keys(self):
        secret = os.urandom(32)
        salt = generate_salt()
        key1 = derive_key_hkdf(secret, salt=salt, info=b"folder-key")
        key2 = derive_key_hkdf(secret, salt=salt, info=b"audit-log-key")
        self.assertNotEqual(key1, key2)


if __name__ == "__main__":
    unittest.main(verbosity=2)