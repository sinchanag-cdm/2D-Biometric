"""
tests/test_main.py

End-to-end test of the command line, run as a real separate process with
typed input piped in. Uses a temporary home folder, so your real vault
data is never touched.

    python -m unittest tests.test_main -v

To test the PACKAGED build instead of main.py:
    $env:SECURE_LOCKER_EXE = "dist\\secure-locker.exe"
    python -m unittest tests.test_main -v
"""

import hashlib
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def command():
    exe = os.environ.get("SECURE_LOCKER_EXE")
    if exe:
        return [os.path.abspath(exe)]
    return [sys.executable, os.path.join(ROOT, "main.py")]


def fingerprint(folder):
    out = {}
    for root, _, files in os.walk(folder):
        for name in files:
            p = os.path.join(root, name)
            with open(p, "rb") as f:
                out[os.path.relpath(p, folder)] = hashlib.sha256(f.read()).hexdigest()
    return out


class TestCommandLine(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.home = os.path.join(self._tmp.name, "home")
        os.makedirs(self.home)
        self.db_path = os.path.join(self._tmp.name, "test_main.db")
        self.folder = os.path.join(self._tmp.name, "Docs")
        os.makedirs(os.path.join(self.folder, "sub"))
        with open(os.path.join(self.folder, "a.txt"), "w") as f:
            f.write("hello")
        with open(os.path.join(self.folder, "sub", "b.bin"), "wb") as f:
            f.write(os.urandom(5000))
        self.before = fingerprint(self.folder)

    def tearDown(self):
        self._tmp.cleanup()

    def run_cli(self, *args, typed=()):
        env = dict(os.environ, USERPROFILE=self.home, HOME=self.home)
        env.pop("SECURE_LOCKER_EXE", None)
        p = subprocess.run(command() + list(args) + ["--stubs", "--db", self.db_path],
                           input="".join(line + "\n" for line in typed),
                           capture_output=True, text=True, env=env, cwd=ROOT, timeout=120)
        return p.returncode, p.stdout + p.stderr

    def test_full_flow(self):
        code, out = self.run_cli("status", self.folder)
        self.assertEqual(code, 0, out)
        self.assertIn("not protected", out)

        code, out = self.run_cli("setup", self.folder, typed=["password123", "password123"])
        self.assertEqual(code, 0, out)
        self.assertIn("RECOVERY CODE", out)
        self.assertIn("NOT secure", out)                 # stub warning is shown
        recovery = out.split("RECOVERY CODE:")[1].split()[0]
        self.assertFalse(os.path.exists(self.folder))
        self.assertTrue(os.path.exists(self.folder + ".locked"))

        code, out = self.run_cli("unlock", self.folder)  # face (stub)
        self.assertEqual(code, 0, out)
        self.assertEqual(fingerprint(self.folder), self.before)

        code, out = self.run_cli("lock", self.folder, "--method", "password", typed=["password123"])
        self.assertEqual(code, 0, out)

        code, out = self.run_cli("unlock", self.folder, "--method", "password", typed=["wrongpass"])
        self.assertEqual(code, 1, out)
        self.assertIn("wrong password", out)

        code, out = self.run_cli("unlock", self.folder, "--method", "recovery_code", typed=[recovery])
        self.assertEqual(code, 0, out)
        self.assertIn("NEW one", out)
        self.assertEqual(fingerprint(self.folder), self.before)

        code, out = self.run_cli("passkey", self.folder, "--days", "1", "--method", "password",
                                 typed=["password123"])
        self.assertEqual(code, 0, out)
        passkey = out.split("days):")[1].split()[0]

        code, out = self.run_cli("lock", self.folder, "--method", "password", typed=["password123"])
        self.assertEqual(code, 0, out)
        code, out = self.run_cli("unlock", self.folder, "--method", "temp_passkey", typed=[passkey])
        self.assertEqual(code, 0, out)

        code, out = self.run_cli("remove", self.folder, "--method", "password", typed=["password123"])
        self.assertEqual(code, 0, out)
        code, out = self.run_cli("status", self.folder)
        self.assertIn("not protected", out)
        self.assertEqual(fingerprint(self.folder), self.before)

    def test_short_password_rejected_then_no_input(self):
        code, out = self.run_cli("setup", self.folder, "--no-face", typed=["short"])
        self.assertEqual(code, 1, out)
        self.assertIn("at least 8", out)
        self.assertTrue(os.path.isdir(self.folder))      # nothing was locked


if __name__ == "__main__":
    unittest.main(verbosity=2)
