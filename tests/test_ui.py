"""Automated tests for FaceVault UI helpers and end-to-end Streamlit flows (stub mode)."""
import html
import re
import time
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pytest

from ui import camera_stage, icons, log_screen, state, theme

POPUP_IS_NORMAL = state._DEFAULT_PREFS["in_page"]       # before the fixture below switches it off


def test_parse_camera_messages():
    m1 = camera_stage.parse_camera_message("Getting ready ...")
    assert m1["stage"] == "looking"

    m2 = camera_stage.parse_camera_message("Blink your eyes  (11s)")
    assert m2["stage"] == "liveness"
    assert m2["icon"] == "blink"
    assert m2["seconds_left"] == 11

    m3 = camera_stage.parse_camera_message("Turn your head to your LEFT  (8s)")
    assert m3["stage"] == "liveness"
    assert m3["icon"] == "turn_left"
    assert m3["seconds_left"] == 8

    m4 = camera_stage.parse_camera_message("Now look straight at the camera")
    assert m4["stage"] == "capturing"
    assert m4["captured"] is None

    m5 = camera_stage.parse_camera_message("Hold still, look at the camera (3/7)")
    assert m5["stage"] == "capturing"
    assert m5["captured"] == 3
    assert m5["total"] == 7

    m6 = camera_stage.parse_camera_message("Checking your face ...")
    assert m6["stage"] == "verifying"


def test_quality_hints_and_preview_annotation():
    for reason in ("ok", "no_face", "multiple_faces", "face_cut_off", "face_too_small", "too_dark", "too_bright", "too_blurry"):
        msg, tone = camera_stage.friendly_quality_hint(reason)
        assert msg
        assert tone in ("ok", "warn", "info")

    raw = np.zeros((120, 160, 3), dtype=np.uint8)
    raw_copy = raw.copy()
    annotated = camera_stage.annotate_preview(raw, stage="liveness", tone="warn")
    assert annotated.shape == raw.shape
    assert np.array_equal(raw, raw_copy)  # original frame is never mutated


def test_log_classification_and_filters():
    now = datetime(2026, 12, 14, 15, 0, 0)
    rows = [
        {"time": now.strftime("%Y-%m-%d %H:%M:%S"), "username": "alice", "event": "UNLOCK_OK", "detail": "doc.pdf"},
        {"time": (now - timedelta(days=2)).strftime("%Y-%m-%d %H:%M:%S"), "username": "bob", "event": "LIVENESS_FAIL", "detail": "timeout"},
        {"time": (now - timedelta(days=20)).strftime("%Y-%m-%d %H:%M:%S"), "username": "alice", "event": "REGISTER", "detail": "face + TOTP"},
    ]

    assert log_screen.classify_event("UNLOCK_OK")["outcome"] == "success"
    assert log_screen.classify_event("LIVENESS_FAIL")["outcome"] == "failure"

    assert len(log_screen.filter_logs(rows, outcome="Failed / Warning", now=now)) == 1
    assert len(log_screen.filter_logs(rows, date_window="Today", now=now)) == 1
    assert len(log_screen.filter_logs(rows, date_window="Last 7 days", now=now)) == 2
    assert len(log_screen.filter_logs(rows, username="alice", now=now)) == 2
    assert len(log_screen.filter_logs(rows, event_type="Enrollment", now=now)) == 1


def test_free_output_path_and_icons(tmp_path):
    existing = tmp_path / "report.pdf"
    existing.write_bytes(b"orig")
    candidate = state.free_output_path(existing)
    assert candidate.name == "report (unlocked).pdf"
    assert not candidate.exists()

    for name in ("brand", "shield", "camera", "lock", "unlock", "blink", "turn_left", "smile"):
        assert "<svg" in icons.svg(name)

    headline, tip = state.friendly_error("liveness failed")
    assert "movements" in headline
    assert tip



def test_camera_stage_uses_passed_reason_without_reanalyzing(monkeypatch):
    import time as time_mod
    import streamlit as st
    from app.face_backend import CameraSession, warmup_real_backend
    import face.detect as detect_mod

    # Ensure on_camera_frame never calls analyze_frame on stall
    def _forbid(*a, **kw):
        raise AssertionError("analyze_frame should not be called by camera_stage")

    monkeypatch.setattr(detect_mod, "analyze_frame", _forbid)

    class _Box:
        def __init__(self):
            self.last = None

        def markdown(self, val, **kw):
            self.last = val

        def progress(self, *a, **kw):
            pass

        def image(self, *a, **kw):
            pass

        def empty(self):
            pass

    st.session_state["_cam_chips"] = _Box()
    st.session_state["_cam_banner"] = _Box()
    st.session_state["_cam_prog"] = _Box()
    st.session_state["_cam_hint"] = _Box()
    st.session_state["_cam_img"] = _Box()
    st.session_state["_cam_rt"] = {
        "last_draw": 0.0,
        "last_crop": 1,
        "last_crop_ts": time_mod.monotonic() - 1.5,
    }

    frame = np.zeros((120, 160, 3), dtype=np.uint8)
    camera_stage.on_camera_frame(frame, "Hold still, look at the camera (1/7)", reason="too_dark")
    assert "More light needed" in (st.session_state["_cam_hint"].last or "")

    # CameraSession._emit remains compatible with 2-arg callbacks
    seen = []
    sess = CameraSession(on_frame=lambda f, t: seen.append((f is not None, t)))
    sess._emit(frame, "hello", reason="ok")
    assert seen == [(True, "hello")]

    # Warm-up failure is swallowed cleanly so normal flow never breaks
    monkeypatch.setattr(detect_mod, "_get_landmarker", _forbid)
    warmup_real_backend()


