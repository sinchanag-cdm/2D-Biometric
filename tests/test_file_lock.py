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


def test_locked_jpg_not_readable_as_image_and_no_overwrite_unlock(tmp_path):
    jpg_bytes = b"\xff\xd8\xff\xe0\x00\x10JFIF" + os.urandom(256) + b"\xff\xd9"
    photo = tmp_path / "sample.jpg"
    photo.write_bytes(jpg_bytes)
    key = os.urandom(32)

    locked, _ = lock_file(photo, key)
    locked_bytes = locked.read_bytes()
    assert not locked_bytes.startswith(b"\xff\xd8\xff")
    assert locked_bytes != jpg_bytes
    assert photo.exists()  # lock_file itself leaves original intact

    # Unlocking must refuse to overwrite an existing destination file
    existing = tmp_path / "restored.jpg"
    existing.write_bytes(b"do-not-overwrite")
    with pytest.raises(FileExistsError):
        unlock_file(locked, key, existing)
    assert existing.read_bytes() == b"do-not-overwrite"

    # Unlocking to a fresh path restores exact bytes
    restored = unlock_file(locked, key, tmp_path / "restored_fresh.jpg")
    assert restored.read_bytes() == jpg_bytes


def test_verification_failure_keeps_original_and_cleans_locked(tmp_path, monkeypatch):
    import crypto.file_lock as fl

    f = make_file(tmp_path, b"important-data")
    key = os.urandom(32)

    real_aes = fl.AESGCM

    class BadAESGCM:
        def __init__(self, k):
            self._inner = real_aes(k)

        def encrypt(self, nonce, data, associated_data):
            return self._inner.encrypt(nonce, data, associated_data)

        def decrypt(self, nonce, data, associated_data):
            return b"corrupted-roundtrip"

    monkeypatch.setattr(fl, "AESGCM", BadAESGCM)
    with pytest.raises(ValueError, match="verification failed"):
        lock_file(f, key)

    assert f.read_bytes() == b"important-data"
    assert not (tmp_path / "statement.pdf.locked").exists()
    assert not (tmp_path / "statement.pdf.locked.tmp").exists()