"""Settings: how files are handled, and the technical pages."""
import streamlit as st

from ui import state, theme


def _pref_toggle(user: str, name: str, label: str, help_text: str) -> None:
    key = f"pref_{name}"
    st.toggle(label, value=state.prefs(user)[name], key=key,
              on_change=lambda: state.set_pref(user, name, st.session_state[key]))
    st.caption(help_text)


def render(wf) -> None:
    user = state.ensure_valid_active_user(wf)
    theme.page_header("Settings")

    with st.container(key="fv_card_files"):
        st.markdown("### Files")
        _pref_toggle(user, "delete_original", "Remove the original when I lock a file",
                     "Keep this on. If it is off, an unprotected copy stays in the folder.")
        _pref_toggle(user, "in_page", "Open files in a pop-up on this page",
                     "Pictures, PDFs, videos, sound, text, Word, Excel and PowerPoint. To change a file, press Open in its "
                     "usual program in the pop-up. If this is off, every file opens in its program directly.")
        _pref_toggle(user, "one_movement", "Ask for only one movement when I open a file",
                     "Faster. A photo is still refused, but a video of you gets through more easily. "
                     "Logging in always asks for two.")
        _pref_toggle(user, "auto_lock", "Lock a file again when I close it",
                     "Keep this on. If it is off, a file you unlock goes back to its folder and stays unlocked "
                     "until you press Lock again.")

    with st.expander("For administrators and project demos"):
        st.caption("You don't need these for everyday use.")
        a, b, c = st.columns(3)
        if c.button("Admin page", width="stretch", key="open_admin"):
            state.navigate_to("Admin")
        if a.button("My full log", width="stretch", key="open_log"):
            state.navigate_to("Full log")
        if b.button("Key and code check", width="stretch", key="open_keys"):
            state.navigate_to("Key check")
