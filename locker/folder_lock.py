"""
locker/folder_lock.py

Phase 3 of Member 1's work: lock and unlock a whole folder.

LOCKING  (lock_folder)
    1. Zip the folder into one blob of bytes (in memory).
    2. Encrypt the zip with the master key.
    3. Save it as "<folder>.locked" - first to a temporary file, then
       moved into place in one step so it is never half-written.
    4. Read it back and check that it decrypts to exactly what we zipped.
    5. ONLY NOW delete the original folder.

UNLOCKING  (unlock_folder)
    1. Read "<folder>.locked" and decrypt it. A wrong key or damaged
       file stops here, and nothing on disk is changed.
    2. Unzip into a temporary folder.
    3. Move the temporary folder to its real name.
    4. ONLY NOW delete the ".locked" file.

Why this order protects your data
    The original is deleted last, so if the program crashes at any
    earlier point, the original is still there. The same idea applies
    when unlocking: the .locked file is deleted last.

Limitation (fine for a mini project): the whole folder is held in memory
while locking, so very large folders (several GB) are not suitable.
"""

import io
import os
import shutil
import zipfile

from core.crypto import encrypt, decrypt, DecryptionError

LOCKED_SUFFIX = ".locked"


class LockerError(Exception):
    """Something went wrong while locking or unlocking. The message says what."""
    pass


def locked_path_for(folder_path: str) -> str:
    """Where the locked file for this folder lives, e.g. C:\\data\\Notes -> C:\\data\\Notes.locked"""
    return os.path.normpath(folder_path) + LOCKED_SUFFIX


def _zip_folder_to_bytes(folder_path: str) -> bytes:
    """Zip a folder (files, sub-folders and empty folders) into bytes."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for root, dirs, files in os.walk(folder_path):
            for name in dirs:
                full = os.path.join(root, name)
                zf.write(full, os.path.relpath(full, folder_path))
            for name in files:
                full = os.path.join(root, name)
                zf.write(full, os.path.relpath(full, folder_path))
    return buffer.getvalue()


def _delete_folder(folder_path: str) -> None:
    """The one place the original folder is deleted (kept separate so the
    tests can simulate a crash right before this step)."""
    shutil.rmtree(folder_path)


def lock_folder(folder_path: str, master_key: bytes) -> str:
    """
    Lock a folder. Returns the path of the new ".locked" file.
    The original folder is deleted only after the locked file has been
    written AND checked.
    """
    folder_path = os.path.normpath(folder_path)
    if not os.path.isdir(folder_path):
        raise LockerError(f"folder not found: {folder_path}")

    locked_path = locked_path_for(folder_path)
    tmp_path = locked_path + ".tmp"

    zip_bytes = _zip_folder_to_bytes(folder_path)
    blob = encrypt(zip_bytes, master_key)

    # Steps 3a and 3b: write to a temp file, then move it into place.
    try:
        with open(tmp_path, "wb") as f:
            f.write(blob)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, locked_path)
    except Exception:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        raise

    # Step 4: read it back and prove it decrypts to exactly what we zipped.
    try:
        with open(locked_path, "rb") as f:
            verified = decrypt(f.read(), master_key) == zip_bytes
    except DecryptionError:
        verified = False
    if not verified:
        os.remove(locked_path)
        raise LockerError("verification failed; the original folder was kept")

    # Step 5: the original is deleted last.
    _delete_folder(folder_path)
    return locked_path


def unlock_folder(locked_path: str, master_key: bytes) -> str:
    """
    Unlock a ".locked" file. Returns the path of the restored folder.
    Raises DecryptionError for a wrong key or a damaged file (nothing on
    disk is changed in that case).
    """
    locked_path = os.path.normpath(locked_path)
    if not locked_path.endswith(LOCKED_SUFFIX) or not os.path.isfile(locked_path):
        raise LockerError(f"locked file not found: {locked_path}")

    folder_path = locked_path[: -len(LOCKED_SUFFIX)]
    if os.path.exists(folder_path):
        raise LockerError(f"'{folder_path}' already exists; not overwriting it")

    with open(locked_path, "rb") as f:
        blob = f.read()
    zip_bytes = decrypt(blob, master_key)      # DecryptionError stops us here

    staging = folder_path + ".unlocking"
    if os.path.exists(staging):                # leftover from an earlier crash
        shutil.rmtree(staging)

    try:
        os.makedirs(staging)
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
            if zf.testzip() is not None:
                raise LockerError("the unlocked data is damaged")
            zf.extractall(staging)
        os.replace(staging, folder_path)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise

    os.remove(locked_path)                      # deleted last
    return folder_path
