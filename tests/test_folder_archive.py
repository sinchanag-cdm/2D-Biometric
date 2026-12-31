"""Tests for AES-256-GCM folder archive locking/unlocking (temporary files only)."""
import io
import os
import stat
import zipfile
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from crypto import folder_lock
from crypto.file_lock import WrongKeyError


def test_folder_roundtrip_nested_mixed_empty_files_and_empty_dirs(tmp_path):
    key = os.urandom(32)
    src = tmp_path / "MyDocs"
    (src / "sub" / "deep").mkdir(parents=True)
    (src / "empty_dir").mkdir()
    (src / "hello.txt").write_text("hello folder", encoding="utf-8")
    (src / "empty.txt").write_bytes(b"")
    (src / "sub" / "img.bin").write_bytes(bytes(range(256)))

    locked, nonce, manifest = folder_lock.lock_folder_archive(src, key)
    assert locked.name == "MyDocs.folder.locked"
    assert locked.is_file()
    assert len(nonce) == 12
    assert b"hello folder" not in locked.read_bytes()

    # Simulate workflow removing original after DB + manifest check
    import shutil
    shutil.rmtree(src)

    restored = folder_lock.unlock_folder_archive(locked, key)
    assert restored == tmp_path / "MyDocs"
    assert not locked.exists()
    assert (restored / "empty_dir").is_dir()
    assert (restored / "sub" / "deep").is_dir()
    assert (restored / "hello.txt").read_text(encoding="utf-8") == "hello folder"
    assert (restored / "empty.txt").read_bytes() == b""
    assert (restored / "sub" / "img.bin").read_bytes() == bytes(range(256))


def test_empty_folder_lock_and_unlock(tmp_path):
    key = os.urandom(32)
    empty = tmp_path / "EmptyBox"
    empty.mkdir()

    locked, _, _ = folder_lock.lock_folder_archive(empty, key)
    assert locked.is_file()
    empty.rmdir()

    restored = folder_lock.unlock_folder_archive(locked, key)
    assert restored.is_dir()
    assert list(restored.iterdir()) == []
    assert not locked.exists()


def test_wrong_key_and_corrupted_data_keep_locked_archive(tmp_path):
    key = os.urandom(32)
    wrong = os.urandom(32)
    src = tmp_path / "Vault"
    src.mkdir()
    (src / "a.txt").write_text("secret", encoding="utf-8")

    locked, _, _ = folder_lock.lock_folder_archive(src, key)

    with pytest.raises(WrongKeyError):
        folder_lock.unlock_folder_archive(locked, wrong)
    assert locked.is_file()

    # Corrupt a byte in ciphertext
    raw = bytearray(locked.read_bytes())
    raw[-1] ^= 0xFF
    locked.write_bytes(bytes(raw))
    with pytest.raises(WrongKeyError):
        folder_lock.unlock_folder_archive(locked, key)
    assert locked.is_file()


def test_unlock_never_overwrites_existing_folder(tmp_path):
    key = os.urandom(32)
    src = tmp_path / "Project"
    src.mkdir()
    (src / "a.txt").write_text("v1", encoding="utf-8")

    locked, _, _ = folder_lock.lock_folder_archive(src, key)
    # Keep original folder on disk to force name conflict
    restored = folder_lock.unlock_folder_archive(locked, key)
    assert restored.name == "Project (unlocked)"
    assert (src / "a.txt").read_text(encoding="utf-8") == "v1"
    assert (restored / "a.txt").read_text(encoding="utf-8") == "v1"


@pytest.mark.parametrize("bad_member", ["../evil.txt", "/abs/evil.txt", "C:/evil.txt", "sub/../../evil.txt"])
def test_unsafe_paths_in_archive_rejected(tmp_path, bad_member):
    key = os.urandom(32)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(bad_member, b"bad")
    nonce = os.urandom(12)
    ct = AESGCM(key).encrypt(nonce, buf.getvalue(), folder_lock.FOLDER_MAGIC)
    locked = tmp_path / "bad.folder.locked"
    locked.write_bytes(folder_lock.FOLDER_MAGIC + nonce + ct)

    with pytest.raises(folder_lock.UnsafeFolderError):
        folder_lock.unlock_folder_archive(locked, key)
    assert locked.is_file()


def test_symlink_in_archive_rejected(tmp_path):
    key = os.urandom(32)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zi = zipfile.ZipInfo("link.txt")
        zi.external_attr = (stat.S_IFLNK | 0o777) << 16
        zf.writestr(zi, b"/etc/passwd")
    nonce = os.urandom(12)
    ct = AESGCM(key).encrypt(nonce, buf.getvalue(), folder_lock.FOLDER_MAGIC)
    locked = tmp_path / "sym.folder.locked"
    locked.write_bytes(folder_lock.FOLDER_MAGIC + nonce + ct)

    with pytest.raises(folder_lock.UnsafeFolderError):
        folder_lock.unlock_folder_archive(locked, key)
    assert locked.is_file()


def test_forbidden_folders_and_size_limit(tmp_path, monkeypatch):
    # Drive root
    drive_root = Path(tmp_path.anchor)
    with pytest.raises(folder_lock.UnsafeFolderError):
        folder_lock.validate_folder_for_lock(drive_root)

    # User home
    with pytest.raises(folder_lock.UnsafeFolderError):
        folder_lock.validate_folder_for_lock(Path.home())

    # FaceVault project root
    with pytest.raises(folder_lock.UnsafeFolderError):
        folder_lock.validate_folder_for_lock(folder_lock._PROJECT_ROOT)

    # Size limit
    big_dir = tmp_path / "TooBig"
    big_dir.mkdir()
    (big_dir / "data.bin").write_bytes(b"x" * 200)
    monkeypatch.setattr(folder_lock, "MAX_FOLDER_BYTES", 100)
    with pytest.raises(folder_lock.UnsafeFolderError, match="maximum size limit"):
        folder_lock.validate_folder_for_lock(big_dir)


def test_symlink_inside_folder_rejected(tmp_path):
    target = tmp_path / "outside.txt"
    target.write_text("hi", encoding="utf-8")
    src = tmp_path / "WithLink"
    src.mkdir()
    link = src / "link.txt"
    try:
        os.symlink(target, link)
    except OSError:
        pytest.skip("Symlink creation requires elevated privileges on this Windows host")

    with pytest.raises(folder_lock.UnsafeFolderError, match="Symlink"):
        folder_lock.validate_folder_for_lock(src)


def test_interrupted_unlock_cleans_staging_and_keeps_locked_file(tmp_path, monkeypatch):
    key = os.urandom(32)
    src = tmp_path / "CrashTest"
    src.mkdir()
    (src / "a.txt").write_text("data", encoding="utf-8")
    locked, _, _ = folder_lock.lock_folder_archive(src, key)
    import shutil
    shutil.rmtree(src)

    def boom(_src, _dst):
        raise OSError("simulated rename failure")

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError, match="simulated rename failure"):
        folder_lock.unlock_folder_archive(locked, key)
    assert locked.is_file()
    assert not any(p.name.startswith(".CrashTest.unlocking") for p in tmp_path.iterdir())
