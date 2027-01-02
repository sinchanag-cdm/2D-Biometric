"""Three pages about the account: Face check, Password and People."""
import html
from datetime import datetime

import streamlit as st

from ui import camera_stage, register_screen, scan_screen, state, theme

_CHECKED = ("AUTH_OK", "LOGIN", "UNLOCK_OK", "VIEW_FILE", "REGISTER", "REENROL")


def last_check(wf, user: str):
    """When this person last passed a check, or None."""
    rows = wf.log.query_logs(viewer_user_id=wf.db.get_user(user)["id"], scope="mine", limit=100)
    times = [datetime.strptime(r["time"], "%Y-%m-%d %H:%M:%S") for r in rows
             if r["event"] in _CHECKED and r.get("status") != "Failed"]
    return max(times, default=None)


def _start(action: str) -> None:
    st.session_state.pop("_fv_modal_err", None)
    st.session_state["_fv_modal"] = {"action": action}
    st.session_state["_fv_modal_run"] = True


def _started(action: str) -> bool:
    modal = st.session_state.get("_fv_modal")
    return isinstance(modal, dict) and modal.get("action") == action


# ---------- face check ----------
def start_check() -> None:
    st.session_state["_fv_use_password"] = False          # this one is about the face
    _start("check")


def check_dialog(wf, user: str) -> None:
    """Show the face check if start_check() was called. Call it at the end of a page."""
    if _started("check"):
        camera_stage.run_webcam_dialog(
            "Let's check your face", wf, lambda password=None: wf.authenticate(user, password),
            lambda _login: state.flash("ok", "FaceVault recognised you", "Your face opens your files."),
        )


def render_face(wf) -> None:
    from ui import files_screen

    user = state.ensure_valid_active_user(wf)
    theme.page_header("Face check", "See if FaceVault recognises you. No file is opened or changed.")
    files_screen.show_flash()
    with st.container(key="fv_card_check"):
        text, action = st.columns([3, 2], vertical_alignment="center")
        text.markdown("### Try it now")
        text.caption("The camera asks for two movements, different each time: look left, right, up or down, "
                     "blink, open your mouth wide or smile wide. Other glasses or another hairstyle are fine.")
        if action.button("Check my face", type="primary", width="stretch", key="check_btn"):
            start_check()

    with st.container(key="fv_card_face"):
        text, action = st.columns([3, 2], vertical_alignment="center")
        text.markdown("### Scan again")
        text.caption("Replaces your face scan with a new one. Your locked files and your password keep working.")
        if action.button("Scan my face again", width="stretch", key="rescan_btn"):
            scan_screen.start("again")

    check_dialog(wf, user)


# ---------- password ----------
def render_password(wf) -> None:
    user = state.ensure_valid_active_user(wf)
    theme.page_header("Password", "Opens your files when the camera doesn't recognise you.")
    with st.container(key="fv_card_password"):
        text, action = st.columns([3, 2], vertical_alignment="center")
        own = wf.own_password(user)
        text.markdown("### You chose your own password" if own else "### Your password was made by FaceVault")
        text.caption("FaceVault can't show it to you. If you forgot it or someone saw it, choose a new one."
                     if own else "Choose your own. The one made for you then stops working.")
        if action.button("Choose a new password" if own else "Choose my own password", type="primary", width="stretch", key="new_password"):
            _start("password")
    with st.container(key="fv_card_how"):
        st.markdown("### How to use it")
        st.markdown("- When the camera opens, press **Use my password** below the picture.\n"
                    "- Type the 6 characters. Capital and small letters matter.\n"
                    "- After 5 wrong tries it stops for 5 minutes. Your face still works.")

    if _started("password"):
        camera_stage.run_webcam_dialog(
            "First, show that it's you", wf,
            lambda password=None: wf.authenticate(user, password),
            lambda _login: register_screen.ask_password(user, "changed"),
            unchanged="Your password was not changed.", username=user,
        )


# ---------- people ----------
def render_people(wf) -> None:
    user = state.ensure_valid_active_user(wf)
    theme.page_header("People", "Each person has their own account and sees only their own files.")
    names = [user] + [n for n in state.list_registered_users(wf) if n != user]
    rows = "".join(
        f'<li><span class="fv-person"><span class="fv-initial" aria-hidden="true">{html.escape(n[:1].upper())}</span>'
        f'{html.escape(n)}</span><time>{"Logged in" if n == user else ""}</time></li>' for n in names)
    st.markdown(f'<div class="fv-day"><ul>{rows}</ul></div>', unsafe_allow_html=True)
    with st.container(key="fv_card_people"):
        text, action = st.columns([3, 2], vertical_alignment="center")
        text.markdown("### Someone else uses this laptop?")
        text.caption("They register once with their own face. You will be logged out first.")
        if action.button("Add a person", type="primary", width="stretch", key="add_person"):
            state.sign_out(wf)
            state.navigate_to("Register")
