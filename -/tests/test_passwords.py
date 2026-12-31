import string

import pytest

from otp import passwords as pw


def test_password_has_every_kind_of_character():
    for _ in range(50):
        p = pw.generate_password(16)
        assert len(p) == 16
        assert any(c in string.ascii_lowercase for c in p)
        assert any(c in string.ascii_uppercase for c in p)
        assert any(c in string.digits for c in p)
        assert any(c in pw.SYMBOLS for c in p)


def test_short_password_refused():
    with pytest.raises(ValueError):
        pw.generate_password(4)


def test_strength_labels():
    assert pw.password_strength("abc") == "Weak"
    assert pw.password_strength("abcdef12") == "Medium"
    assert pw.password_strength("Abcdef12!xyz") == "Strong"


def test_backup_codes_unique_and_normalised():
    codes = pw.generate_backup_codes(8)
    assert len(set(codes)) == 8
    c = codes[0]
    assert pw.normalize_code(c.lower().replace("-", " ")) == c