# ---------- the whole app, in demo mode ----------
@pytest.fixture
def app(tmp_path, monkeypatch):
    """Returns a function that opens the app in a new browser tab. All tabs share one laptop."""
    import streamlit as st
    import storage.logs as logs_module
    from streamlit.testing.v1 import AppTest

    app_path = str(Path("ui/app.py").resolve())
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("FACEVAULT_REAL_FACE", raising=False)
    monkeypatch.delenv("FACEVAULT_ADMIN_PIN", raising=False)
    monkeypatch.setattr(logs_module, "_PROJECT_ROOT", tmp_path)
    st.cache_resource.clear()
    # Most tests are about unlocking to the disk. The pop-up has its own tests below.
    monkeypatch.setitem(state._DEFAULT_PREFS, "in_page", False)
    yield lambda: AppTest.from_file(app_path, default_timeout=15).run()
    st.cache_resource.clear()


def _click(at, key: str) -> None:
    at.button(key=key).click().run()
    assert not at.exception


def _nav(at, label: str) -> None:
    next(b for b in at.sidebar.button if b.label == label).click().run()
    assert not at.exception


def _has(at, key: str) -> bool:
    return any(b.key == key for b in at.button)


def _text(at) -> str:
    return "\n".join(m.value for m in at.markdown)


def _stub(at, name: str, value: bool) -> None:
    at.sidebar.checkbox(key=f"stub_{name}").set_value(value).run()


def _register(at, name: str, new_face: bool = False) -> str:
    """From the account page to My files. new_face: pretend it is a different person."""
    if new_face:
        _stub(at, "match", False)
    at.text_input(key="reg_user").set_value(name).run()
    _click(at, "reg_start_btn")
    assert len(at.code) == 1                    # the optional app code, shown once
    if new_face:
        _stub(at, "match", True)
    return _choose_password(at, "aB3$xy")


def _choose_password(at, password: str) -> str:
    """On the page to choose a password: type it twice and go on."""
    at.text_input(key="new_password_1").set_value(password)
    at.text_input(key="new_password_2").set_value(password)
    _click(at, "save_password")
    assert _has(at, "lock_btn") and password not in _text(at)
    assert "new_password_1" not in at.session_state
    return password


def _pick(monkeypatch, path) -> None:
    monkeypatch.setattr(state, "browse_file", lambda *a, **kw: str(path))


def _copy(tmp_path, name: str) -> Path | None:
    """The unlocked copy that is open in its program now."""
    return next(iter((tmp_path / "open_items_demo").glob(f"*/{name}")), None)


def _login(at, name: str | None = None) -> None:
    if name:
        at.selectbox(key="login_user").set_value(name).run()
    _click(at, "login_btn")


def _database(tmp_path):
    from storage.db import Database
    return Database(tmp_path / "data" / "app.db")


def test_first_start_to_locked_to_unlocked_to_locked_again(app, tmp_path, monkeypatch):
    sample = tmp_path / "secret_note.txt"
    sample.write_bytes(b"biometric-vault-payload")
    locked = tmp_path / "secret_note.txt.locked"
    _pick(monkeypatch, sample)

    at = app()
    assert _has(at, "reg_start_btn")            # nobody registered yet: no login page, no menu
    assert not _has(at, "logout_btn")
    _register(at, "alice")
    assert "No files locked yet" in _text(at)

    _click(at, "lock_btn")
    assert locked.is_file() and not sample.exists()
    assert "secret_note.txt is locked" in _text(at)

    _click(at, "unlock_0")
    copy = _copy(tmp_path, "secret_note.txt")
    assert copy.read_bytes() == b"biometric-vault-payload" and locked.is_file() and not sample.exists()
    assert not _has(at, "unlock_0")

    _click(at, "relock_0")                      # an unlocked file is one click from locked again
    assert locked.is_file() and not sample.exists() and not copy.parent.exists()
    assert not _has(at, "relock_0")

    _click(at, "unlock_0")
    _click(at, "forget_0")                      # leave it unlocked
    assert sample.read_bytes() == b"biometric-vault-payload" and not locked.exists()
    assert not _has(at, "relock_0") and not _has(at, "unlock_0")

    _nav(at, "Activity")
    assert "You locked secret_note.txt" in _text(at) and "You unlocked secret_note.txt" in _text(at)


def test_login_needs_the_right_face_and_logout_hides_everything(app, tmp_path, monkeypatch):
    sample = tmp_path / "salary.pdf"
    sample.write_bytes(b"x")
    _pick(monkeypatch, sample)
    at = app()
    _register(at, "alice")
    _click(at, "lock_btn")
    _click(at, "logout_btn")
    assert _has(at, "login_btn") and "salary.pdf" not in _text(at)

    at = app()                                  # a new tab, or a refreshed page, is logged out too
    assert _has(at, "login_btn") and "salary.pdf" not in _text(at)
    _stub(at, "match", False)
    _click(at, "login_btn")
    assert "doesn't match the account" in _text(at).replace("&#x27;", "'")
    _click(at, "fv_modal_cancel")
    assert _has(at, "login_btn") and "salary.pdf" not in _text(at)

    _stub(at, "match", True)
    _click(at, "login_btn")
    assert "salary.pdf" in _text(at)
    _nav(at, "Activity")
    assert "You logged in" in _text(at) and "A face check failed" in _text(at)


def test_people_see_and_open_only_their_own_files(app, tmp_path, monkeypatch):
    photo = tmp_path / "alice_photo.jpg"
    photo.write_bytes(b"alice-jpg-bytes")
    _pick(monkeypatch, photo)
    at = app()
    _register(at, "alice")
    _click(at, "lock_btn")
    locked = tmp_path / "alice_photo.jpg.locked"

    _nav(at, "People")
    _click(at, "add_person")
    assert _has(at, "reg_start_btn")
    for name in ("alice", "ALICE", "  Alice "):
        at.text_input(key="reg_user").set_value(name).run()
        _click(at, "reg_start_btn")
        assert "This username is already taken. Please choose another username." in _text(at)
        assert "_fv_modal" not in at.session_state              # the camera doesn't even open
    _register(at, "bob", new_face=True)
    assert "alice_photo.jpg" not in _text(at)

    _pick(monkeypatch, locked)                  # bob picks alice's locked file himself
    _click(at, "pick_locked")
    assert "open this file" in _text(at)
    assert locked.is_file() and not photo.exists()
    _click(at, "fv_modal_cancel")
    for page in ("Activity", "Settings"):
        _nav(at, page)
        assert "alice" not in _text(at)
    _click(at, "open_keys")
    _click(at, "gen_bio_btn")
    assert "Your face brought back the right 256-bit key" in _text(at)

    _click(at, "logout_btn")
    assert set(at.selectbox(key="login_user").options) == {"alice", "bob"}
    at.selectbox(key="login_user").set_value("alice").run()
    _click(at, "login_btn")
    _click(at, "pick_locked")
    assert _copy(tmp_path, "alice_photo.jpg").read_bytes() == b"alice-jpg-bytes"
    assert not _has(at, "unlock_0") and _has(at, "relock_0")     # now it is the open one on her list


