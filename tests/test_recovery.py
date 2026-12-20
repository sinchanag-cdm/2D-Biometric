"""
test_recovery.py

Run it with:   python -m unittest tests.test_recovery -v
"""

import unittest

from core.crypto import DecryptionError
from core.keys import generate_master_key
from core.recovery import (
    ALPHABET, generate_recovery_code, normalise_code,
    wrap_with_recovery_code, unwrap_with_recovery_code,
    create_temp_passkey, unwrap_temp_passkey, PasskeyExpired,
)

NOW = 1_000_000.0


class TestRecoveryCode(unittest.TestCase):

    def test_format_and_randomness(self):
        code = generate_recovery_code()
        groups = code.split("-")
        self.assertEqual(len(groups), 5)
        self.assertTrue(all(len(g) == 4 for g in groups))
        self.assertTrue(all(ch in ALPHABET for ch in normalise_code(code)))
        self.assertNotEqual(code, generate_recovery_code())

    def test_round_trip_and_forgiving_typing(self):
        master = generate_master_key()
        code = generate_recovery_code()
        blob = wrap_with_recovery_code(master, code)
        self.assertEqual(unwrap_with_recovery_code(blob, code), master)
        sloppy = " " + code.lower().replace("-", " ") + " "
        self.assertEqual(unwrap_with_recovery_code(blob, sloppy), master)

    def test_wrong_code_fails(self):
        blob = wrap_with_recovery_code(generate_master_key(), generate_recovery_code())
        with self.assertRaises(DecryptionError):
            unwrap_with_recovery_code(blob, generate_recovery_code())


class TestTempPasskey(unittest.TestCase):

    def setUp(self):
        self.master = generate_master_key()
        self.passkey, self.record = create_temp_passkey(self.master, 3600, now=NOW)

    def test_works_before_expiry(self):
        self.assertEqual(unwrap_temp_passkey(self.record, self.passkey, now=NOW + 10), self.master)

    def test_record_is_json_ready(self):
        import json
        json.dumps(self.record)

    def test_expired(self):
        with self.assertRaises(PasskeyExpired):
            unwrap_temp_passkey(self.record, self.passkey, now=NOW + 3600)

    def test_wrong_passkey(self):
        with self.assertRaises(DecryptionError):
            unwrap_temp_passkey(self.record, "ABCD-EFGH-JKMN-PQRS", now=NOW)

    def test_editing_expiry_does_not_extend_it(self):
        edited = dict(self.record, expires_at=self.record["expires_at"] + 10 * 365 * 86400)
        with self.assertRaises(DecryptionError):
            unwrap_temp_passkey(edited, self.passkey, now=NOW + 7200)

    def test_damaged_record(self):
        with self.assertRaises(DecryptionError):
            unwrap_temp_passkey({"expires_at": NOW + 100}, self.passkey, now=NOW)

    def test_bad_lifetime_rejected(self):
        with self.assertRaises(ValueError):
            create_temp_passkey(self.master, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
