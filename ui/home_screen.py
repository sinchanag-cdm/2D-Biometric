"""Home: who you are, how things stand, the three things you can do, and the newest files."""
import html
from datetime import date, datetime

import streamlit as st

from ui import account_screens, activity_screen, files_screen, state, theme

NEWEST = 3


def _when(moment: datetime | None) -> str:
    if moment is None:
        return "Not yet"
    day = "Today" if moment.date() == date.today() else f"{moment.day} {moment:%b}"
    return f"{day}, {activity_screen.clock(moment)}"


def _sentence(locked: int, opened: int) -> str:
    if opened:
        return f"{opened} {'file is' if opened == 1 else 'files are'} open. Lock what you have finished with."
    if locked:
        return "Your files are locked. Look at the camera to open one."
    return "Lock your first file below. Only you can open it again."


def render(wf) -> None:
    user = state.ensure_valid_active_user(wf)
    locked, opened = state.file_lists(wf, user)
    drawn = files_screen.signature(wf, user)

    with st.container(key="fv_hero"):
        text, action = st.columns([4, 1.3], vertical_alignment="center")
        text.markdown(
            f'<div class="fv-hero">'
            f'<h1>Welcome back, {html.escape(user)}</h1><p>{_sentence(len(locked), len(opened))}</p></div>',
            unsafe_allow_html=True)
        if action.button("Check my face", type="primary", icon=":material/familiar_face_and_zone:",
                         width="stretch", key="check_btn"):
            account_screens.start_check()
    files_screen.show_flash()

    stats = (("Locked files", len(locked)), ("Open right now", len(opened)),
             ("Last face check", _when(account_screens.last_check(wf, user))),
             ("Password", "Ready" if wf.own_password(user) else "Choose your own"))
    st.markdown('<div class="fv-stats">' + "".join(
        f"<div><span>{name}</span><b>{value}</b></div>" for name, value in stats) + "</div>", unsafe_allow_html=True)

    files_screen.render_actions(wf, user, state.SPACES[0])

    with st.container(key="fv_panel"):
        with st.container(key="fv_recent_head"):
            left, right = st.columns([6, 1.2], vertical_alignment="center")
            left.markdown("## Recent files")
            if len(locked) > NEWEST and right.button(f"See all {len(locked)}", type="tertiary", width="stretch", key="see_all"):
                state.navigate_to("Lock and unlock")
        for idx, entry in enumerate(opened):
            files_screen.render_open_row(wf, user, entry, idx)
        for idx, entry in enumerate(locked[:NEWEST]):
            files_screen.render_locked_row(user, entry, idx)
        if not locked and not opened:
            theme.empty("No files locked yet", "Press Lock a file and choose any document, photo or video.")

    account_screens.check_dialog(wf, user)
    files_screen.finish(wf, user, opened, drawn)
