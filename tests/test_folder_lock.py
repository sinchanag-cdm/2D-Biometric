import os

import pytest

from crypto.file_lock import WrongKeyError
from crypto.folder_lock import is_locked_folder, lock_folder, unlock_folder


def make_folder(tmp_path):
    f = tmp_path / "secret"
    (f / "sub").mkdir(parents=True)
    (f / "a.txt").write_text("alpha")
    (f / "sub" / "b.bin").write_bytes(bytes(range(256)))
    (f / "empty").mkdir()
    return f


def test_round_trip_keeps_everything(tmp_path):
    folder, key = make_folder(tmp_path), os.urandom(32)
    locked = lock_folder(folder, key, delete_original=True)
    assert is_locked_folder(locked) and not folder.exists()
    out = unlock_folder(locked, key, tmp_path / "restored")
    assert (out / "a.txt").read_text() == "alpha"
    assert (out / "sub" / "b.bin").read_bytes() == bytes(range(256))
    assert (out / "empty").is_dir()


def test_original_kept_by_default(tmp_path):
    folder = make_folder(tmp_path)
    lock_folder(folder, os.urandom(32))
    assert folder.exists()


def test_wrong_key(tmp_path):
    locked = lock_folder(make_folder(tmp_path), os.urandom(32))
    with pytest.raises(WrongKeyError):
        unlock_folder(locked, os.urandom(32), tmp_path / "out")
    assert not (tmp_path / "out" / "secret").exists()


def test_will_not_overwrite(tmp_path):
    folder, key = make_folder(tmp_path), os.urandom(32)
    locked = lock_folder(folder, key)
    with pytest.raises(FileExistsError):
        unlock_folder(locked, key, tmp_path)
