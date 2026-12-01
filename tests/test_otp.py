import base64
from otp.otp import generate_secret, hotp, totp, verify_hotp, verify_totp

# RFC test key is the ASCII string "12345678901234567890"
SECRET = base64.b32encode(b"12345678901234567890").decode()

def test_hotp_rfc4226_vectors():
    expected = ["755224", "287082", "359152", "969429", "338314",
                "254676", "287922", "162583", "399871", "520489"]
    for counter, code in enumerate(expected):
        assert hotp(SECRET, counter) == code

def test_totp_rfc6238_vectors():
    cases = {59: "94287082", 1111111109: "07081804", 1111111111: "14050471",
             1234567890: "89005924", 2000000000: "69279037"}
    for t, code in cases.items():
        assert totp(SECRET, for_time=t, digits=8) == code

def test_verify_hotp_window():
    assert verify_hotp(SECRET, "287922", counter=4, window=3) == 6
    assert verify_hotp(SECRET, "287922", counter=0, window=3) is None

def test_verify_totp_clock_drift():
    code = totp(SECRET, for_time=1000)
    assert verify_totp(SECRET, code, for_time=1000 + 30)       # 1 step late: ok
    assert not verify_totp(SECRET, code, for_time=1000 + 120)  # too old

def test_generate_secret_is_random():
    assert generate_secret() != generate_secret()