def test_failed_or_closed_check_changes_nothing_and_can_be_repeated(app, tmp_path, monkeypatch):
    at = app()
    _stub(at, "liveness", False)
    at.text_input(key="reg_user").set_value("alice").run()
    _click(at, "reg_start_btn")
    assert "No account was created yet" in _text(at)
    _click(at, "fv_modal_cancel")
    assert "_fv_modal" not in at.session_state
    db = _database(tmp_path)
    assert db.get_user("alice") is None
    db.close()

    _stub(at, "liveness", True)
    _register(at, "alice")
    sample = tmp_path / "note.txt"
    sample.write_bytes(b"popup-secret")
    locked = tmp_path / "note.txt.locked"
    _pick(monkeypatch, sample)

    _click(at, "lock_btn")
    assert locked.is_file() and not sample.exists()

    _stub(at, "liveness", False)
    _click(at, "unlock_0")
    assert "note.txt was not unlocked" in _text(at)
    assert locked.is_file() and not sample.exists()
    _click(at, "fv_modal_cancel")
    _stub(at, "liveness", True)
    _click(at, "unlock_0")
    assert _copy(tmp_path, "note.txt").read_bytes() == b"popup-secret"


def test_release_camera_closes_the_webcam():
    closed = []

    class _Cam:
        def get_embedding(self):
            return [0.1] * 128

        def close(self):
            closed.append(True)

    class _Wf:
        class backend:
            get_embedding = _Cam().get_embedding

    camera_stage.release_camera(_Wf())
    assert closed == [True]


def test_same_face_cannot_make_a_second_account_and_no_name_is_shown(app):
    at = app()
    _register(at, "alice")
    _click(at, "logout_btn")
    _click(at, "login_new")
    at.text_input(key="reg_user").set_value("bob").run()
    _click(at, "reg_start_btn")
    messages = [m.value for m in at.markdown if "This face is already registered with another account." in m.value]
    assert len(messages) == 1 and "alice" not in messages[0]
    assert "alice" not in str(at.session_state["_fv_modal_err"])


def test_scan_again_needs_the_password_and_keeps_files_and_password(app, tmp_path, monkeypatch):
    sample = tmp_path / "plan.txt"
    sample.write_bytes(b"first")
    _pick(monkeypatch, sample)
    at = app()
    password = _register(at, "alice")
    _click(at, "lock_btn")
    db = _database(tmp_path)
    uid = db.get_user("alice")["id"]
    before = tuple(db.get_template(uid))

    _nav(at, "Face check")
    _click(at, "rescan_btn")
    at.text_input(key="fv_scan_password").set_value("aaaaaa")
    _click(at, "fv_scan_go")
    assert "password isn't right" in html.unescape(_text(at)) and tuple(db.get_template(uid)) == before

    _stub(at, "liveness", False)
    at.text_input(key="fv_scan_password").set_value(password)
    _click(at, "fv_scan_go")
    at.run()
    assert "Your earlier face scan still works" in _text(at)
    _click(at, "fv_modal_cancel")
    assert tuple(db.get_template(uid)) == before

    _stub(at, "liveness", True)
    _click(at, "fv_scan_start")
    assert "Your new face scan is saved" in _text(at)
    after = tuple(db.get_template(uid))
    assert after != before and db.get_template(uid)["key_check"] == before[3]      # a new scan, the same key
    db.close()
    _nav(at, "Home")
    _click(at, "unlock_0")
    assert _copy(tmp_path, "plan.txt").read_bytes() == b"first"
    _click(at, "logout_btn")
    _click(at, "login_password")
    _type_password(at, password)
    assert _has(at, "lock_btn")


def test_things_that_cannot_be_locked_are_refused_before_the_camera_opens(app, tmp_path, monkeypatch):
    at = app()
    _register(at, "alice")
    empty = tmp_path / "empty.txt"
    empty.touch()
    _pick(monkeypatch, empty)
    _click(at, "lock_btn")
    assert "empty.txt is an empty file" in _text(at)
    assert not _has(at, "fv_modal_cancel") and empty.exists()

    (tmp_path / "empty_dir").mkdir()
    monkeypatch.setattr(state, "browse_folder", lambda *a, **kw: str(tmp_path / "empty_dir"))
    _click(at, "lock_folder_btn")
    assert "_fv_modal" not in at.session_state

    def _boom(*a, **kw):
        raise RuntimeError("dialog blocked")

    monkeypatch.setattr(state, "browse_file", _boom)
    _click(at, "lock_btn")
    assert "dialog blocked" in _text(at)


def test_folder_is_locked_and_comes_back_complete(app, tmp_path, monkeypatch):
    folder = tmp_path / "NotesDir"
    (folder / "sub").mkdir(parents=True)
    (folder / "sub" / "memo.txt").write_text("folder secret", encoding="utf-8")
    (folder / "empty_sub").mkdir()
    monkeypatch.setattr(state, "browse_folder", lambda *a, **kw: str(folder))
    at = app()
    _register(at, "alice")
    _click(at, "lock_folder_btn")
    locked = tmp_path / "NotesDir.folder.locked"
    assert locked.is_file() and not folder.exists()
    for press in ("unlock_0", "relock_0", "unlock_0", "forget_0"):
        _click(at, press)
    assert not locked.exists() and not list((tmp_path / "open_items_demo").glob("*/*"))
    assert (folder / "sub" / "memo.txt").read_text(encoding="utf-8") == "folder secret"
    assert (folder / "empty_sub").is_dir()


