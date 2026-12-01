"""Password generator (Member 2, M3). One-time codes live in otp/otp.py.

  generate_password(length)  strong random password for the generator screen
  password_strength(pw)      Weak / Medium / Strong label for the UI
  generate_backup_codes(n)   readable random codes like K7PQ-M2XD-9TRA
"""
import secrets
import string

PASSWORD_LENGTH = 16

SYMBOLS = "!@#$%^&*-_=+?"
# no 0/O, 1/I/L so codes are easy to read and type
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"


def generate_password(length: int = PASSWORD_LENGTH, symbols: bool = True) -> str:
    """Random password with at least one lowercase, uppercase, digit (and symbol)."""
    if length < 8:
        raise ValueError("length must be at least 8")
    groups = [string.ascii_lowercase, string.ascii_uppercase, string.digits]
    if symbols:
        groups.append(SYMBOLS)
    alphabet = "".join(groups)
    chars = [secrets.choice(g) for g in groups]
    chars += [secrets.choice(alphabet) for _ in range(length - len(chars))]
    secrets.SystemRandom().shuffle(chars)
    return "".join(chars)


def password_strength(password: str) -> str:
    """Rough label for the UI: Weak / Medium / Strong."""
    kinds = sum(
        any(c in group for c in password)
        for group in (string.ascii_lowercase, string.ascii_uppercase, string.digits, SYMBOLS)
    )
    if len(password) >= 12 and kinds >= 3:
        return "Strong"
    if len(password) >= 8 and kinds >= 2:
        return "Medium"
    return "Weak"


def generate_backup_codes(count: int = 8) -> list[str]:
    """Codes like 'K7PQ-M2XD-9TRA' (12 characters, about 59 bits of randomness each)."""
    codes = []
    for _ in range(count):
        raw = "".join(secrets.choice(CODE_ALPHABET) for _ in range(12))
        codes.append(f"{raw[:4]}-{raw[4:8]}-{raw[8:]}")
    return codes


def normalize_code(code: str) -> str:
    """Accept lowercase and missing dashes: 'k7pq m2xd 9tra' -> 'K7PQ-M2XD-9TRA'."""
    raw = "".join(c for c in code.upper() if c.isalnum())
    return f"{raw[:4]}-{raw[4:8]}-{raw[8:]}" if len(raw) == 12 else raw
