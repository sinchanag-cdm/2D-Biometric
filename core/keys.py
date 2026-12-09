"""
core/keys.py

Phase 2 of Member 1's work: the master key and "wrapping".

The idea, in plain words
------------------------
A folder is locked with ONE random master key. We never store that master
key openly. Instead we store sealed copies of it, called "wrapped" keys,
one per unlock method:

    master key --wrapped with--> face-derived secret      -> wrapped copy A
    master key --wrapped with--> password-derived secret  -> wrapped copy B

Either secret can open its own copy and get back the SAME master key.
Think of one safe, with its key sealed inside two small boxes that each
have their own lock.

Agreed names for the team (see the interface list):
    wrap_key(master, secret)       -> wrapped bytes
    unwrap_key(wrapped, secret)    -> master key
Member 3 will pass the face-derived key as `secret`. For typed passwords
there are two small helpers below that handle the salt for you.

This file only uses the functions from core/crypto.py.
"""

import os

from core.crypto import (
    encrypt, decrypt, DecryptionError,
    derive_key_hkdf, derive_key_from_password, generate_salt,
    KEY_SIZE, SALT_SIZE,
)

# A label mixed into the wrapping key, so a key made for wrapping can never
# be confused with a key made for some other purpose (e.g. the audit log).
WRAP_INFO = b"secure-locker/master-key-wrap/v1"


def generate_master_key() -> bytes:
    """A fresh random 256-bit master key. Create one per locked folder."""
    return os.urandom(KEY_SIZE)


def wrap_key(master: bytes, secret: bytes) -> bytes:
    """
    Seal the master key using `secret` (any secret bytes, e.g. the key
    that Member 3's face module produces). Returns bytes that are safe to
    store in the database.
    """
    if len(master) != KEY_SIZE:
        raise ValueError(f"master key must be {KEY_SIZE} bytes, got {len(master)}")
    if not secret:
        raise ValueError("secret must not be empty")
    wrapping_key = derive_key_hkdf(secret, info=WRAP_INFO)
    return encrypt(master, wrapping_key)


def unwrap_key(wrapped: bytes, secret: bytes) -> bytes:
    """
    Open a wrapped key using `secret` and return the master key.
    Raises DecryptionError if the secret is wrong or the wrapped data was
    changed in any way. The controller (Phase 4) catches that error.
    """
    if not secret:
        raise ValueError("secret must not be empty")
    wrapping_key = derive_key_hkdf(secret, info=WRAP_INFO)
    master = decrypt(wrapped, wrapping_key)
    if len(master) != KEY_SIZE:
        raise DecryptionError("unwrapped key has the wrong length")
    return master


def wrap_key_with_password(master: bytes, password: str) -> bytes:
    """
    Same as wrap_key, but the secret is a typed password. A random salt is
    made for you and stored at the front of the result, so you only need
    to save this one blob.
    """
    salt = generate_salt()
    secret = derive_key_from_password(password, salt)
    return salt + wrap_key(master, secret)


def unwrap_key_with_password(blob: bytes, password: str) -> bytes:
    """Reverse of wrap_key_with_password. Raises DecryptionError on a wrong
    password or damaged data."""
    if len(blob) < SALT_SIZE:
        raise DecryptionError("data too short to contain a salt")
    salt, wrapped = blob[:SALT_SIZE], blob[SALT_SIZE:]
    secret = derive_key_from_password(password, salt)
    return unwrap_key(wrapped, secret)