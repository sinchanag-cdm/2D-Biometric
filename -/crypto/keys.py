"""Key helpers (Member 1): wrap a key with another key, derive keys, the device key.

  wrap_key(kek, key, label)    AES-256-GCM encrypt a 32-byte key; the label is checked too
  unwrap_key(kek, blob, label) reverse; raises WrongKeyError for a wrong key or label
  hkdf(secret, info, salt)     turn any secret into a proper 32-byte key
  key_from_password(pw, salt)  scrypt, for the one-time backup codes
  check_value(key)             HMAC stored next to helper data, to spot a wrong key
  load_device_key()            random key kept in data/device.key (never on GitHub)
"""
import hashlib
import hmac
import os
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from crypto.file_lock import WrongKeyError

DEVICE_KEY_PATH = Path("data") / "device.key"
SCRYPT_N = 2 ** 15     # scrypt cost: about 32 MB and ~0.1 s per guess, slows down guessing


def new_key() -> bytes:
    return os.urandom(32)


def encrypt(key: bytes, data: bytes, label: str) -> bytes:
    nonce = os.urandom(12)
    return nonce + AESGCM(key).encrypt(nonce, data, label.encode())


def decrypt(key: bytes, blob: bytes, label: str) -> bytes:
    try:
        return AESGCM(key).decrypt(blob[:12], blob[12:], label.encode())
    except (InvalidTag, ValueError) as exc:
        raise WrongKeyError("wrong key, wrong label or modified data") from exc


def wrap_key(kek: bytes, key: bytes, label: str) -> bytes:
    return encrypt(kek, key, label)


def unwrap_key(kek: bytes, blob: bytes, label: str) -> bytes:
    return decrypt(kek, blob, label)


def hkdf(secret: bytes, info: str, salt: bytes = b"") -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=salt or None,
                info=info.encode()).derive(secret)


def key_from_password(password: str, salt: bytes) -> bytes:
    """scrypt: slow on purpose, so trying many passwords offline is expensive."""
    return Scrypt(salt=salt, length=32, n=SCRYPT_N, r=8, p=1).derive(password.encode())


def check_value(key: bytes) -> bytes:
    return hmac.new(key, b"facelock-check", hashlib.sha256).digest()


def same(a: bytes, b: bytes) -> bool:
    return hmac.compare_digest(a, b)


def load_device_key(path=None) -> bytes:
    """Created on first use. It ties the template-match fallback to this laptop."""
    path = Path(path or DEVICE_KEY_PATH)
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(new_key())
    return path.read_bytes()
