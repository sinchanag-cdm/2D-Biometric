"""Automated tests for FaceVault UI helpers and end-to-end Streamlit flows (stub mode)."""
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pytest

from ui import camera_stage, icons, log_screen, state, theme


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
    assert "Liveness" in headline
    assert tip



def _nav(at, label: str) -> None:
    next(b for b in at.sidebar.button if b.label == label).click().run()

def test_streamlit_app_end_to_end_stub(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest
    import streamlit as st

    app_path = str(Path("ui/app.py").resolve())
    monkeypatch.chdir(tmp_path)

    st.cache_resource.clear()

    at = AppTest.from_file(app_path, default_timeout=15)
    at.run()
    assert not at.exception

    # Navigate to Register and enroll 'alice'
    _nav(at, "Register")
    assert not at.exception
    at.text_input(key="reg_user").input("alice").run()
    at.button(key="reg_start_btn").click().run()
    assert not at.exception
    assert len(at.code) >= 1  # one-time OTP secret shown

    # Duplicate username shows friendly error (without Retake Capture button)
    at.button(key="reg_start_btn").click().run()
    assert not at.exception
    assert not any(b.key == "reg_retake_fail" for b in at.button)

    # Navigate to Face Auth and verify zero-typing authentication succeeds
    _nav(at, "Face Auth")
    assert not at.exception
    at.button(key="auth_start_btn").click().run()
    assert not at.exception

    # Simulate liveness failure -> Cancel & Retry appear in Face Auth popup
    at.sidebar.checkbox(key="stub_liveness").set_value(False).run()
    at.button(key="auth_start_btn").click().run()
    assert not at.exception
    assert any(b.key == "fv_modal_retry" for b in at.button)
    assert any(b.key == "fv_modal_cancel" for b in at.button)
    at.button(key="fv_modal_cancel").click().run()
    assert not at.exception
    assert any(b.key == "auth_retry_btn" for b in at.button)

    # Restore stub liveness, lock & one-click unlock a file via Lock / Unlock screen
    at.sidebar.checkbox(key="stub_liveness").set_value(True).run()
    sample = tmp_path / "secret_note.txt"
    sample.write_bytes(b"biometric-vault-payload")

    _nav(at, "Lock / Unlock")
    assert not at.exception
    monkeypatch.setattr(state, "browse_file", lambda *a, **kw: str(sample))
    at.button(key="lock_btn").click().run()
    assert not at.exception
    assert not sample.exists()
    locked_file = tmp_path / "secret_note.txt.locked"
    assert locked_file.is_file()

    # One-click unlock (zero typing!)
    unlock_btn = next(b for b in at.button if (b.key or "").startswith("unlock_0_"))
    unlock_btn.click().run()
    assert not at.exception
    assert sample.is_file()
    assert sample.read_bytes() == b"biometric-vault-payload"

    # Visit Key Generator, Logs, and Home
    for page in ("Key Generator", "Logs", "Home"):
        _nav(at, page)
        assert not at.exception

    st.cache_resource.clear()


def test_logs_screen_my_activity_and_admin_pin_gate(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest
    import streamlit as st
    import storage.logs as logs_module

    app_path = str(Path("ui/app.py").resolve())
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("FACEVAULT_ADMIN_PIN", raising=False)
    monkeypatch.setattr(logs_module, "_PROJECT_ROOT", tmp_path)
    st.cache_resource.clear()

    at = AppTest.from_file(app_path, default_timeout=15)
    at.run()

    # Register alice and lock a file
    _nav(at, "Register")
    at.text_input(key="reg_user").input("alice").run()
    at.button(key="reg_start_btn").click().run()

    sample = tmp_path / "alice_secret.txt"
    sample.write_bytes(b"alice-data")
    monkeypatch.setattr(state, "browse_file", lambda *a, **kw: str(sample))
    _nav(at, "Lock / Unlock")
    at.button(key="lock_btn").click().run()

    # Also exercise file-picker RuntimeError -> APP_ERROR logged
    def _boom(*a, **kw):
        raise RuntimeError("dialog blocked")

    monkeypatch.setattr(state, "browse_file", _boom)
    at.button(key="lock_btn").click().run()
    assert not at.exception

    # Register bob (uncheck stub_match to simulate a different face)
    _nav(at, "Register")
    at.sidebar.checkbox(key="stub_match").set_value(False).run()
    at.text_input(key="reg_user").input("bob").run()
    at.button(key="reg_start_btn").click().run()
    at.sidebar.checkbox(key="stub_match").set_value(True).run()

    # Open Logs -> default is My Activity -> shows only bob, never alice's secret file
    _nav(at, "Logs")
    assert not at.exception
    assert at.radio(key="log_view_mode").value == "My Activity"
    rendered_html = "\n".join(m.value for m in at.markdown)
    assert "bob" in rendered_html
    assert "alice_secret.txt" not in rendered_html

    # Switch to All Users while FACEVAULT_ADMIN_PIN is unset -> fails securely
    at.radio(key="log_view_mode").set_value("All Users (Admin Access)").run()
    assert not at.exception
    assert any("Administrator PIN is not configured" in m.value for m in at.markdown)
    assert not any("alice_secret.txt" in m.value for m in at.markdown)

    # Set PIN in environment, enter wrong PIN -> still blocked and PIN never appears
    secret_pin = "admin-pin-2026"
    wrong_pin = "wrong-pin-0000"
    monkeypatch.setenv("FACEVAULT_ADMIN_PIN", secret_pin)
    at.run()
    at.text_input(key="fv_admin_pin_input").set_value(wrong_pin)
    next(b for b in at.button if b.label == "Verify Admin PIN").click().run()
    assert not at.exception
    rendered_html = "\n".join(m.value for m in at.markdown)
    assert "Invalid administrator PIN" in rendered_html
    assert wrong_pin not in rendered_html
    assert "alice_secret.txt" not in rendered_html

    # Enter valid PIN -> All Users table unlocks, shows both alice and bob, and PIN is cleared
    at.text_input(key="fv_admin_pin_input").set_value(secret_pin)
    next(b for b in at.button if b.label == "Verify Admin PIN").click().run()
    assert not at.exception
    rendered_html = "\n".join(m.value for m in at.markdown)
    assert "Admin Access Active" in rendered_html
    assert "alice_secret.txt" in rendered_html
    assert "bob" in rendered_html
    assert secret_pin not in rendered_html
    assert "fv_admin_pin_input" not in at.session_state
    assert secret_pin not in repr(at.session_state._state)

    # A second independent browser session/tab sharing the same cached Logger is NOT admin
    at2 = AppTest.from_file(app_path, default_timeout=15)
    at2.run()
    _nav(at2, "Logs")
    at2.radio(key="log_view_mode").set_value("All Users (Admin Access)").run()
    assert any("Admin Access Required" in m.value for m in at2.markdown)
    assert not any("alice_secret.txt" in m.value for m in at2.markdown)

    # Filter/search in All Users mode on session 1
    at.text_input(key="log_all_search").input("alice_secret").run()
    assert not at.exception
    assert any("alice_secret.txt" in m.value for m in at.markdown)
    at.text_input(key="log_all_search").input("").run()

    # Exit Admin -> revokes token and returns to PIN gate
    at.button(key="log_exit_admin").click().run()
    assert not at.exception
    assert any("Admin Access Required" in m.value for m in at.markdown)

    st.cache_resource.clear()


def test_multi_user_isolation_and_drag_drop_removed(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest
    import streamlit as st
    import storage.logs as logs_module

    app_path = str(Path("ui/app.py").resolve())
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("FACEVAULT_ADMIN_PIN", "multi-user-pin-99")
    monkeypatch.setattr(logs_module, "_PROJECT_ROOT", tmp_path)
    st.cache_resource.clear()

    at = AppTest.from_file(app_path, default_timeout=15)
    at.run()

    # a) Register 3 users: alice, bob, charlie (bob & charlie simulate distinct faces via stub_match=False)
    for idx, name in enumerate(("alice", "bob", "charlie")):
        _nav(at, "Register")
        at.sidebar.checkbox(key="stub_match").set_value(idx == 0).run()
        at.text_input(key="reg_user").set_value(name).run()
        at.button(key="reg_start_btn").click().run()
        assert not at.exception
        assert len(at.code) >= 1
    at.sidebar.checkbox(key="stub_match").set_value(True).run()

    # d) Duplicate username is handled cleanly
    at.text_input(key="reg_user").set_value("alice").run()
    at.button(key="reg_start_btn").click().run()
    assert not at.exception
    assert any("Username already registered" in m.value for m in at.markdown)

    # All 3 appear in Face Auth screen's user selector
    _nav(at, "Face Auth")
    assert not at.exception
    auth_opts = list(at.selectbox(key="auth_user_select").options)
    assert set(auth_opts) == {"alice", "bob", "charlie"}

    # b) Switch to alice, lock a file (drag-and-drop uploader must be removed)
    _nav(at, "Lock / Unlock")
    assert not at.exception
    assert not any(getattr(u, "key", None) == "lock_uploader" for u in at.get("file_uploader"))
    at.selectbox(key="lock_user_select").set_value("alice").run()
    alice_photo = tmp_path / "alice_photo.jpg"
    alice_photo.write_bytes(b"\xff\xd8\xff\xe0" + b"alice-jpg-bytes")
    monkeypatch.setattr(state, "browse_file", lambda *a, **kw: str(alice_photo))
    at.button(key="lock_btn").click().run()
    assert not at.exception
    assert not alice_photo.exists()
    alice_locked = tmp_path / "alice_photo.jpg.locked"
    assert alice_locked.is_file()

    # Switch to bob -> bob does NOT see alice's locked file in Lock / Unlock
    at.selectbox(key="lock_user_select").set_value("bob").run()
    assert not any("alice_photo.jpg" in m.value for m in at.markdown)

    # c) bob cannot unlock alice's .locked file (even if browsed directly)
    monkeypatch.setattr(state, "browse_file", lambda *a, **kw: str(alice_locked))
    at.button(key="pick_locked").click().run()
    assert not at.exception
    assert not alice_photo.exists()
    assert any("Key did not unlock this file" in m.value for m in at.markdown)

    # b) bob's My Activity shows only bob's activity (never alice's lock event or alice's username)
    _nav(at, "Logs")
    assert at.radio(key="log_view_mode").value == "My Activity"
    my_html = "\n".join(m.value for m in at.markdown)
    assert "bob" in my_html
    assert "File Locked" not in my_html
    assert "alice (#" not in my_html

    # a) Admin All Users logs show all 3 users and summary count = 3
    at.radio(key="log_view_mode").set_value("All Users (Admin Access)").run()
    at.text_input(key="fv_admin_pin_input").set_value("multi-user-pin-99")
    next(b for b in at.button if b.label == "Verify Admin PIN").click().run()
    assert not at.exception
    all_html = "\n".join(m.value for m in at.markdown)
    for name in ("alice", "bob", "charlie"):
        assert name in all_html
    assert "alice_photo.jpg" in all_html
    assert ">3<" in all_html

    st.cache_resource.clear()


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


def test_webcam_popup_register_lock_unlock_cancel_and_retry(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest
    import streamlit as st

    app_path = str(Path("ui/app.py").resolve())
    monkeypatch.chdir(tmp_path)
    st.cache_resource.clear()

    at = AppTest.from_file(app_path, default_timeout=15)
    at.run()

    # 1. Register popup: fail liveness -> Cancel -> user must NOT exist
    _nav(at, "Register")
    at.sidebar.checkbox(key="stub_liveness").set_value(False).run()
    at.text_input(key="reg_user").set_value("alice").run()
    at.button(key="reg_start_btn").click().run()
    assert not at.exception
    assert any(b.key == "fv_modal_cancel" for b in at.button)
    assert any(b.key == "fv_modal_retry" for b in at.button)

    at.button(key="fv_modal_cancel").click().run()
    assert not at.exception
    assert "_fv_modal" not in at.session_state
    assert len(at.code) == 0  # not registered

    # Retry via Retake Capture with liveness passing -> succeeds & closes popup
    at.sidebar.checkbox(key="stub_liveness").set_value(True).run()
    at.button(key="reg_retake_fail").click().run()
    assert not at.exception
    assert "_fv_modal" not in at.session_state
    assert len(at.code) >= 1

    # 2. Lock popup: fail -> Cancel (original kept, no .locked)
    sample = tmp_path / "note.txt"
    sample.write_bytes(b"popup-secret")
    monkeypatch.setattr(state, "browse_file", lambda *a, **kw: str(sample))
    _nav(at, "Lock / Unlock")
    at.sidebar.checkbox(key="stub_liveness").set_value(False).run()
    at.button(key="lock_btn").click().run()
    assert any(b.key == "fv_modal_cancel" for b in at.button)
    at.button(key="fv_modal_cancel").click().run()
    assert sample.is_file()
    assert not (tmp_path / "note.txt.locked").exists()

    # Retry via Try Again banner with liveness passing -> locks & closes popup (1 failure < 3 lockout)
    at.sidebar.checkbox(key="stub_liveness").set_value(True).run()
    at.button(key="lock_retry_last").click().run()
    assert not at.exception
    assert not sample.exists()
    assert (tmp_path / "note.txt.locked").is_file()

    # 3. Unlock popup: fail -> Cancel (stays locked) -> Try Again unlocks (2 failures < 3 lockout)
    at.sidebar.checkbox(key="stub_liveness").set_value(False).run()
    unlock_btn = next(b for b in at.button if (b.key or "").startswith("unlock_0_"))
    unlock_btn.click().run()
    assert any(b.key == "fv_modal_cancel" for b in at.button)
    at.button(key="fv_modal_cancel").click().run()
    assert not sample.exists()

    at.sidebar.checkbox(key="stub_liveness").set_value(True).run()
    at.button(key="lock_retry_last").click().run()
    assert not at.exception
    assert sample.is_file()
    assert sample.read_bytes() == b"popup-secret"

    # 4. release_camera closes open camera handle
    closed = {"n": 0}

    class _DummyCam:
        def get_embedding(self):
            return [0.1] * 128

        def close(self):
            closed["n"] += 1

    class _DummyWf:
        class _B:
            get_embedding = _DummyCam().get_embedding

        backend = _B()

    camera_stage.release_camera(_DummyWf())
    assert closed["n"] == 1

    st.cache_resource.clear()


def test_duplicate_face_popup_blocks_without_revealing_user(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest
    import streamlit as st

    app_path = str(Path("ui/app.py").resolve())
    monkeypatch.chdir(tmp_path)
    st.cache_resource.clear()

    at = AppTest.from_file(app_path, default_timeout=15)
    at.run()

    # Enroll alice
    _nav(at, "Register")
    at.text_input(key="reg_user").set_value("alice").run()
    at.button(key="reg_start_btn").click().run()
    assert len(at.code) >= 1

    # Try enrolling "bob" with same face (stub_match=True) -> blocked in pop-up without naming alice
    at.text_input(key="reg_user").set_value("bob").run()
    at.button(key="reg_start_btn").click().run()
    assert not at.exception
    assert any(b.key == "fv_modal_cancel" for b in at.button)
    err_msgs = [
        m.value for m in at.markdown
        if "This face is already registered. You cannot register it with another account." in m.value
    ]
    assert len(err_msgs) == 1
    assert "alice" not in err_msgs[0]
    assert "alice" not in str(at.session_state["_fv_modal_err"])

    at.button(key="fv_modal_cancel").click().run()
    assert not at.exception
    st.cache_resource.clear()


def test_reenroll_cancel_keeps_account_and_locked_files_block_retake(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest
    import streamlit as st
    from storage.db import Database

    app_path = str(Path("ui/app.py").resolve())
    monkeypatch.chdir(tmp_path)
    st.cache_resource.clear()

    at = AppTest.from_file(app_path, default_timeout=15)
    at.run()

    # Enroll alice
    _nav(at, "Register")
    at.text_input(key="reg_user").set_value("alice").run()
    at.button(key="reg_start_btn").click().run()
    assert len(at.code) >= 1

    db = Database(tmp_path / "data" / "app.db")
    alice_row = db.get_user("alice")
    assert alice_row is not None
    orig_uid = alice_row["id"]
    orig_tmpl = db.get_template(orig_uid)["helper_data"]
    db.close()

    # Turn off stub_liveness, click Retake Face Scan -> fails, then Cancel -> alice is untouched
    at.sidebar.checkbox[1].set_value(False).run()
    at.button(key="reg_retake_ok").click().run()
    assert any(b.key == "fv_modal_cancel" for b in at.button)
    at.button(key="fv_modal_cancel").click().run()
    assert not at.exception

    db = Database(tmp_path / "data" / "app.db")
    alice_after = db.get_user("alice")
    assert alice_after is not None
    assert alice_after["id"] == orig_uid
    assert db.get_template(orig_uid)["helper_data"] == orig_tmpl

    # Simulate alice having a locked file -> Register page warns and hides Retake Face Scan
    db.add_locked_file(orig_uid, "note.txt", str(tmp_path / "note.txt.vault"), b"123456789012")
    db.close()

    at.sidebar.checkbox[1].set_value(True).run()
    at.session_state["_reg_result"] = {
        "ok": True,
        "username": "alice",
        "kind": "TOTP",
        "secret": "DUMMYSECRET",
    }
    at.run()
    assert not any(b.key == "reg_retake_ok" for b in at.button)
    assert any("locked files" in w.value.lower() for w in at.warning)
    st.cache_resource.clear()


def test_ui_unlock_removes_locked_entry_and_blocks_empty_file(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest
    import streamlit as st
    from ui import state

    app_path = str(Path("ui/app.py").resolve())
    monkeypatch.chdir(tmp_path)
    st.cache_resource.clear()

    empty_file = tmp_path / "empty.txt"
    empty_file.write_bytes(b"")
    doc_file = tmp_path / "hello.txt"
    doc_file.write_text("hello facevault", encoding="utf-8")

    picked_queue = [str(empty_file), str(doc_file)]
    monkeypatch.setattr(state, "browse_file", lambda *_a, **_kw: picked_queue.pop(0))

    at = AppTest.from_file(app_path, default_timeout=15)
    at.run()
    _nav(at, "Register")
    at.text_input(key="reg_user").set_value("alice").run()
    at.button(key="reg_start_btn").click().run()

    # Go to Lock / Unlock -> picking empty file shows error and does NOT open modal
    _nav(at, "Lock / Unlock")
    at.button(key="lock_btn").click().run()
    assert not any(b.key == "fv_modal_cancel" for b in at.button)
    assert any("empty file" in m.value.lower() for m in at.markdown)

    # Pick non-empty file -> locks cleanly
    at.button(key="lock_btn").click().run()
    locked_file = tmp_path / "hello.txt.locked"
    assert locked_file.is_file()
    assert not doc_file.exists()

    # Click Unlock -> removes .locked file AND removes entry from list
    unlock_btn = next(b for b in at.button if b.key and b.key.startswith("unlock_0_"))
    unlock_btn.click().run()
    assert doc_file.read_text(encoding="utf-8") == "hello facevault"
    assert not locked_file.exists()
    assert not any(b.key and b.key.startswith("unlock_0_") for b in at.button)
    assert any("no locked files yet" in m.value.lower() for m in at.markdown)
    st.cache_resource.clear()


def test_ui_admin_delete_user_gate_locked_files_and_session_clear(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest
    import streamlit as st
    from storage.db import Database
    from ui import state

    monkeypatch.setenv("FACEVAULT_ADMIN_PIN", "135790")
    app_path = str(Path("ui/app.py").resolve())
    monkeypatch.chdir(tmp_path)
    st.cache_resource.clear()

    doc_file = tmp_path / "keep.txt"
    doc_file.write_text("locked content", encoding="utf-8")
    monkeypatch.setattr(state, "browse_file", lambda *_a, **_kw: str(doc_file))

    at = AppTest.from_file(app_path, default_timeout=15)
    at.run()

    # Enroll alice (active user) and lock a file
    _nav(at, "Register")
    at.text_input(key="reg_user").set_value("alice").run()
    at.button(key="reg_start_btn").click().run()
    _nav(at, "Lock / Unlock")
    at.button(key="lock_btn").click().run()

    # Logs -> All Users requires admin PIN; Delete User is hidden before PIN verification
    _nav(at, "Logs")
    at.radio(key="log_view_mode").set_value("All Users (Admin Access)").run()
    assert not any(b.key == "admin_del_btn" for b in at.button)

    # Verify admin PIN -> Delete User appears, blocked while locked file exists
    at.text_input(key="fv_admin_pin_input").set_value("135790")
    next(b for b in at.button if b.label == "Verify Admin PIN").click().run()
    assert any(b.key == "admin_del_btn" for b in at.button)
    assert any("unlock their files first" in w.value.lower() for w in at.warning)
    assert next(b for b in at.button if b.key == "admin_del_btn").disabled is True

    # Unlock the file, return to Logs -> Delete User requires exact username & clears active session
    _nav(at, "Lock / Unlock")
    unlock_btn = next(b for b in at.button if b.key and b.key.startswith("unlock_0_"))
    unlock_btn.click().run()

    _nav(at, "Logs")
    at.radio(key="log_view_mode").set_value("All Users (Admin Access)").run()
    # Empty confirmation -> shows clear error, does not delete
    at.button(key="admin_del_btn").click().run()
    assert any("confirmation required" in m.value.lower() for m in at.markdown)

    # Wrong confirmation -> shows clear mismatch error, does not delete
    at.text_input(key="admin_del_confirm").set_value("wrong").run()
    at.button(key="admin_del_btn").click().run()
    assert any("does not match" in m.value.lower() for m in at.markdown)

    # Exact username -> deletes on click and refreshes list
    at.text_input(key="admin_del_confirm").set_value("alice").run()
    at.button(key="admin_del_btn").click().run()
    assert not at.exception

    # Active user session was cleared and alice was removed from DB
    assert state.get_active_user() == ""
    db = Database(tmp_path / "data" / "app.db")
    assert db.get_user("alice") is None
    db.close()
    st.cache_resource.clear()


def test_ui_lock_and_unlock_folder_shows_folder_badge_and_restores(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest
    import streamlit as st
    from ui import state

    app_path = str(Path("ui/app.py").resolve())
    monkeypatch.chdir(tmp_path)
    st.cache_resource.clear()

    folder = tmp_path / "NotesDir"
    (folder / "sub").mkdir(parents=True)
    (folder / "sub" / "memo.txt").write_text("folder secret", encoding="utf-8")
    (folder / "empty_sub").mkdir()

    monkeypatch.setattr(state, "browse_folder", lambda *_a, **_kw: str(folder))

    at = AppTest.from_file(app_path, default_timeout=15)
    at.run()
    _nav(at, "Register")
    at.text_input(key="reg_user").set_value("alice").run()
    at.button(key="reg_start_btn").click().run()

    _nav(at, "Lock / Unlock")
    at.button(key="lock_folder_btn").click().run()
    assert not at.exception
    locked_archive = tmp_path / "NotesDir.folder.locked"
    assert locked_archive.is_file()
    assert not folder.exists()
    assert any("FOLDER" in m.value for m in at.markdown)

    # One-click Unlock restores identical folder and removes .folder.locked + entry
    unlock_btn = next(b for b in at.button if b.key and b.key.startswith("unlock_0_"))
    unlock_btn.click().run()
    assert not at.exception
    assert not locked_archive.exists()
    assert (folder / "sub" / "memo.txt").read_text(encoding="utf-8") == "folder secret"
    assert (folder / "empty_sub").is_dir()
    assert not any(b.key and b.key.startswith("unlock_0_") for b in at.button)
    st.cache_resource.clear()
