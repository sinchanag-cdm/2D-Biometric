"""AES-256-GCM file locking. Takes a 32-byte key; knows nothing about faces."""
import os
import uuid
from pathlib import Path
from typing import Optional, Tuple

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAGIC = b"FKL1"          # file header, also used as authenticated data
SUFFIX = ".locked"


class WrongKeyError(Exception):
    """Wrong key, or the locked file was modified."""


def _check_key(key: bytes) -> None:
    if len(key) != 32:
        raise ValueError("Key must be exactly 32 bytes (AES-256)")


def write_safely(path, data: bytes) -> Path:
    """Write next to the target first, then swap it in with one rename.

    The temporary file is in the SAME folder as the target, so this also works when the
    project and the file are on different drives (Windows cannot rename across drives:
    WinError 17). If anything fails half way, the old file is still there, unharmed.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{uuid.uuid4().hex[:12]}.fltmp")
    try:
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return path


def lock_file(path, key: bytes, out_dir: Optional[str] = None) -> Tuple[Path, bytes]:
    """Encrypt a file. Returns (locked_path, nonce). Original is left untouched."""
    _check_key(key)
    src = Path(path)
    nonce = os.urandom(12)
    ciphertext = AESGCM(key).encrypt(nonce, src.read_bytes(), MAGIC)
    out = Path(out_dir or src.parent) / (src.name + SUFFIX)
    write_safely(out, MAGIC + nonce + ciphertext)
    return out, nonce


def unlock_file(locked_path, key: bytes, out_path) -> Path:
    """Decrypt a locked file to out_path. Raises WrongKeyError on failure."""
    _check_key(key)
    blob = Path(locked_path).read_bytes()
    if blob[:4] != MAGIC:
        raise ValueError("Not a locked file")
    nonce, ciphertext = blob[4:16], blob[16:]
    try:
        data = AESGCM(key).decrypt(nonce, ciphertext, MAGIC)
    except InvalidTag:
        raise WrongKeyError("Wrong key or file was tampered with")
    out = Path(out_path)
    return write_safely(out, data)
