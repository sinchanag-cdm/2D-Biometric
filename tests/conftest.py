import numpy as np
import pytest


@pytest.fixture
def rng():
    return np.random.default_rng(42)


@pytest.fixture(autouse=True)
def private_device_key(tmp_path, monkeypatch):
    """Tests never touch the real data/device.key."""
    from crypto import keys
    monkeypatch.setattr(keys, "DEVICE_KEY_PATH", tmp_path / "device.key")


@pytest.fixture(autouse=True)
def fast_scrypt(monkeypatch):
    """scrypt is slow on purpose; tests use a cheaper setting."""
    from crypto import backup_password, keys
    monkeypatch.setattr(keys, "SCRYPT_N", 2 ** 10)
    monkeypatch.setattr(backup_password, "SCRYPT_N", 2 ** 10)


@pytest.fixture(autouse=True)
def private_challenge_file(tmp_path, monkeypatch):
    from liveness import liveness
    monkeypatch.setattr(liveness, "LAST_CHALLENGE_FILE", tmp_path / "last_challenge.txt")


@pytest.fixture(autouse=True)
def private_liveness_log(tmp_path, monkeypatch):
    from app import face_backend
    monkeypatch.setattr(face_backend, "LIVENESS_LOG", tmp_path / "liveness.log")
