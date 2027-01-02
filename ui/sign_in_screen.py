"""The first page: choose your name and log in with your face."""
import streamlit as st

from ui import camera_stage, files_screen, register_screen, state, theme


def _open_dialog(wf, username: str) -> None:
    def _act(password=None):
        return *wf.authenticate(username, password), password is not None

    def _ok(result) -> None:
        user_id, key, by_password = result
        state.sign_in(wf, username, (user_id, key), by_password)
        st.session_state["_fv_just_typed_password"] = by_password
        wf.db.log_event("LOGIN", user_id, "password" if by_password else "face", username=username)
        if by_password and wf.learned:
            state.flash("ok", "FaceVault will know you next time", "It remembered how you look today.")
        again = files_screen.lock_leftovers(wf, username, key)
        if again:
            state.flash("ok", f"Locked again: {', '.join(again)}", "You had left this open when FaceVault stopped."
                        if len(again) == 1 else "You had left these open when FaceVault stopped.")
        if not wf.own_password(username):       # an older version made one, or there is none yet
            register_screen.ask_password(username, "old" if wf.has_backup(username) else "first")

    camera_stage.run_webcam_dialog(f"Log in as {username}", wf, _act, _ok, username=username)


def _start(username: str, use_password: bool) -> None:
    st.session_state.pop("_fv_modal_err", None)
    st.session_state["_fv_use_password"] = use_password
    st.session_state["_fv_modal"] = {"action": "login", "username": username}
    st.session_state["_fv_modal_run"] = not use_password


def render(wf) -> None:
    users = state.list_registered_users(wf)
    last = state.get_active_user()

    if st.session_state.pop("_fv_logged_out", False):
        theme.card_info("You were logged out", "FaceVault does that when nobody uses it for 30 minutes.")
    with st.container(key="fv_door"):
        chosen = st.session_state.get("login_user")
        if chosen not in users:
            chosen = last if last in users else users[0]
        theme.viewfinder(chosen)
        st.markdown(
            '<div class="fv-door-title">Welcome back</div>'
            '<div class="fv-door-sub">Your face opens your files. Log in to see them.</div>',
            unsafe_allow_html=True,
        )
        if len(users) > 1:
            chosen = st.selectbox("Who are you?", users, index=users.index(chosen), key="login_user")
        if st.button(f"Log in as {chosen}", type="primary", icon=":material/face:",
                     width="stretch", key="login_btn"):
            _start(chosen, use_password=False)
        if wf.has_backup(chosen) and st.button("Use my password", width="stretch", key="login_password"):
            _start(chosen, use_password=True)
        if wf.has_backup(chosen) and st.button("I forgot my password", width="stretch", type="tertiary", key="login_forgot"):
            register_screen.start_forgot(chosen)
        if st.button("Create a new account", width="stretch", type="tertiary", key="login_new"):
            state.navigate_to("Register")

    modal = st.session_state.get("_fv_modal")
    if isinstance(modal, dict) and modal.get("action") == "login":
        _open_dialog(wf, modal["username"])