def test_personal_and_work_lists(app, tmp_path, monkeypatch):
    at = app()
    _register(at, "alice")
    _nav(at, "Lock and unlock")
    for name, space in (("home.txt", "Personal"), ("client.txt", "Work")):
        (tmp_path / name).write_text("x", encoding="utf-8")
        _pick(monkeypatch, tmp_path / name)
        at.segmented_control(key="space").set_value(space).run()
        _click(at, "lock_btn")
    assert "client.txt</div>" in _text(at) and "home.txt</div>" not in _text(at)
    _click(at, "move_0")
    assert "No work files locked yet" in _text(at)
    at.segmented_control(key="space").set_value("Personal").run()
    assert "client.txt</div>" in _text(at) and "home.txt</div>" in _text(at)


def test_files_locked_with_the_old_screens_are_listed_and_open(app, tmp_path):
    """The update is installed over the old version, whose list had no Personal or Work label."""
    at = app()
    _register(at, "alice")
    from app.workflow import Workflow
    from ui.app import build_backend
    import json

    listed, unlisted = tmp_path / "old.txt", tmp_path / "only_in_db.txt"
    for f in (listed, unlisted):
        f.write_text("from the old version", encoding="utf-8")
    db = _database(tmp_path)
    wf = Workflow(db, build_backend())
    wf.lock("alice", listed)
    wf.lock("alice", unlisted)
    db.close()
    (tmp_path / "data" / "locked_files_stub.json").write_text(json.dumps([{
        "user": "alice", "original": str(listed), "locked": f"{listed}.locked", "when": "18 Dec 2026, 18:01",
    }]), encoding="utf-8")

    at = app()
    _click(at, "login_btn")
    assert "old.txt" in _text(at) and "only_in_db.txt" in _text(at)
    _click(at, "unlock_0")
    _click(at, "unlock_0")
    for f in (listed, unlisted):
        assert _copy(tmp_path, f.name).read_text(encoding="utf-8") == "from the old version"


def test_settings_are_remembered_per_person(app, tmp_path, monkeypatch):
    at = app()
    _register(at, "alice")
    _nav(at, "Settings")
    at.toggle(key="pref_delete_original").set_value(False).run()
    _nav(at, "Home")
    sample = tmp_path / "keep.txt"
    sample.write_text("x", encoding="utf-8")
    _pick(monkeypatch, sample)
    _click(at, "lock_btn")
    assert sample.exists() and (tmp_path / "keep.txt.locked").is_file()
    assert state.prefs("alice")["delete_original"] is False
    assert state.prefs("bob")["delete_original"] is True


def test_without_demo_mode_a_broken_camera_setup_never_accepts_any_face(app, monkeypatch):
    at = app()
    _register(at, "alice")
    monkeypatch.setenv("FACEVAULT_REAL_FACE", "1")
    import app.face_backend as face_backend

    def _broken(*a, **kw):
        raise RuntimeError("model missing")

    monkeypatch.setattr(face_backend, "make_backend", _broken)
    monkeypatch.setattr(face_backend, "start_warmup_async", lambda: None)
    at = app()
    assert "start the face check" in _text(at)
    assert not at.button and not at.checkbox


def _admin(at, pin: str) -> None:
    """From the admin door to the admin page."""
    at.text_input(key="fv_admin_pin_input").set_value(pin)
    next(b for b in at.button if b.label == "Open the admin page").click().run()
    assert not at.exception


def test_admin_page_has_its_own_pin_and_shows_all_accounts(app, tmp_path, monkeypatch):
    sample = tmp_path / "alice_secret.txt"
    sample.write_bytes(b"alice-data")
    _pick(monkeypatch, sample)
    at = app()
    password = _register(at, "alice")
    _click(at, "lock_btn")
    _nav(at, "People")
    _click(at, "add_person")
    _register(at, "bob", new_face=True)
    _nav(at, "Settings")
    _click(at, "open_log")
    assert "bob" in _text(at) and "alice" not in _text(at)       # a user sees only their own log

    _nav(at, "Settings")
    _click(at, "open_admin")
    assert "There is no admin PIN yet" in _text(at) and "alice" not in _text(at)
    pin, wrong = "admin-pin-2026", "wrong-pin-0000"
    monkeypatch.setenv("FACEVAULT_ADMIN_PIN", pin)
    at.run()
    _admin(at, wrong)
    assert "Invalid administrator PIN" in _text(at) and wrong not in _text(at) and "alice" not in _text(at)
    _admin(at, pin)
    text = _text(at)
    assert "alice_secret.txt" in text and "Registered users" in text and "Wrong admin PIN" in text
    assert 'fv-metric-val">2<' in text                            # registered users
    for secret in (pin, password, "alice-data"):
        assert secret not in text
    assert "fv_admin_pin_input" not in at.session_state and pin not in repr(at.session_state._state)

    at.selectbox(key="admin_kind").set_value("Registration").run()
    at.text_input(key="admin_search").input("alice_secret").run()
    assert "Nothing found" in _text(at)

    at2 = app()                                 # another tab is not an admin
    _click(at2, "open_admin_door")              # the page can be reached without being a user
    assert "It needs the admin PIN" in _text(at2) and "alice" not in _text(at2)

    _click(at, "admin_exit")
    assert _has(at, "lock_btn")                 # back to bob, who is still logged in
    at.session_state["_fv_nav_target"] = "Admin"
    at.run()
    assert "It needs the admin PIN" in _text(at) and "alice" not in _text(at)


def test_admin_access_ends_when_the_page_is_left(app, monkeypatch):
    monkeypatch.setenv("FACEVAULT_ADMIN_PIN", "135790")
    at = app()
    _register(at, "alice")
    _nav(at, "Settings")
    _click(at, "open_admin")
    _admin(at, "135790")
    assert "All accounts on this computer" in _text(at)
    at.session_state["_fv_nav_target"] = "Home"                    # any other way out of the page
    at.run()
    assert "_fv_admin_token" not in at.session_state


