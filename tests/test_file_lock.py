import os
import pytest
from crypto.file_lock import lock_file, unlock_file, WrongKeyError


def make_file(tmp_path, content=b"secret bank statement"):
    f = tmp_path / "statement.pdf"
    f.write_bytes(content)
    return f


def test_roundtrip(tmp_path):
    f, key = make_file(tmp_path), os.urandom(32)
    locked, _ = lock_file(f, key)
    assert locked.read_bytes() != f.read_bytes()
    out = unlock_file(locked, key, tmp_path / "restored.pdf")
    assert out.read_bytes() == b"secret bank statement"


def test_wrong_key_rejected(tmp_path):
    f = make_file(tmp_path)
    locked, _ = lock_file(f, os.urandom(32))
    with pytest.raises(WrongKeyError):
        unlock_file(locked, os.urandom(32), tmp_path / "x.pdf")


def test_tampered_file_rejected(tmp_path):
    f, key = make_file(tmp_path), os.urandom(32)
    locked, _ = lock_file(f, key)
    blob = bytearray(locked.read_bytes())
    blob[-1] ^= 1                                   # flip one bit
    locked.write_bytes(bytes(blob))
    with pytest.raises(WrongKeyError):
        unlock_file(locked, key, tmp_path / "x.pdf")


def test_bad_key_length(tmp_path):
    with pytest.raises(ValueError):
        lock_file(make_file(tmp_path), b"short")