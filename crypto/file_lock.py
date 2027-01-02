"""AES-256-GCM file locking. Takes a 32-byte key; knows nothing about faces."""
import os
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


def lock_file(path, key: bytes, out_dir: Optional[str] = None) -> Tuple[Path, bytes]:
    """Encrypt a file atomically and verify round-trip decryption before returning.

    Original file is left untouched; callers decide whether to remove it.
    """
    _check_key(key)
    src = Path(path)
    plaintext = src.read_bytes()
    nonce = os.urandom(12)
    ciphertext = AESGCM(key).encrypt(nonce, plaintext, MAGIC)
    out = Path(out_dir or src.parent) / (src.name + SUFFIX)
    out.parent.mkdir(parents=True, exist_ok=True)

    tmp = out.with_name(out.name + ".tmp")
    try:
        with open(tmp, "wb") as fh:
            fh.write(MAGIC + nonce + ciphertext)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, out)
    except Exception:
        if tmp.exists():
            tmp.unlink(missing_ok=True)
        raise

    # Verify the written .locked file decrypts back to the exact original bytes
    try:
        blob = out.read_bytes()
        if blob[:4] != MAGIC:
            raise ValueError("Locked file verification failed: bad header")
        verified = AESGCM(key).decrypt(blob[4:16], blob[16:], MAGIC)
        if verified != plaintext:
            raise ValueError("Locked file verification failed: content mismatch")
    except Exception:
        out.unlink(missing_ok=True)
        raise
    return out, nonce


def read_locked(locked_path, key: bytes) -> bytes:
    """What is inside a locked file, without writing it to disk. Raises WrongKeyError on failure."""
    _check_key(key)
    blob = Path(locked_path).read_bytes()
    if blob[:4] != MAGIC:
        raise ValueError("Not a locked file")
    nonce, ciphertext = blob[4:16], blob[16:]
    try:
        return AESGCM(key).decrypt(nonce, ciphertext, MAGIC)
    except InvalidTag:
        raise WrongKeyError("Wrong key or file was tampered with")


def unlock_file(locked_path, key: bytes, out_path, overwrite: bool = False) -> Path:
    """Decrypt a locked file to out_path. Raises WrongKeyError on failure."""
    out = Path(out_path)
    if out.exists() and not overwrite:
        raise FileExistsError(f"Destination already exists: {out}")
    data = read_locked(locked_path, key)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + ".tmp")
    try:
        with open(tmp, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, out)
        if not out.is_file() or out.read_bytes() != data:
            raise ValueError("Unlocked file verification failed: content mismatch")
    except Exception:
        if tmp.exists():
            tmp.unlink(missing_ok=True)
        raise
    return out