def test_admin_deletes_a_user_only_after_files_are_unlocked(app, tmp_path, monkeypatch):
    monkeypatch.setenv("FACEVAULT_ADMIN_PIN", "135790")
    doc = tmp_path / "keep.txt"
    doc.write_text("locked content", encoding="utf-8")
    _pick(monkeypatch, doc)
    at, admin = app(), None
    _register(at, "alice")
    _click(at, "lock_btn")
    admin = app()
    _click(admin, "open_admin_door")
    assert not _has(admin, "admin_del_btn")
    _admin(admin, "135790")
    assert admin.button(key="admin_del_btn").disabled and "unlocked first" in admin.warning[0].value

    _click(at, "unlock_0")
    admin.run()
    assert admin.button(key="admin_del_btn").disabled              # open in its program is not enough
    _click(at, "forget_0")
    admin.run()
    for typed in ("", "wrong"):
        admin.text_input(key="admin_del_confirm").set_value(typed).run()
        _click(admin, "admin_del_btn")
        assert "name doesn't match" in html.unescape(_text(admin))
    admin.text_input(key="admin_del_confirm").set_value("alice").run()
    _click(admin, "admin_del_btn")
    assert "Account deleted" in _text(admin)
    db = _database(tmp_path)
    assert db.get_user("alice") is None
    db.close()
    at.run()
    assert _has(at, "reg_start_btn") and not _has(at, "logout_btn")     # logged out, nobody left


# ---------- backup password ----------
def _type_password(at, password: str) -> None:
    at.text_input(key="fv_password").set_value(password)
    _click(at, "fv_password_go")


def test_backup_password_opens_everything_when_the_face_is_not_recognised(app, tmp_path, monkeypatch):
    sample = tmp_path / "salary.pdf"
    sample.write_bytes(b"x")
    _pick(monkeypatch, sample)
    at = app()
    password = _register(at, "alice")
    assert len(password) == 6
    _click(at, "logout_btn")

    _stub(at, "match", False)
    _click(at, "login_btn")
    assert "doesn't match the account" in html.unescape(_text(at))
    _click(at, "fv_use_password")               # from inside the failed face check
    _type_password(at, "aaaaaa")
    assert "password isn't right" in html.unescape(_text(at)) and not _has(at, "lock_btn")
    _type_password(at, f" {password} ")
    _click(at, "lock_btn")                      # logged in, so locking needs no check
    assert (tmp_path / "salary.pdf.locked").is_file() and not sample.exists()
    _click(at, "unlock_0")                      # the password is asked first from now on
    _type_password(at, password)
    assert _copy(tmp_path, "salary.pdf").read_bytes() == b"x"
    _click(at, "relock_0")
    _stub(at, "match", True)
    _click(at, "unlock_0")
    _click(at, "fv_use_face")
    assert _copy(tmp_path, "salary.pdf").exists()
    assert password.encode() not in (tmp_path / "data" / "app.db").read_bytes()


def test_old_account_gets_a_password_at_login_without_registering_again(app, tmp_path):
    at = app()
    _register(at, "alice")
    _click(at, "logout_btn")
    db = _database(tmp_path)
    db._conn.execute("DELETE FROM backup_passwords")
    db._conn.commit()
    template = tuple(db.get_template(db.get_user("alice")["id"]))

    at = app()
    assert not _has(at, "login_password")
    _click(at, "login_btn")
    password = _choose_password(at, "zZ9@ab")
    assert tuple(db.get_template(db.get_user("alice")["id"])) == template
    db.close()
    _click(at, "logout_btn")
    _click(at, "login_btn")
    assert _has(at, "lock_btn")                 # only asked once
    _click(at, "logout_btn")
    _click(at, "login_password")
    _type_password(at, password)
    assert _has(at, "lock_btn")


def test_new_password_from_settings_replaces_the_old_one(app):
    at = app()
    old = _register(at, "alice")
    _nav(at, "Password")
    _click(at, "new_password")
    new = _choose_password(at, "qW7#er")
    assert new != old
    _click(at, "logout_btn")
    _click(at, "login_password")
    _type_password(at, old)
    assert not _has(at, "lock_btn")
    _type_password(at, new)
    assert _has(at, "lock_btn")


# ---------- locks again by itself ----------
def _wait_until(check) -> None:
    end = time.time() + 8
    while not check():
        assert time.time() < end, "it did not happen in time"
        time.sleep(0.05)


def test_file_locks_itself_when_closed_even_after_logout(app, tmp_path, monkeypatch):
    from app import auto_lock
    from app.viewer_watch import Window
    sample = tmp_path / "plan.pdf"
    sample.write_bytes(b"first")
    locked = tmp_path / "plan.pdf.locked"
    _pick(monkeypatch, sample)
    windows = []
    monkeypatch.setattr(auto_lock.AutoLock.__init__, "__defaults__",
                        (lambda: list(windows), lambda p: False, time.time, 0.05))
    at = app()
    _register(at, "alice")
    _click(at, "lock_btn")
    _click(at, "unlock_0")
    assert "Open now. It locks by itself" in _text(at)
    windows.append(Window(7, "plan.pdf - Reader", "sumatrapdf.exe", True))
    time.sleep(1)
    copy = _copy(tmp_path, "plan.pdf")
    assert copy.exists()                        # still open: left alone
    copy.write_bytes(b"changed while open")
    _click(at, "logout_btn")
    windows.clear()
    _wait_until(lambda: not copy.parent.exists())
    assert locked.exists() and not sample.exists()

    _click(at, "login_btn")
    assert _has(at, "unlock_0") and not _has(at, "relock_0")
    _click(at, "unlock_0")
    assert _copy(tmp_path, "plan.pdf").read_bytes() == b"changed while open"


def test_file_left_open_when_the_laptop_was_switched_off_is_locked_at_the_next_start(app, tmp_path, monkeypatch):
    import streamlit as st
    sample = tmp_path / "plan.txt"
    sample.write_bytes(b"first")
    _pick(monkeypatch, sample)
    at = app()
    _register(at, "alice")
    _click(at, "lock_btn")
    _click(at, "unlock_0")
    copy = _copy(tmp_path, "plan.txt")
    copy.write_bytes(b"typed before the power cut")
    from app.open_items import OpenItems        # a process that stops lets go of everything
    monkeypatch.setattr(OpenItems, "claim", lambda self, wait=0: True)
    st.cache_resource.clear()                   # FaceVault starts again: nothing in memory
    at = app()
    assert not copy.parent.exists()             # locked before anybody logs in
    _click(at, "login_btn")
    _click(at, "unlock_0")
    assert _copy(tmp_path, "plan.txt").read_bytes() == b"typed before the power cut"


