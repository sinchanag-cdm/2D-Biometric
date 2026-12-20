"""
test_folder_lock.py

Run it in the terminal with:   python -m unittest tests.test_folder_lock -v

Phase 3 is done when:
  - locking then unlocking a dummy folder restores identical files
  - a crash in the middle never loses data
All tests use temporary dummy folders that are deleted afterwards, so
your real files are never touched.
"""

import hashlib
import os
import tempfile
import unittest
from unittest import mock

from core.crypto import DecryptionError, KEY_SIZE
from locker.folder_lock import lock_folder, unlock_folder, locked_path_for, LockerError


def make_dummy_folder(base):
    folder = os.path.join(base, "dummy")
    os.makedirs(os.path.join(folder, "sub", "deep"))
    os.makedirs(os.path.join(folder, "empty_dir"))
    with open(os.path.join(folder, "a.txt"), "w") as f:
        f.write("secret words in a text file")
    with open(os.path.join(folder, "binary.bin"), "wb") as f:
        f.write(os.urandom(50_000))
    with open(os.path.join(folder, "sub", "b.txt"), "w") as f:
        f.write("file in a sub-folder")
    with open(os.path.join(folder, "sub", "deep", "c.txt"), "w") as f:
        f.write("file in a deeper folder")
    return folder


def snapshot(folder):
    """A fingerprint of a folder: every file's hash and every folder name."""
    files, dirs = {}, set()
    for root, dirnames, filenames in os.walk(folder):
        for d in dirnames:
            dirs.add(os.path.relpath(os.path.join(root, d), folder))
        for name in filenames:
            full = os.path.join(root, name)
            with open(full, "rb") as f:
                files[os.path.relpath(full, folder)] = hashlib.sha256(f.read()).hexdigest()
    return files, dirs


class TestFolderLock(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base = self._tmp.name
        self.key = os.urandom(KEY_SIZE)
        self.folder = make_dummy_folder(self.base)
        self.locked = locked_path_for(self.folder)
        self.before = snapshot(self.folder)

    def tearDown(self):
        self._tmp.cleanup()

    def test_lock_then_unlock_restores_identical_files(self):
        lock_folder(self.folder, self.key)
        self.assertFalse(os.path.exists(self.folder))      # original is gone
        self.assertTrue(os.path.isfile(self.locked))       # locked file exists

        unlock_folder(self.locked, self.key)
        self.assertEqual(snapshot(self.folder), self.before)   # identical
        self.assertFalse(os.path.exists(self.locked))          # cleaned up

    def test_locked_file_does_not_contain_readable_data(self):
        lock_folder(self.folder, self.key)
        with open(self.locked, "rb") as f:
            data = f.read()
        self.assertNotIn(b"secret words", data)

    def test_wrong_key_fails_and_changes_nothing(self):
        lock_folder(self.folder, self.key)
        with self.assertRaises(DecryptionError):
            unlock_folder(self.locked, os.urandom(KEY_SIZE))
        self.assertTrue(os.path.isfile(self.locked))
        self.assertFalse(os.path.exists(self.folder))
        # and the right key still works afterwards
        unlock_folder(self.locked, self.key)
        self.assertEqual(snapshot(self.folder), self.before)

    def test_tampered_locked_file_is_detected(self):
        lock_folder(self.folder, self.key)
        with open(self.locked, "rb") as f:
            data = bytearray(f.read())
        data[len(data) // 2] ^= 0xFF
        with open(self.locked, "wb") as f:
            f.write(bytes(data))
        with self.assertRaises(DecryptionError):
            unlock_folder(self.locked, self.key)

    # ---- simulated crashes -------------------------------------------

    def test_crash_just_before_deleting_original_loses_nothing(self):
        with mock.patch("locker.folder_lock._delete_folder",
                        side_effect=RuntimeError("simulated crash")):
            with self.assertRaises(RuntimeError):
                lock_folder(self.folder, self.key)
        # the original is still there and unchanged
        self.assertEqual(snapshot(self.folder), self.before)
        # running lock again finishes the job
        lock_folder(self.folder, self.key)
        self.assertFalse(os.path.exists(self.folder))
        unlock_folder(self.locked, self.key)
        self.assertEqual(snapshot(self.folder), self.before)

    def test_crash_while_saving_locked_file_loses_nothing(self):
        with mock.patch("locker.folder_lock.os.replace",
                        side_effect=OSError("simulated crash")):
            with self.assertRaises(OSError):
                lock_folder(self.folder, self.key)
        self.assertEqual(snapshot(self.folder), self.before)
        self.assertFalse(os.path.exists(self.locked))
        self.assertFalse(os.path.exists(self.locked + ".tmp"))

    def test_crash_while_unlocking_keeps_the_locked_file(self):
        lock_folder(self.folder, self.key)
        with mock.patch("locker.folder_lock.os.replace",
                        side_effect=OSError("simulated crash")):
            with self.assertRaises(OSError):
                unlock_folder(self.locked, self.key)
        self.assertTrue(os.path.isfile(self.locked))        # still safe
        self.assertFalse(os.path.exists(self.folder))
        self.assertFalse(os.path.exists(self.folder + ".unlocking"))
        # trying again works
        unlock_folder(self.locked, self.key)
        self.assertEqual(snapshot(self.folder), self.before)

    # ---- sensible refusals -------------------------------------------

    def test_lock_refuses_a_missing_folder(self):
        with self.assertRaises(LockerError):
            lock_folder(os.path.join(self.base, "does_not_exist"), self.key)

    def test_unlock_refuses_to_overwrite_an_existing_folder(self):
        lock_folder(self.folder, self.key)
        os.makedirs(self.folder)                            # someone made it again
        with self.assertRaises(LockerError):
            unlock_folder(self.locked, self.key)
        self.assertTrue(os.path.isfile(self.locked))


if __name__ == "__main__":
    unittest.main(verbosity=2)
