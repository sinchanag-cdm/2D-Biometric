"""FaceVault main Streamlit entry point.

Run from the project root:
    python -m streamlit run ui/app.py
"""
import hashlib
import os
import sys
from pathlib import Path

# Make `app`, `storage`, `crypto`, `otp`, `face`, `liveness` importable when run via streamlit
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import streamlit as st

from app.workflow import FaceBackend, Workflow
from storage.db import Database
from ui import camera_stage, state, theme

DB_PATH = "data/app.db"            # stub mode
REAL_DB_PATH = "data/app_face.db"  # real-face mode (separate so modes never mix)


def build_backend() -> FaceBackend:
    """Stub backend: simulated face pipeline controlled by sidebar toggles."""

    def get_embedding():
        return [0.1] * 128

    def liveness_check():
        return st.session_state.get("stub_liveness", True)

    def enroll_key(embedding):
        salt = os.urandom(16)
        key = hashlib.sha256(salt + str(embedding).encode()).digest()
        return key, b"stub-helper", salt

    def reproduce_key(embedding, helper_data, salt):
        if not st.session_state.get("stub_match", True):
            return None
        return hashlib.sha256(salt + str(embedding).encode()).digest()

    return FaceBackend(get_embedding, liveness_check, enroll_key, reproduce_key)


def build_real_backend() -> FaceBackend:
    """Real backend: webcam + liveness challenge + FaceNet + fuzzy extractor."""
    from app.face_backend import CameraSession, make_backend  # lazy so stub mode stays light

    return make_backend(CameraSession(on_frame=camera_stage.on_camera_frame, timeout=25.0))


@st.cache_resource
def get_workflow(real: bool) -> Workflow:
    path = REAL_DB_PATH if real else DB_PATH
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    backend = build_real_backend() if real else build_backend()
    return Workflow(Database(path), backend)


def main() -> None:
    st.set_page_config(
        page_title="FaceVault — Biometric Access",
        layout="centered",
        initial_sidebar_state="expanded",
    )

    # Apply chosen theme before rendering any elements
    if "_fv_theme" not in st.session_state:
        st.session_state["_fv_theme"] = "dark"
    theme.apply(st.session_state["_fv_theme"])
    theme.sidebar_brand()

    # Imported lazily so each screen stays a thin module
    from ui import (
        auth_screen,
        generator_screen,
        home_screen,
        lock_screen,
        log_screen,
        register_screen,
    )

    pages = {
        "Home": home_screen.render,
        "Register": register_screen.render,
        "Face Auth": auth_screen.render,
        "Lock / Unlock": lock_screen.render,
        "Key Generator": generator_screen.render,
        "Logs": log_screen.render,
    }

    # Support programmatic navigation from quick-action buttons
    pending_nav = st.session_state.pop("_fv_nav_target", None)
    if pending_nav in pages:
        st.session_state["_fv_nav"] = pending_nav

    choice = st.sidebar.radio("Navigation", list(pages), key="_fv_nav")

    st.sidebar.divider()
    st.sidebar.caption("Verification pipeline")
    use_real = st.sidebar.checkbox("Use real face (webcam)", value=False, key="use_real")
    if not use_real:
        st.sidebar.checkbox("Stub: liveness passes", value=True, key="stub_liveness")
        st.sidebar.checkbox("Stub: face matches", value=True, key="stub_match")

    st.sidebar.divider()
    theme_choice = st.sidebar.segmented_control(
        "Appearance",
        options=["Dark", "Light"],
        default="Dark" if st.session_state["_fv_theme"] == "dark" else "Light",
        key="_fv_theme_ctrl",
    )
    if theme_choice:
        desired = theme_choice.lower()
        if desired != st.session_state["_fv_theme"]:
            st.session_state["_fv_theme"] = desired
            st.rerun()

    try:
        wf = get_workflow(use_real)
    except Exception as exc:
        theme.card_error(
            "Could not start the real webcam backend",
            str(exc),
            "Falling back to Demo Stub mode. Check that your webcam and face dependencies are available.",
        )
        st.session_state["use_real"] = False
        wf = get_workflow(False)

    # Active account pill in sidebar
    active = state.ensure_valid_active_user(wf)
    st.sidebar.divider()
    if active:
        st.sidebar.markdown(
            f"**Active account:** `{active}`  \n"
            f"{theme.badge('Real Webcam' if use_real else 'Demo Stub', 'info')}",
            unsafe_allow_html=True,
        )
    else:
        st.sidebar.caption("No active account selected yet.")

    pages[choice](wf)


if __name__ == "__main__":
    main()