def test_what_an_earlier_version_left_unlocked_is_locked_at_login(app, tmp_path, monkeypatch):
    sample = tmp_path / "plan.txt"
    sample.write_bytes(b"first")
    at = app()
    _register(at, "alice")
    _click(at, "logout_btn")
    state._save_json(tmp_path / "data" / "open_files_stub.json",
                     [{"user": "alice", "path": str(sample), "space": "Work"}])
    _click(at, "login_btn")
    assert "Locked again: plan.txt" in _text(at)
    assert not sample.exists() and (tmp_path / "plan.txt.locked").is_file()


def test_auto_lock_can_be_switched_off(app, tmp_path, monkeypatch):
    sample = tmp_path / "plan.txt"
    sample.write_bytes(b"first")
    _pick(monkeypatch, sample)
    at = app()
    _register(at, "alice")
    _nav(at, "Settings")
    at.toggle(key="pref_auto_lock").set_value(False).run()
    _nav(at, "Home")
    _click(at, "lock_btn")
    _click(at, "unlock_0")
    assert "Anyone using this laptop can open it" in _text(at)
    _click(at, "relock_0")
    assert not sample.exists()


# ---------- Home, face check, locking without a check, light and dark ----------
def test_locking_needs_no_face_check_after_login_but_unlocking_does(app, tmp_path, monkeypatch):
    sample = tmp_path / "plan.txt"
    sample.write_bytes(b"first")
    _pick(monkeypatch, sample)
    at = app()
    _register(at, "alice")
    _stub(at, "liveness", False)                # from here every face check fails
    _click(at, "lock_btn")
    assert (tmp_path / "plan.txt.locked").is_file() and not sample.exists()
    _click(at, "unlock_0")
    assert "plan.txt was not unlocked" in _text(at) and not sample.exists()
    _click(at, "fv_modal_cancel")
    _click(at, "logout_btn")
    assert "_fv_ticket" not in at.session_state


def test_logout_ends_the_login_in_the_backend_too(app, tmp_path, monkeypatch):
    sample = tmp_path / "plan.txt"
    sample.write_bytes(b"first")
    _pick(monkeypatch, sample)
    at = app()
    _register(at, "alice")
    old = {k: at.session_state[k] for k in ("_fv_ticket", "_fv_signed_in", "_fv_signed_in_mode")}
    _click(at, "logout_btn")
    assert _has(at, "login_btn") and not _has(at, "lock_btn")
    for name, value in old.items():             # somebody puts the old login back
        at.session_state[name] = value
    at.run()
    assert _has(at, "login_btn") and not _has(at, "lock_btn") and sample.exists()


def test_a_login_is_only_good_for_its_own_account(app):
    one = app()
    _register(one, "alice")
    _click(one, "logout_btn")
    _click(one, "login_new")
    _register(one, "bob", new_face=True)
    one.session_state["_fv_signed_in"] = "alice"                    # bob's ticket with alice's name
    one.run()
    assert _has(one, "login_btn") and not _has(one, "lock_btn")


def test_logged_out_after_half_an_hour_without_use(app, monkeypatch):
    from app.sessions import Sessions
    now = [time.time()]
    idle, _clock, on_expired = Sessions.__init__.__defaults__
    monkeypatch.setattr(Sessions.__init__, "__defaults__", (idle, lambda: now[0], on_expired))
    at = app()
    _register(at, "alice")
    now[0] += 29 * 60
    at.run()
    assert _has(at, "lock_btn")                 # using the page starts the half hour again
    now[0] += 31 * 60
    at.run()
    assert _has(at, "login_btn") and "You were logged out" in _text(at)


def test_home_shows_how_things_stand(app, tmp_path, monkeypatch):
    at = app()
    _register(at, "<b>alice")
    assert "Welcome back, &lt;b&gt;alice" in _text(at) and "<b>Ready</b>" in _text(at)
    for n in range(5):
        (tmp_path / f"f{n}.txt").write_text("x", encoding="utf-8")
        _pick(monkeypatch, tmp_path / f"f{n}.txt")
        _click(at, "lock_btn")
    assert "<b>5</b>" in _text(at)
    assert "f4.txt</div>" in _text(at) and "f0.txt</div>" not in _text(at)
    _click(at, "see_all")
    assert "f0.txt</div>" in _text(at)


def test_face_check_changes_nothing(app):
    at = app()
    _register(at, "alice")
    _click(at, "check_btn")
    assert "FaceVault recognised you" in _text(at)
    _nav(at, "Face check")
    _stub(at, "match", False)
    _click(at, "check_btn")
    assert "doesn't match the account" in html.unescape(_text(at))


def test_dark_mode_is_remembered_and_works_before_login(app):
    import streamlit as st
    before = {n: st.get_option(f"theme.{n}") for n in
              ("base", "primaryColor", "backgroundColor", "secondaryBackgroundColor", "textColor")}
    try:
        at = app()
        _click(at, "look_door")
        assert st.get_option("theme.base") == "dark" and "--fv-bg: #0E1628" in _text(at)
        _register(at, "alice")
        at = app()
        assert at.button(key="look_door").label == "Light mode"
        _click(at, "login_btn")
        _click(at, "look")
        assert st.get_option("theme.base") == "light" and "--fv-bg: #EEF2FB" in _text(at)
    finally:
        for name, value in before.items():
            st._config.set_option(f"theme.{name}", value)


def test_every_section_opens(app):
    at = app()
    _register(at, "alice")
    for page in ("Lock and unlock", "Face check", "Password", "People", "Activity", "Settings", "Home"):
        _nav(at, page)
        assert (f"<h1>{page}</h1>" in _text(at)) != (page == "Home")


