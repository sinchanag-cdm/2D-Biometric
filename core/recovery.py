"""
core/recovery.py

Phase 5 of Member 1's work: backup ways in, for when the face cannot be used.

1. RECOVERY CODE (permanent backup)
   A long random code such as  K7QM-2XRT-9HPA-WD4N-CE8F  shown ONCE when
   the folder is set up. The user writes it down. It wraps the master key
   exactly like a password does, so it opens the same folder.

2. TEMPORARY PASSKEY (injury cases)
   If the user's face changes for a while (bandage, swelling, stitches),
   they unlock once with the recovery code (or face, before surgery) and
   create a short passkey that only works until a set date. Afterwards it
   stops working, and the vault deletes it after it is used once.

   The expiry date is mixed into the key itself, so editing "expires_at"
   in the saved file does not extend it: the passkey simply stops opening
   the master key. (The check still trusts the computer's clock.)

Codes use only letters/digits that are hard to confuse (no 0/O, 1/I/L).
Typing is forgiving: lower case, spaces and dashes are all accepted.
"""

import base64
import secrets
import time

from core.crypto import DecryptionError
from core.keys import wrap_key_with_password, unwrap_key_with_password

ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"   # 31 easy-to-read characters
GROUP_LEN = 4
RECOVERY_GROUPS = 5        # 20 characters, about 99 bits of randomness
PASSKEY_GROUPS = 4         # 16 characters, about 79 bits
DEFAULT_PASSKEY_LIFETIME = 7 * 24 * 3600     # one week


class PasskeyExpired(Exception):
    """The temporary passkey's time is up."""
    pass


def _random_code(groups: int) -> str:
    chars = [secrets.choice(ALPHABET) for _ in range(groups * GROUP_LEN)]
    return "-".join("".join(chars[i:i + GROUP_LEN]) for i in range(0, len(chars), GROUP_LEN))


def normalise_code(code: str) -> str:
    """'k7qm 2xrt-9hpa' -> 'K7QM2XRT9HPA'. Used before every check."""
    return "".join(ch for ch in code.upper() if ch not in " -\t\r\n")


# ---- recovery code ---------------------------------------------------------

def generate_recovery_code() -> str:
    return _random_code(RECOVERY_GROUPS)


def wrap_with_recovery_code(master: bytes, code: str) -> bytes:
    return wrap_key_with_password(master, "recovery:" + normalise_code(code))


def unwrap_with_recovery_code(blob: bytes, code: str) -> bytes:
    """Returns the master key. Raises DecryptionError for a wrong code."""
    return unwrap_key_with_password(blob, "recovery:" + normalise_code(code))


# ---- temporary passkey -----------------------------------------------------

def _passkey_secret(passkey: str, expires_at: int) -> str:
    return f"temp:{expires_at}:{normalise_code(passkey)}"


def create_temp_passkey(master: bytes, valid_for_seconds: int = DEFAULT_PASSKEY_LIFETIME,
                        now: float = None):
    """
    Make a temporary passkey for an already-unlocked master key.
    Returns (passkey_to_show_the_user, record_to_save).
    The record is JSON-ready: {"wrapped": base64 text, "expires_at": unix time}.
    """
    if valid_for_seconds <= 0:
        raise ValueError("valid_for_seconds must be positive")
    now = time.time() if now is None else now
    expires_at = int(now + valid_for_seconds)
    passkey = _random_code(PASSKEY_GROUPS)
    blob = wrap_key_with_password(master, _passkey_secret(passkey, expires_at))
    record = {"wrapped": base64.b64encode(blob).decode("ascii"), "expires_at": expires_at}
    return passkey, record


def unwrap_temp_passkey(record: dict, passkey: str, now: float = None) -> bytes:
    """
    Returns the master key. Raises PasskeyExpired if the time is up, or
    DecryptionError for a wrong passkey or an edited record.
    """
    now = time.time() if now is None else now
    try:
        expires_at = int(record["expires_at"])
        blob = base64.b64decode(record["wrapped"])
    except (KeyError, TypeError, ValueError):
        raise DecryptionError("temporary passkey record is damaged") from None
    if now >= expires_at:
        raise PasskeyExpired("this temporary passkey has expired")
    return unwrap_key_with_password(blob, _passkey_secret(passkey, expires_at))
