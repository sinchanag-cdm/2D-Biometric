"""The problems found when the project was tried on another laptop."""
import hashlib
import os
import threading
import time
from pathlib import Path

import numpy as np
import pytest

from app import face_backend
from app.face_backend import CameraSession, Cancelled, FaceModel
from app.workflow import AuthError
from tests.test_workflow import setup


# ---------- file on D:, project on E: ----------
def two_drives(monkeypatch, tmp_path):
    """Strict stand-in for Windows: a rename only works inside one folder."""
    real = os.replace

    def replace(a, b):
        drive = [Path(p).resolve().parent for p in (a, b)]
        if drive[0] != drive[1]:
            raise OSError(17, "The system cannot move the file to a different disk drive")
        return real(a, b)

    monkeypatch.setattr(os, "replace", replace)


@pytest.mark.parametrize("folder", [False, True])
def test_open_and_lock_again_across_drives(tmp_path, monkeypatch, folder):
    import app.workflow as w
    monkeypatch.setattr(w, "OPEN_DIR", tmp_path / "E" / "open")
    wf, *_ = setup(tmp_path)
    (tmp_path / "D").mkdir()
    item = tmp_path / "D" / "work"
    if folder:
        item.mkdir()
        (item / "a.txt").write_text("old")
    else:
        item.write_text("old")
    two_drives(monkeypatch, tmp_path)
    locked = wf.lock("alice", item, delete_original=True)
    opened = wf.open_locked("alice", locked)
    (opened.opened_path / "a.txt" if folder else opened.opened_path).write_text("edited")
    wf.close_opened(opened)
    assert not opened.work_dir.exists()
    assert [p.name for p in (tmp_path / "D").iterdir()] == [locked.name]    # no leftovers
    out = wf.restore("alice", locked, tmp_path / "D" if folder else item)
    assert (out / "a.txt" if folder else out).read_text() == "edited"


def test_failed_save_keeps_the_old_locked_file(tmp_path, monkeypatch):
    from crypto import file_lock
    target = tmp_path / "a.locked"
    target.write_bytes(b"old")

    def broken(a, b):
        raise OSError("disk full")

    monkeypatch.setattr(file_lock.os, "replace", broken)
    with pytest.raises(OSError):
        file_lock.write_safely(target, b"new")
    assert target.read_bytes() == b"old" and len(list(tmp_path.iterdir())) == 1


# ---------- registration looked frozen ----------
class FakeCamera:
    def release(self):
        pass


@pytest.fixture
def camera(monkeypatch):
    monkeypatch.setattr(face_backend, "open_camera", FakeCamera)

    def read(cap):
        time.sleep(0.005)
        return np.zeros((480, 640, 3), np.uint8)

    monkeypatch.setattr(face_backend, "read_frame", read)


def test_picture_keeps_moving_while_the_model_loads(camera):
    model, texts = FaceModel(), []
    session = CameraSession(on_frame=lambda f, t: texts.append(t), model=model)
    threading.Timer(0.2, model.ready.set).start()
    session._wait_for_model(session._camera())
    assert len(texts) > 5 and "Loading the face model" in texts[0]


def test_model_error_is_shown(camera):
    model = FaceModel()
    model.error = "file missing"
    model.ready.set()
    session = CameraSession(model=model)
    with pytest.raises(AuthError, match="file missing"):
        session._wait_for_model(session._camera())


def test_says_what_is_wrong_with_the_picture(camera, monkeypatch):
    monkeypatch.setattr(face_backend, "analyze_frame",
                        lambda f: {"ok": False, "message": "Too dark - add more light"})
    texts = []
    session = CameraSession(on_frame=lambda f, t: texts.append(t), timeout=0.1)
    with pytest.raises(AuthError, match="Too dark"):
        session.get_embedding()
    assert "Too dark - add more light" in texts


def test_cancel_is_not_a_failed_try(tmp_path):
    wf, db, face, live, f = setup(tmp_path)

    def cancel():
        raise Cancelled("Cancelled")

    wf.backend.liveness_check = cancel
    for _ in range(5):
        with pytest.raises(Cancelled):
            wf.lock("alice", f)
    assert wf.log.count_failures_since(db.get_user("alice")["id"], 300) == 0


def test_embeddings_always_use_one_batch_size(monkeypatch):
    from face import embed
    sizes = []

    class DeepFace:
        @staticmethod
        def represent(img_path, **_):
            sizes.append(len(img_path))
            return [[{"embedding": [float(c[0, 0, 0]), 1.0]}] for c in img_path]

    monkeypatch.setattr(embed, "_deepface", DeepFace)
    out = embed.embed_crops([np.full((4, 4, 3), i, np.uint8) for i in range(7)])
    assert sizes == [embed.BATCH, embed.BATCH]
    assert [round(v[0] / v[1]) for v in out] == list(range(7))       # order kept, padding dropped


# ---------- light behind the person ----------
def face_picture(low, high):
    rng = np.random.default_rng(0)
    img = np.full((480, 640, 3), 250, np.uint8)                       # bright window
    img[140:340, 220:420] = rng.integers(low, high, (200, 200, 1), dtype=np.uint8)
    lm = np.array([[220 / 640, 140 / 480, 0], [420 / 640, 340 / 480, 0]], np.float32)
    return img, lm


def test_dark_face_is_brightened_and_normal_face_untouched():
    from face.detect import _face_grey, fix_light
    normal, lm = face_picture(20, 230)
    assert fix_light(normal, lm) is normal
    dark, lm = face_picture(20, 50)
    before, after = _face_grey(dark, lm), _face_grey(fix_light(dark, lm), lm)
    assert after.mean() > before.mean() + 50 and np.ptp(after) > 200


def test_backlit_face_is_usable_but_a_black_one_is_not(monkeypatch):
    from face import detect
    for (low, high), reason in {(20, 50): "ok", (0, 8): "too_dark"}.items():
        img, lm = face_picture(low, high)
        monkeypatch.setattr(detect, "head_angles", lambda *a: (0.0, 5.0))
        monkeypatch.setattr(detect, "_detect_all", lambda f: [lm])
        assert detect.analyze_frame(img)["reason"] == reason


# ---------- damaged TensorFlow download ----------
def test_download_continues_and_replaces_a_damaged_file(tmp_path, monkeypatch):
    from scripts import install
    good = os.urandom(1000)
    calls = []

    class Reply:
        status = 206

        def __init__(self, data):
            self.data = data

        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

        def read(self):
            return self.data

    def urlopen(req, timeout):
        a, b = map(int, req.headers["Range"][6:].split("-"))
        calls.append(a)
        if len(calls) == 2:
            raise ConnectionResetError("dropped")
        data = good[a:b + 1]
        return Reply(b"x" * len(data) if len(calls) == 1 else data)      # first piece damaged

    monkeypatch.setattr(install.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(install.time, "sleep", lambda s: None)
    monkeypatch.setattr(install, "PIECE", 400)
    out = install.download("http://x", 1000, hashlib.sha256(good).hexdigest(), tmp_path / "tf.whl")
    assert out.read_bytes() == good
    assert calls == [0, 400, 400, 800, 0, 400, 800]
