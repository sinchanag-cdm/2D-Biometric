"""A new face scan for an account that exists already: the key, the files and the password stay.

It always needs the password. Otherwise somebody who finds the laptop logged in could
register their own face for this account."""
import streamlit as st

from ui import camera_stage, register_screen, state, theme

_TEXTS = {
    "upgrade": ("One new face scan, please",
                "FaceVault now uses a stronger face check that is much better at telling people apart. It needs "
                "one new scan of your face. Your locked files and your password stay as they are."),
    "again": ("Scan your face again", "The new scan replaces the old one. Your locked files and your password stay."),
}


def start(why: str, login=None) -> None:
    """why: a key of _TEXTS. login: (user_id, key) if the password was typed just now."""
    st.session_state["_fv_scan"] = {"why": why, "login": login}
    st.session_state.pop("_fv_modal_err", None)
    state.navigate_to("Scan")


def must_scan(wf, user: str) -> bool:
    """True right after login for an account that still has a scan of the old face model."""
    if st.session_state.get("_fv_scan_later") or not wf.needs_new_scan(user):
        return False
    if "_fv_scan" not in st.session_state:
        typed = st.session_state.pop("_fv_just_typed_password", False)
        st.session_state["_fv_scan"] = {"why": "upgrade", "login": state.login(wf) if typed else None}
    return True


def _leave(later: bool = False) -> None:
    st.session_state.pop("_fv_scan", None)
    st.session_state["_fv_scan_later"] = later


def _scan_now() -> None:
    st.session_state.pop("_fv_modal_err", None)
    st.session_state["_fv_use_password"] = False
    st.session_state["_fv_modal"] = {"action": "scan"}
    st.session_state["_fv_modal_run"] = True


def render(wf) -> None:
    user, scan = state.ensure_valid_active_user(wf), st.session_state["_fv_scan"]
    title, sub = _TEXTS[scan["why"]]
    with st.container(key="fv_door"):
        theme.viewfinder(user)
        st.markdown(f'<div class="fv-door-title">{title}</div><div class="fv-door-sub">{sub}</div>',
                    unsafe_allow_html=True)
        if scan["login"] is None:
            with st.form("fv_scan_form", border=False):
                password = st.text_input("Your password", type="password", key="fv_scan_password",
                                         help="The 6 characters you chose for FaceVault.")
                sent = st.form_submit_button("Continue to the camera", type="primary", width="stretch",
                                             key="fv_scan_go")
            if sent and password.strip():
                try:
                    with st.spinner("Checking ..."):
                        scan["login"] = wf.authenticate(user, password)
                except Exception as exc:
                    headline, tip = state.friendly_error(str(exc))
                    theme.card_error(headline, "", tip)
                else:
                    _scan_now()
                    st.rerun()
            if st.button("I forgot my password", type="tertiary", width="stretch", key="fv_scan_forgot"):
                _leave()                           # after the new password it comes back here by itself
                register_screen.start_forgot(user)
                state.navigate_to("Home")
        elif st.button("Scan my face", type="primary", icon=":material/face:", width="stretch", key="fv_scan_start"):
            _scan_now()
        if st.button("Not now", type="tertiary", width="stretch", key="fv_scan_later"):
            _leave(later=scan["why"] == "upgrade")
            state.navigate_to("Home" if scan["why"] == "upgrade" else "Face check")

    modal = st.session_state.get("_fv_modal")
    if isinstance(modal, dict) and modal.get("action") == "scan" and scan["login"]:
        def _ok(_nothing) -> None:
            _leave()
            st.session_state["_fv_nav"] = "Face check"
            state.flash("ok", "Your new face scan is saved",
                        "Press Check my face to try it.")
        camera_stage.run_webcam_dialog(title, wf, lambda: wf.scan_again(user, scan["login"]),
                                       _ok, unchanged="Your earlier face scan still works.")
