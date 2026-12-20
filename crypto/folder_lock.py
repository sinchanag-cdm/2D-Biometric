"""Folder locking (Member 1, M2). Builds on file_lock.py:

    folder --zip--> <name>.zip --lock_file()--> <name>.zip.locked

lock_folder() removes the original folder only after the locked file has been
written AND decrypted again successfully, so a crash never loses data.
"""
import shutil
import tempfile
import zipfile
from pathlib import Path

from crypto.file_lock import SUFFIX, lock_file, unlock_file

FOLDER_SUFFIX = ".zip" + SUFFIX


def is_locked_folder(path) -> bool:
    return str(path).endswith(FOLDER_SUFFIX)


def _zip(folder: Path, dest: Path) -> None:
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as zf:
        for p in sorted(folder.rglob("*")):
            arc = p.relative_to(folder).as_posix()
            zf.writestr(arc + "/", b"") if p.is_dir() else zf.write(p, arc)


def _safe_extract(zip_path: Path, target: Path) -> None:
    """Unzip, refusing any entry that would land outside the target ('zip slip')."""
    target = target.resolve()
    with zipfile.ZipFile(zip_path) as zf:
        for name in zf.namelist():
            dest = (target / name).resolve()
            if dest != target and target not in dest.parents:
                raise ValueError(f"Unsafe path in archive: {name}")
        zf.extractall(target)


def lock_folder(folder, key: bytes, out_dir=None, delete_original: bool = False) -> Path:
    folder = Path(folder)
    if not folder.is_dir():
        raise ValueError(f"Not a folder: {folder}")
    with tempfile.TemporaryDirectory() as tmp:
        tmp_zip = Path(tmp) / (folder.name + ".zip")
        _zip(folder, tmp_zip)
        locked, _ = lock_file(tmp_zip, key, out_dir or folder.parent)
        unlock_file(locked, key, Path(tmp) / "check.zip")      # verify before deleting
    if delete_original:
        shutil.rmtree(folder)
    return locked


def unlock_folder(locked_path, key: bytes, out_dir) -> Path:
    """Restore the folder inside out_dir. Raises WrongKeyError for a wrong key."""
    locked_path = Path(locked_path)
    name = locked_path.name[: -len(FOLDER_SUFFIX)]
    target = Path(out_dir) / name
    if target.exists():
        raise FileExistsError(f"A folder with that name already exists: {target}")
    with tempfile.TemporaryDirectory() as tmp:
        tmp_zip = unlock_file(locked_path, key, Path(tmp) / (name + ".zip"))
        target.mkdir(parents=True)
        try:
            _safe_extract(tmp_zip, target)
        except Exception:
            shutil.rmtree(target, ignore_errors=True)
            raise
    return target
