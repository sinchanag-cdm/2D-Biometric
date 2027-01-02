"""The backup password: opens your files when the camera doesn't recognise you.

The person chooses it: 6 characters with at least one letter, one number and one symbol.
FaceVault only suggests one when asked; a suggestion has no characters that look alike (0 O o, 1 l I i).

It is never stored. What is stored is the file key, encrypted with a key made from
  - the password, through scrypt (slow on purpose: about half a second per guess), and
  - data/device.key, so the database alone is not enough to start guessing.
Six characters are not many (about 36 bits if random, less if chosen). That is fine against somebody typing guesses, because
app/workflow.py allows only 5 wrong ones in 5 minutes. It is the reason for the two points above.
"""
import os
import secrets

from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from crypto import keys

LETTERS = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghjkmnpqrstuvwxyz"
DIGITS = "23456789"
SYMBOLS = "@#$%&*+=?!"
LENGTH = 6
SCRYPT_N = 2 ** 17      # 128 MB and about half a second


def suggest() -> str:
    while True:
        word = "".join(secrets.choice(LETTERS + DIGITS + SYMBOLS) for _ in range(LENGTH))
        if all(set(word) & set(group) for group in (LETTERS, DIGITS, SYMBOLS)):
            return word


def problem(password: str) -> str:
    """What is wrong with a password somebody chose, or "" if it can be used."""
    if len(password) != LENGTH:
        return f"Use exactly {LENGTH} characters. You typed {len(password)}."
    if " " in password or not password.isascii() or not password.isprintable():
        return "Use only the letters, numbers and symbols on your keyboard, without spaces."
    missing = [name for name, found in (
        ("a letter", any(c.isalpha() for c in password)),
        ("a number", any(c.isdigit() for c in password)),
        ("a symbol such as @ or #", any(not c.isalnum() for c in password))) if not found]
    return f"Add {' and '.join(missing)}." if missing else ""


def _kek(password: str, salt: bytes) -> bytes:
    slow = Scrypt(salt=salt, length=32, n=SCRYPT_N, r=8, p=1).derive(password.strip().encode())
    return keys.hkdf(slow + keys.load_device_key(), "backup-password", salt)


def wrap(key: bytes, password: str, user_id: int) -> tuple[bytes, bytes]:
    """(salt, encrypted file key), both safe to store."""
    salt = os.urandom(16)
    return salt, keys.wrap_key(_kek(password, salt), key, f"backup:{user_id}")


def unwrap(password: str, salt: bytes, wrapped: bytes, user_id: int) -> bytes:
    """The file key. Raises WrongKeyError for a wrong password."""
    return keys.unwrap_key(_kek(password, salt), wrapped, f"backup:{user_id}")