# ---------- files in a pop-up ----------
def _samples(folder):
    """One small file of every kind that the pop-up shows."""
    import io
    import wave
    from PIL import Image
    picture = Image.new("RGB", (400, 300), (200, 60, 40))
    for ext in ("jpg", "png", "gif", "webp", "bmp"):
        picture.save(folder / f"a.{ext}")
    picture.save(folder / "a.pdf", save_all=True, append_images=[picture, picture])
    with wave.open(str(folder / "a.wav"), "wb") as out:
        out.setnchannels(1); out.setsampwidth(2); out.setframerate(8000); out.writeframes(bytes(1600))
    (folder / "a.mp4").write_bytes(bytes(2000))
    (folder / "a.mp3").write_bytes(bytes(2000))
    (folder / "a.txt").write_text("first line\n\n<b>secret</b> & more", encoding="utf-8")
    return [f"a.{e}" for e in ("jpg", "png", "gif", "webp", "bmp", "pdf", "wav", "mp4", "mp3", "txt")]


def test_popup_shows_every_kind_and_writes_nothing_to_disk(app, tmp_path, monkeypatch):
    monkeypatch.setitem(state._DEFAULT_PREFS, "in_page", True)
    at = app()
    _register(at, "alice")
    for name in _samples(tmp_path):
        _pick(monkeypatch, tmp_path / name)
        _click(at, "lock_btn")
        _click(at, "unlock_0")
        text = _text(at)
        assert "can't show this file" not in html.unescape(text), name
        assert _has(at, "fv_view_close"), name
        if name.endswith((".jpg", ".png", ".gif", ".webp", ".bmp", ".pdf")):
            assert 'src="data:image/' in text.split("fv-view ")[-1], name
        if name == "a.txt":
            assert "first line&#10;&#10;&lt;b&gt;secret&lt;/b&gt; &amp; more" in text
        assert not (tmp_path / name).exists() and (tmp_path / f"{name}.locked").is_file()
        _click(at, "fv_view_close")
        assert f"{name} is closed" in _text(at) and "_fv_view" not in at.session_state
    _nav(at, "Activity")
    assert "You looked at a.pdf" in _text(at)


def test_popup_turns_pdf_pages(app, tmp_path, monkeypatch):
    monkeypatch.setitem(state._DEFAULT_PREFS, "in_page", True)
    _samples(tmp_path)
    _pick(monkeypatch, tmp_path / "a.pdf")
    at = app()
    _register(at, "alice")
    _click(at, "lock_btn")
    _click(at, "unlock_0")
    assert "Page 1 of 3" in _text(at) and at.button(key="fv_page_before").disabled
    _click(at, "fv_page_after")
    _click(at, "fv_page_after")
    assert "Page 3 of 3" in _text(at) and at.button(key="fv_page_after").disabled


def test_popup_can_open_the_usual_program_without_a_second_check(app, tmp_path, monkeypatch):
    monkeypatch.setitem(state._DEFAULT_PREFS, "in_page", True)
    note = tmp_path / "note.txt"
    note.write_text("hello", encoding="utf-8")
    _pick(monkeypatch, note)
    at = app()
    _register(at, "alice")
    _click(at, "lock_btn")
    _click(at, "unlock_0")
    _stub(at, "liveness", False)
    _click(at, "fv_view_program")
    assert _copy(tmp_path, "note.txt").read_text(encoding="utf-8") == "hello" and _has(at, "relock_0")
    assert "_fv_view" not in at.session_state


def test_damaged_and_unknown_files(app, tmp_path, monkeypatch):
    monkeypatch.setitem(state._DEFAULT_PREFS, "in_page", True)
    at = app()
    _register(at, "alice")
    for name in ("broken.pdf", "broken.jpg"):
        (tmp_path / name).write_bytes(b"not really")
        _pick(monkeypatch, tmp_path / name)
        _click(at, "lock_btn")
        _click(at, "unlock_0")
        assert "can't show this file here" in html.unescape(_text(at))
        _click(at, "fv_view_close")
    (tmp_path / "report.odt").write_bytes(b"word")
    _pick(monkeypatch, tmp_path / "report.odt")
    _click(at, "lock_btn")
    _click(at, "unlock_0")
    assert _copy(tmp_path, "report.odt").exists() and _has(at, "relock_0")      # its program opens it


def test_popup_is_gone_after_logout_and_needs_a_check(app, tmp_path, monkeypatch):
    monkeypatch.setitem(state._DEFAULT_PREFS, "in_page", True)
    (tmp_path / "note.txt").write_text("top secret", encoding="utf-8")
    _pick(monkeypatch, tmp_path / "note.txt")
    at = app()
    _register(at, "alice")
    _click(at, "lock_btn")
    _stub(at, "match", False)
    _click(at, "unlock_0")
    assert "top secret" not in _text(at)
    _click(at, "fv_modal_cancel")
    _stub(at, "match", True)
    _click(at, "unlock_0")
    assert "top secret" in _text(at)
    _click(at, "logout_btn")
    assert "top secret" not in _text(at) and "_fv_view" not in at.session_state


def test_five_wrong_tries_then_a_count_down(app):
    at = app()
    _stub(at, "liveness", False)
    at.text_input(key="reg_user").set_value("alice").run()
    _click(at, "reg_start_btn")
    for _ in range(4):
        _click(at, "fv_modal_retry")
    assert "Too many tries" in _text(at) and not _has(at, "fv_modal_retry")
    assert at.button(key="fv_modal_wait").disabled
    _stub(at, "liveness", True)
    _click(at, "fv_modal_cancel")
    _click(at, "reg_start_btn")                 # starting again doesn't get around it
    assert "Too many tries" in _text(at)
    at.session_state["_fv_wait_until"] = 0


