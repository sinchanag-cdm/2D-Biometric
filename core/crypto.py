"""
core/crypto.py

Low-level cryptographic building blocks for the secure folder locker.
This is Phase 1 of Member 1's work: everything else in the project
(folder locking, the master key, the controller) is built on these functions.

- AES-256-GCM: the actual "lock". It scrambles bytes using a 256-bit key,
  and it also detects if the encrypted data was changed even by one byte.
- scrypt: turns a password into a proper 256-bit key. It is deliberately
  slow so that guessing passwords is expensive.
- HKDF: turns other secret bytes (e.g. from a face scan) into a clean
  256-bit key. It is fast, and the `info` argument lets the same input
  produce different keys for different purposes.

This file never touches the filesystem. It takes bytes in and returns
bytes out.
"""

import os
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
from cryptography.hazmat.primitives import hashes
from cryptography.exceptions import InvalidTag

KEY_SIZE = 32     # 256 bits - required key length for AES-256
NONCE_SIZE = 12   # 96 bits - the standard nonce size for GCM
SALT_SIZE = 16    # 128 bits - plenty for a per-user salt


class DecryptionError(Exception):
    """Raised when decrypt() fails: wrong key OR tampered/corrupted data."""
    pass


def generate_salt() -> bytes:
    """A random salt. Generate once per user/folder and store it next to
    the encrypted data. It is not secret."""
    return os.urandom(SALT_SIZE)


def derive_key_from_password(password: str, salt: bytes) -> bytes:
    """Password -> 256-bit key using scrypt. Same password + same salt
    always gives the same key."""
    kdf = Scrypt(salt=salt, length=KEY_SIZE, n=2**14, r=8, p=1)
    return kdf.derive(password.encode("utf-8"))


def derive_key_hkdf(input_key_material: bytes, salt: bytes = None, info: bytes = b"") -> bytes:
    """Secret bytes -> clean 256-bit key using HKDF. Use this for anything
    that is not a typed password, e.g. bytes derived from a face scan."""
    hkdf = HKDF(algorithm=hashes.SHA256(), length=KEY_SIZE, salt=salt, info=info)
    return hkdf.derive(input_key_material)


def encrypt(plaintext: bytes, key: bytes) -> bytes:
    """Encrypt bytes with AES-256-GCM. Returns nonce (12 bytes) followed
    by the ciphertext. Keep the whole thing together; decrypt() expects
    exactly this format."""
    if len(key) != KEY_SIZE:
        raise ValueError(f"key must be {KEY_SIZE} bytes, got {len(key)}")
    nonce = os.urandom(NONCE_SIZE)
    aesgcm = AESGCM(key)
    ciphertext = aesgcm.encrypt(nonce, plaintext, associated_data=None)
    return nonce + ciphertext


def decrypt(blob: bytes, key: bytes) -> bytes:
    """Reverse of encrypt(). Raises DecryptionError if the key is wrong
    or the data was modified in any way."""
    if len(blob) < NONCE_SIZE:
        raise DecryptionError("data too short to contain a nonce")
    nonce, ciphertext = blob[:NONCE_SIZE], blob[NONCE_SIZE:]
    aesgcm = AESGCM(key)
    try:
        return aesgcm.decrypt(nonce, ciphertext, associated_data=None)
    except InvalidTag:
        raise DecryptionError("wrong key, or the data was tampered with/corrupted") from None