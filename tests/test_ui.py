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


def test_streamlit_app_end_to_end_stub(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest

    app_path = str(Path("ui/app.py").resolve())
    monkeypatch.chdir(tmp_path)

    import ui.app as ui_app
    ui_app.get_workflow.clear()

    at = AppTest.from_file(app_path, default_timeout=15)
    at.run()
    assert not at.exception

    # Navigate to Register and enroll 'alice'
    at.sidebar.radio[0].set_value("Register").run()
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
    at.sidebar.radio[0].set_value("Face Auth").run()
    assert not at.exception
    at.button(key="auth_start_btn").click().run()
    assert not at.exception

    # Simulate liveness failure -> friendly error + Try Again button appears
    at.sidebar.checkbox(key="stub_liveness").set_value(False).run()
    at.button(key="auth_start_btn").click().run()
    assert not at.exception
    assert any(b.key == "auth_retry_btn" for b in at.button)

    # Restore stub liveness, lock & one-click unlock a file via Lock / Unlock screen
    at.sidebar.checkbox(key="stub_liveness").set_value(True).run()
    sample = tmp_path / "secret_note.txt"
    sample.write_bytes(b"biometric-vault-payload")

    at.sidebar.radio[0].set_value("Lock / Unlock").run()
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

    # Visit Key Generator, Logs, and Home + toggle Light theme
    for page in ("Key Generator", "Logs", "Home"):
        at.sidebar.radio[0].set_value(page).run()
        assert not at.exception

    at.sidebar.button_group[0].set_value("Light").run()
    assert not at.exception

    ui_app.get_workflow.clear()