# ---------- a password of your own ----------
def test_password_must_be_chosen_after_registering_and_follows_the_rules(app):
    at = app()
    at.text_input(key="reg_user").set_value("alice").run()
    _click(at, "reg_start_btn")
    assert not _has(at, "password_later")
    assert "Suggested password" not in _text(at)            # nothing is made for them
    for first, second, why in (("aB3$x", "aB3$x", "exactly 6"), ("abcdef", "abcdef", "a number and a symbol"),
                               ("aB3 xy", "aB3 xy", "without spaces"), ("aB3$xy", "aB3$xz", "not the same")):
        at.text_input(key="new_password_1").set_value(first)
        at.text_input(key="new_password_2").set_value(second)
        _click(at, "save_password")
        assert why in html.unescape(_text(at)) and not _has(at, "lock_btn")
    _nav(at, "Home")                                        # no way around it
    assert _has(at, "save_password") and not _has(at, "lock_btn")
    _choose_password(at, "aB3$xy")
    _nav(at, "Password")
    assert "You chose your own password" in _text(at)


def test_suggested_password_is_only_a_suggestion(app, tmp_path):
    at = app()
    at.text_input(key="reg_user").set_value("alice").run()
    _click(at, "reg_start_btn")
    _click(at, "suggest_password")
    first = at.session_state["_fv_suggested"]
    _click(at, "other_suggestion")
    second = at.session_state["_fv_suggested"]
    db = _database(tmp_path)
    assert first != second and db.get_backup(db.get_user("alice")["id"]) is None
    _click(at, "use_suggestion")
    _click(at, "save_password")
    assert _has(at, "lock_btn") and "_fv_suggested" not in at.session_state
    _click(at, "logout_btn")
    _click(at, "login_password")
    _type_password(at, second)
    assert _has(at, "lock_btn")
    db.close()


def test_generated_password_works_until_an_own_one_is_chosen(app, tmp_path):
    at = app()
    old = _register(at, "alice")
    _click(at, "logout_btn")
    db = _database(tmp_path)
    db._conn.execute("UPDATE backup_passwords SET own = 0")         # as if an earlier version made it
    db._conn.commit()
    db.close()
    at = app()
    _click(at, "login_password")
    _type_password(at, old)
    assert "FaceVault made your password" in _text(at)
    _click(at, "password_later")
    assert _has(at, "lock_btn") and "Choose your own" in _text(at)
    _click(at, "logout_btn")
    _click(at, "login_btn")
    new = _choose_password(at, "nN8%ew")
    _click(at, "logout_btn")
    _click(at, "login_password")
    _type_password(at, old)
    assert not _has(at, "lock_btn")
    _type_password(at, new)
    assert _has(at, "lock_btn")


def test_picture_is_gone_from_home(app):
    at = app()
    _register(at, "alice")
    assert "data:image/svg" not in _text(at) and "Welcome back, alice" in _text(at)


# ---------- forgot my password ----------
def test_forgot_password_on_the_login_page_needs_the_face_first(app, tmp_path):
    at = app()
    old = _register(at, "alice")
    _click(at, "logout_btn")
    _stub(at, "match", False)
    _click(at, "login_forgot")                              # somebody else, or no proof at all
    assert "doesn't match the account" in html.unescape(_text(at)) and "password was not changed" in _text(at)
    for inside in ("lock_btn", "save_password", "logout_btn", "fv_use_password"):
        assert not _has(at, inside)
    _click(at, "fv_modal_cancel")
    assert _has(at, "login_btn") and "_fv_ticket" not in at.session_state

    _stub(at, "match", True)
    _click(at, "login_forgot")
    assert "Choose a new password" in _text(at) and not _has(at, "lock_btn")
    _click(at, "password_later")                            # changed their mind: not inside the app
    assert _has(at, "login_btn") and not _has(at, "lock_btn") and "_fv_ticket" not in at.session_state

    _click(at, "login_forgot")
    _nav(at, "Home")                                        # no way around the page
    assert _has(at, "save_password") and not _has(at, "lock_btn")
    new = _choose_password(at, "nN8%ew")
    _click(at, "logout_btn")
    _click(at, "login_password")
    _type_password(at, old)
    assert not _has(at, "lock_btn")
    _type_password(at, new)
    assert _has(at, "lock_btn")


def test_forgot_password_inside_the_password_window(app):
    at = app()
    _register(at, "alice")
    _click(at, "logout_btn")
    _click(at, "login_password")
    _click(at, "fv_forgot")
    at.run()
    assert "Choose a new password" in _text(at) and not _has(at, "lock_btn")


def test_old_account_forgets_the_password_and_still_gets_the_new_scan(app, tmp_path, monkeypatch):
    from app.workflow import Workflow
    at = app()
    _register(at, "alice")
    _click(at, "logout_btn")
    done = []
    monkeypatch.setattr(Workflow, "needs_new_scan", lambda self, name: not done)
    again = Workflow.scan_again
    monkeypatch.setattr(Workflow, "scan_again", lambda self, *a, **k: (again(self, *a, **k), done.append(1)))
    _click(at, "login_btn")
    assert "One new face scan" in _text(at)
    _click(at, "fv_scan_forgot")
    at.run()
    assert "Choose a new password" in _text(at) and not _has(at, "lock_btn")
    at.text_input(key="new_password_1").set_value("nN8%ew")
    at.text_input(key="new_password_2").set_value("nN8%ew")
    _click(at, "save_password")
    assert _has(at, "fv_scan_start")                        # the password was typed just now: not asked again
    _click(at, "fv_scan_start")
    assert done and "Your new face scan is saved" in _text(at)


def test_files_open_in_the_popup_unless_switched_off(app, tmp_path, monkeypatch):
    from tests.test_office_view import docx
    assert POPUP_IS_NORMAL
    monkeypatch.setitem(state._DEFAULT_PREFS, "in_page", True)
    letter = tmp_path / "letter.docx"
    letter.write_bytes(docx("Dear *Priya* $x$"))
    _pick(monkeypatch, letter)
    at = app()
    _register(at, "alice")
    _click(at, "lock_btn")
    _click(at, "unlock_0")
    assert "Dear *Priya* $x$" in _text(at) and _has(at, "fv_view_close")
    assert not letter.exists() and _copy(tmp_path, "letter.docx") is None      # nothing unlocked on the disk
    _click(at, "fv_view_program")
    assert _copy(tmp_path, "letter.docx") is not None
