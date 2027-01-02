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

from app.auto_lock import AutoLock
from app.sessions import IDLE_MINUTES, Sessions
from app.workflow import FaceBackend, Workflow
from crypto import keys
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

    def _face(embedding, salt):
        return hashlib.sha256(salt + str(embedding).encode()).digest()

    def store_face(key, embedding):
        salt = os.urandom(16)
        return b"demo:" + keys.wrap_key(_face(embedding, salt), key, "demo"), salt

    def enroll_key(embedding):
        key = keys.new_key()
        return key, *store_face(key, embedding)

    def reproduce_key(embedding, helper_data, salt):
        if not st.session_state.get("stub_match", True):
            return None
        face = _face(embedding, salt)
        return keys.unwrap_key(face, helper_data[5:], "demo") if helper_data.startswith(b"demo:") else face

    return FaceBackend(get_embedding, liveness_check, enroll_key, reproduce_key, store_face=store_face,
                       add_look=lambda key, embedding, helper: helper)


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
    wf = Workflow(Database(path), backend)
    wf.auto = AutoLock()
    wf.sessions = Sessions(on_expired=lambda name, uid: wf.db.log_event(
        "LOGOUT", uid if wf.db.get_user(name) else None, f"not used for {IDLE_MINUTES} minutes", username=name))
    # What was still open when FaceVault stopped is locked now, before anybody logs in.
    wf.items.folder = wf.items.folder.with_name(wf.items.folder.name + ("" if real else "_demo"))
    wf.items.claim(wait=5)
    wf.items.recover(wf.auto)
    wf.items._guard = real
    return wf


NAV = (("Home", ":material/home:"), ("Lock and unlock", ":material/lock:"),
       ("Face check", ":material/familiar_face_and_zone:"), ("Password", ":material/key:"),
       ("People", ":material/group:"), ("Activity", ":material/history:"), ("Settings", ":material/settings:"))
UNDER_SETTINGS = ("Full log", "Key check")


def _demo_switches() -> bool:
    """Only when FaceVault was started without the webcam setting (tests, a quick look at the screens)."""
    with st.sidebar.container(key="fv_demo"):
        st.caption("Demo mode: any face is accepted. Don't lock real files.")
        use_real = st.checkbox("Use the webcam", key="use_real")
        if not use_real:
            st.checkbox("Movements pass", value=True, key="stub_liveness")
            st.checkbox("Face matches", value=True, key="stub_match")
    return use_real


def _sidebar(wf, user: str, current: str) -> None:
    nav_box = st.sidebar.container(key="fv_sidebar_nav")
    for label, icon in NAV:
        active = label == current or (label == "Settings" and current in UNDER_SETTINGS)
        slug = label.lower().replace(" ", "_")
        if nav_box.button(label, key=f"fv_nav_active_{slug}" if active else f"fv_nav_{slug}",
                          icon=icon, width="stretch"):
            state.navigate_to(label)
    with st.sidebar.container(key="fv_me"):
        theme.look_button("look")
        theme.me(user)
        if st.button("Log out", icon=":material/logout:", width="stretch", key="logout_btn"):
            state.sign_out(wf)
            st.rerun()


def main() -> None:
    st.set_page_config(page_title="FaceVault", page_icon=":material/lock:", layout="centered",
                       initial_sidebar_state="expanded")
    theme.apply()

    # Imported lazily so each screen stays a thin module
    from ui import (
        account_screens,
        activity_screen,
        admin_screen,
        files_screen,
        generator_screen,
        home_screen,
        log_screen,
        register_screen,
        scan_screen,
        settings_screen,
        sign_in_screen,
    )

    real_only = os.environ.get("FACEVAULT_REAL_FACE") == "1"
    if real_only:
        st.session_state["use_real"] = True
    theme.sidebar_brand()
    use_real = True if real_only else _demo_switches()

    try:
        wf = get_workflow(use_real)
    except Exception as exc:
        # Never fall back to demo mode here: it accepts any face.
        theme.card_error("FaceVault couldn't start the face check", str(exc),
                         "Run Install FaceVault again. Your account and locked files stay.")
        st.stop()

    target = st.session_state.pop("_fv_nav_target", None)
    if target:
        st.session_state["_fv_nav"] = target
    current = st.session_state.get("_fv_nav", "Home")
    user = state.ensure_valid_active_user(wf)
    wf.sessions.touch(st.session_state.get("_fv_ticket"))

    if current == "Admin":                  # its own page with its own PIN, with or without a login
        if real_only:
            theme.hide_sidebar()
        admin_screen.render(wf)
        return
    admin_screen.close(wf)

    if not user:
        if real_only:
            theme.hide_sidebar()
        if current == "Register" or not state.list_registered_users(wf):
            register_screen.render(wf)
        else:
            sign_in_screen.render(wf)
        if st.button("Admin", icon=":material/admin_panel_settings:", type="tertiary", width="stretch", key="open_admin_door"):
            state.navigate_to("Admin")
        theme.look_button("look_door")
        register_screen.forgot_dialog(wf)
        return

    pages = {
        "Home": home_screen.render,
        "Lock and unlock": files_screen.render,
        "Face check": account_screens.render_face,
        "Password": account_screens.render_password,
        "People": account_screens.render_people,
        "Activity": activity_screen.render,
        "Settings": settings_screen.render,
        "Register": register_screen.render,      # the "all set" page after a scan
        "Full log": log_screen.render,
        "Key check": generator_screen.render,
        "Scan": scan_screen.render,
    }
    if current not in pages or (current == "Register" and "_reg_result" not in st.session_state):
        current = "Home"
    if register_screen.must_choose():
        current = "Register"
        if real_only:
            theme.hide_sidebar()
    elif "_reg_result" not in st.session_state and scan_screen.must_scan(wf, user):
        current = "Scan"
        if real_only:
            theme.hide_sidebar()
    elif current == "Scan" and "_fv_scan" not in st.session_state:
        current = "Face check"
    _sidebar(wf, user, current)
    pages[current](wf)
    register_screen.forgot_dialog(wf)


if __name__ == "__main__":
    main()
