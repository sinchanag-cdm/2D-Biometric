import pytest

from crypto import keys
from crypto.file_lock import WrongKeyError


def test_wrap_round_trip_and_label():
    kek, k = keys.new_key(), keys.new_key()
    blob = keys.wrap_key(kek, k, "face")
    assert keys.unwrap_key(kek, blob, "face") == k
    with pytest.raises(WrongKeyError):
        keys.unwrap_key(kek, blob, "other")
    with pytest.raises(WrongKeyError):
        keys.unwrap_key(keys.new_key(), blob, "face")


def test_device_key_is_stable(tmp_path):
    p = tmp_path / "d.key"
    assert keys.load_device_key(p) == keys.load_device_key(p)
    assert len(keys.load_device_key(p)) == 32
