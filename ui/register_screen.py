"""Create an account: a name, one face scan and a password that the person chooses."""
import html

import streamlit as st

from app.workflow import LONGEST_NAME, NAME_TAKEN
from crypto import backup_password
from ui import camera_stage, state, theme

_TITLES = {
    "new": ("Now choose a password", "Your face is saved. The password opens your files if the camera ever "
                                     "doesn't recognise you."),
    "first": ("Choose a password", "It opens your files if the camera ever doesn't recognise you."),
    "old": ("Choose your own password", "FaceVault made your password before. Now you can choose it yourself. "
                                        "The old one works until you save a new one."),
    "forgot": ("Choose a new password", "Your face was recognised. The old password works until you save the new one."),
    "changed": ("Choose a new password", "The old one works until you save the new one."),
}
_REQUIRED = ("new", "first")       # without it there is no second way to the files
_FIRST = (*_REQUIRED, "forgot")    # nothing else of the app is shown before this is done


def start_scan(username: str) -> None:
    st.session_state.pop("_fv_modal_err", None)
    st.session_state["_fv_use_password"] = False
    st.session_state["_fv_modal"] = {"action": "register", "username": username}
    st.session_state["_fv_modal_run"] = True


def ask_password(username: str, why: str, code: str = "") -> None:
    """Make the next page the one to choose a password. why: a key of _TITLES."""
    for key in ("_fv_suggested", "new_password_1", "new_password_2"):
        st.session_state.pop(key, None)
    st.session_state["_reg_result"] = {"username": username, "why": why, "code": code}
    st.session_state["_fv_nav"] = "Register"


def open_dialog(wf) -> None:
    """Show the face scan if one was started. Call it at the end of a page."""
    modal = st.session_state.get("_fv_modal")
    if not isinstance(modal, dict) or modal.get("action") != "register":
        return
    username = modal["username"]

    def _act():
        _, code = wf.register(username, "TOTP")
        return code

    def _ok(code: str) -> None:
        state.sign_in(wf, username, wf.new_login)
        ask_password(username, "new", code)
        wf.new_login = None

    camera_stage.run_webcam_dialog(
        f"Hello {username}, let's scan your face",
        wf, _act, _ok,
        unchanged="No account was created yet.",
    )


def must_choose() -> bool:
    """True while the password page comes before everything else."""
    return st.session_state.get("_reg_result", {}).get("why") in _FIRST


def start_forgot(username: str) -> None:
    """The face check that has to go well before a forgotten password can be replaced."""
    st.session_state.pop("_fv_modal_err", None)
    st.session_state["_fv_use_password"] = False
    st.session_state["_fv_modal"] = {"action": "forgot", "username": username}
    st.session_state["_fv_modal_run"] = True


def forgot_dialog(wf) -> None:
    """Show that face check if it was started. Call it at the end of every page."""
    modal = st.session_state.get("_fv_modal")
    if not isinstance(modal, dict) or modal.get("action") != "forgot":
        return
    username = modal["username"]

    def _ok(login) -> None:
        inside = state.ensure_valid_active_user(wf) == username
        if not inside:
            state.sign_in(wf, username, login)
            wf.db.log_event("LOGIN", login[0], "face, forgot the password", username=username)
        wf.db.log_event("FORGOT_PASSWORD", login[0], "the face was right", username=username)
        ask_password(username, "forgot")
        st.session_state["_reg_result"]["inside"] = inside

    camera_stage.run_webcam_dialog("Forgot your password? First show that it's you", wf,
                                   lambda: wf.authenticate(username), _ok, unchanged="Your password was not changed.")


def _suggest() -> None:
    st.session_state["_fv_suggested"] = backup_password.suggest()


def _use_suggestion() -> None:
    st.session_state["new_password_1"] = st.session_state["new_password_2"] = st.session_state.get("_fv_suggested", "")


def _leave() -> None:
    for key in ("_reg_result", "_fv_suggested", "new_password_1", "new_password_2"):
        st.session_state.pop(key, None)
    state.navigate_to("Home")


def _render_password(wf, done: dict) -> None:
    user, why = done["username"], done["why"]
    title, sub = _TITLES[why]
    with st.container(key="fv_door"):
        theme.viewfinder(user, done=why == "new")
        st.markdown(f'<div class="fv-door-title">{title}</div><div class="fv-door-sub">{sub}</div>',
                    unsafe_allow_html=True)
        with st.form("fv_new_password", border=False):
            first = st.text_input("Your password (6 characters)", type="password", key="new_password_1",
                                  autocomplete="new-password",
                                  placeholder="Letters, a number and a symbol")
            second = st.text_input("Type it again", type="password", key="new_password_2", autocomplete="new-password")
            saved = st.form_submit_button("Save my password", type="primary", width="stretch", key="save_password")
        if saved:
            wrong = backup_password.problem(first) or ("" if first == second else "The two passwords are not the same.")
            if wrong:
                theme.card_error("This password can't be used", "", wrong)
            else:
                with st.spinner("Saving ..."):
                    wf.set_password(user, state.login(wf), first)
                st.session_state["_fv_just_typed_password"] = True
                st.session_state.pop("_fv_scan", None)      # if a new scan is due, it starts without asking again
                state.flash("ok", "Your password is saved", "Keep it somewhere safe. FaceVault can't show it to you.")
                _leave()
        suggested = st.session_state.get("_fv_suggested")
        if suggested:
            st.markdown(f'<div class="fv-password" aria-label="Suggested password">{html.escape(suggested)}</div>',
                        unsafe_allow_html=True)
            use, other = st.columns(2)
            use.button("Use this one", width="stretch", key="use_suggestion", on_click=_use_suggestion)
            other.button("Show another", width="stretch", key="other_suggestion", on_click=_suggest)
            st.caption("Write it down if you use it. Press Use this one, then Save my password.")
        else:
            st.button("Suggest one for me", type="tertiary", width="stretch", key="suggest_password", on_click=_suggest)
        if why not in _REQUIRED and st.button("Not now", type="tertiary", width="stretch", key="password_later"):
            if why == "forgot" and not done.get("inside"):       # back to the login page, not into the app
                state.sign_out(wf)
            _leave()
        if done["code"]:
            with st.expander("Authenticator app code (only for the project demo)"):
                st.caption("You don't need this to use FaceVault, and it can't unlock files.")
                st.code(done["code"], language=None)


def render(wf) -> None:
    done = st.session_state.get("_reg_result")
    if done and done["username"] == state.ensure_valid_active_user(wf):
        _render_password(wf, done)
        return

    users = state.list_registered_users(wf)
    with st.container(key="fv_door"):
        theme.viewfinder("")
        st.markdown(
            '<div class="fv-door-title">Create your account</div>'
            '<div class="fv-door-sub">You do this only once. Choose a username, then follow two small movements '
            'in front of the camera and choose a password. Your picture is never saved.</div>',
            unsafe_allow_html=True,
        )
        username = st.text_input("Username", placeholder="For example, Priya", key="reg_user", max_chars=LONGEST_NAME,
                                 help="Nobody else can have the same one. Capital and small letters count as the same.").strip()
        if st.button("Scan my face", type="primary", icon=":material/face:", width="stretch",
                     disabled=not username, key="reg_start_btn"):
            if wf.db.name_taken(username):
                wf.log.log_register(None, f"duplicate username: {username}", ok=False, username=username)
                theme.card_error(NAME_TAKEN, "", "If this is your account, go back and log in.")
            else:
                start_scan(username)
        if users and st.button("I already have an account", type="tertiary", width="stretch", key="reg_back"):
            state.navigate_to("Login")

    open_dialog(wf)
