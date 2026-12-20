"""HOTP (RFC 4226) and TOTP (RFC 6238) using only the standard library."""
import base64
import hashlib
import hmac
import os
import struct
import time
from typing import Optional


def generate_secret(nbytes: int = 20) -> str:
    """Random base32 secret (20 bytes = 160 bits, the RFC recommendation)."""
    return base64.b32encode(os.urandom(nbytes)).decode()


def _key(secret: str) -> bytes:
    s = secret.upper().replace(" ", "")
    s += "=" * (-len(s) % 8)  # restore base32 padding
    return base64.b32decode(s)


def hotp(secret: str, counter: int, digits: int = 6) -> str:
    msg = struct.pack(">Q", counter)                       # 8-byte big-endian counter
    h = hmac.new(_key(secret), msg, hashlib.sha1).digest()  # HMAC-SHA1
    offset = h[-1] & 0x0F                                   # dynamic truncation
    code = struct.unpack(">I", h[offset:offset + 4])[0] & 0x7FFFFFFF
    return str(code % (10 ** digits)).zfill(digits)


def totp(secret: str, for_time: Optional[float] = None,
         step: int = 30, digits: int = 6) -> str:
    t = time.time() if for_time is None else for_time
    return hotp(secret, int(t // step), digits)


def verify_hotp(secret: str, code: str, counter: int,
                window: int = 3, digits: int = 6) -> Optional[int]:
    """Check code against counter..counter+window.
    Returns the matching counter (caller should store matched + 1), or None."""
    for c in range(counter, counter + window + 1):
        if hmac.compare_digest(hotp(secret, c, digits), code):
            return c
    return None


def verify_totp(secret: str, code: str, for_time: Optional[float] = None,
                step: int = 30, window: int = 1, digits: int = 6) -> bool:
    """Accept the current step plus/minus `window` steps, for clock drift."""
    t = time.time() if for_time is None else for_time
    for w in range(-window, window + 1):
        if hmac.compare_digest(totp(secret, t + w * step, step, digits), code):
            return True
    return False

def verify_totp_step(secret: str, code: str, for_time: Optional[float] = None,
                     step: int = 30, window: int = 1, digits: int = 6) -> Optional[int]:
    """Like verify_totp, but returns the matching time step (or None).
    The caller stores the step and rejects anything not newer, to stop replay."""
    t = time.time() if for_time is None else for_time
    for w in range(-window, window + 1):
        if hmac.compare_digest(totp(secret, t + w * step, step, digits), code):
            return int((t + w * step) // step)
    return None

