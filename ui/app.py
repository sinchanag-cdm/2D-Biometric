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
def start_real_warmup() -> bool:
    """Cached background warm-up triggered once when real-face mode starts."""
    from app.face_backend import start_warmup_async

    start_warmup_async()
    return True


@st.cache_resource
def get_workflow(real: bool) -> Workflow:
    path = REAL_DB_PATH if real else DB_PATH
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    if real:
        start_real_warmup()
    backend = build_real_backend() if real else build_backend()
    return Workflow(Database(path), backend)


def main() -> None:
    st.set_page_config(
        page_title="FaceVault — Biometric Access",
        layout="centered",
        initial_sidebar_state="expanded",
    )

    theme.apply("light")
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

    nav_items = [
        ("Home", "home", ":material/home:", home_screen.render),
        ("Register", "register", ":material/person_add:", register_screen.render),
        ("Face Auth", "face_auth", ":material/face:", auth_screen.render),
        ("Lock / Unlock", "lock_unlock", ":material/lock:", lock_screen.render),
        ("Key Generator", "key_generator", ":material/key:", generator_screen.render),
        ("Logs", "logs", ":material/receipt_long:", log_screen.render),
    ]
    pages = {label: fn for label, _, _, fn in nav_items}

    # Support programmatic navigation from quick-action buttons
    pending_nav = st.session_state.pop("_fv_nav_target", None)
    if pending_nav in pages:
        st.session_state["_fv_nav"] = pending_nav

    current = st.session_state.get("_fv_nav", "Home")
    if current not in pages:
        current = "Home"
        st.session_state["_fv_nav"] = current

    nav_box = st.sidebar.container(key="fv_sidebar_nav")
    for label, slug, icon, _ in nav_items:
        is_active = label == current
        btn_key = f"fv_nav_active_{slug}" if is_active else f"fv_nav_{slug}"
        if nav_box.button(label, key=btn_key, icon=icon, width="stretch"):
            if label != current:
                st.session_state["_fv_nav"] = label
                st.rerun()

    choice = st.session_state.get("_fv_nav", "Home")

    st.sidebar.divider()
    st.sidebar.caption("Verification pipeline")
    use_real = st.sidebar.checkbox("Use real face (webcam)", value=os.environ.get("FACEVAULT_REAL_FACE") == "1", key="use_real")
    if not use_real:
        st.sidebar.checkbox("Stub: liveness passes", value=True, key="stub_liveness")
        st.sidebar.checkbox("Stub: face matches", value=True, key="stub_match")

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
