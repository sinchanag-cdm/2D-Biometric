"""
test_json_store.py

Run it with:   python -m unittest tests.test_json_store -v
Tests the stand-in store until Member 2's storage/db.py replaces it.
"""

import os
import tempfile
import unittest

from storage.json_store import JsonStore


class TestJsonStore(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self._tmp.name, "nested", "vault.json")
        self.store = JsonStore(self.path)

    def tearDown(self):
        self._tmp.cleanup()

    def test_save_load_and_survives_reopen(self):
        self.store.save_record("f1", {"a": 1})
        self.assertEqual(JsonStore(self.path).load_record("f1"), {"a": 1})
        self.assertIsNone(self.store.load_record("missing"))

    def test_counters_default_and_persist(self):
        c = self.store.counter_store("f1")
        self.assertEqual(c.load(), (0, 0.0))
        c.save(3, 123.5)
        self.assertEqual(JsonStore(self.path).counter_store("f1").load(), (3, 123.5))

    def test_delete_removes_record_and_counters(self):
        self.store.save_record("f1", {"a": 1})
        self.store.counter_store("f1").save(2, 0.0)
        self.store.delete_record("f1")
        self.assertIsNone(self.store.load_record("f1"))
        self.assertEqual(self.store.counter_store("f1").load(), (0, 0.0))

    def test_no_temp_file_left_behind(self):
        self.store.save_record("f1", {"a": 1})
        self.assertFalse(os.path.exists(self.path + ".tmp"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
