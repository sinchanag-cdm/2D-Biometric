"""What happened in your account, in plain sentences."""
import html
from datetime import date, datetime, timedelta

import streamlit as st

from ui import state, theme

# Events that only repeat another line (a request, each step of one face check) are left out here.
# The full security log in Settings has them all.
_SENTENCES = {
    "LOGIN": "You logged in",
    "FORGOT_PASSWORD": "You showed your face to replace a forgotten password",
    "NEW_LOOK": "FaceVault learned how you look now",
    "LOGOUT": "You were logged out",
    "LEFT_UNLOCKED": "You left {name} unlocked",
    "REGISTER": "You created your account",
    "REENROL": "You scanned your face again",
    "LOCK_FILE": "You locked {name}",
    "UNLOCK_OK": "You unlocked {name}",
    "VIEW_FILE": "You looked at {name}",
    "FACE_NOT_DETECTED": "The camera couldn't see a face",
    "LOCK_FAIL": "A face check failed, so a file was not locked",
    "UNLOCK_FAIL": "A face check failed",
    "PASSWORD_FAIL": "A wrong password was typed",
    "BACKUP_PASSWORD": "You chose a new password",
    "LOCKED_OUT": "Too many failed tries, so face checks were paused",
}


def describe(row: dict) -> str:
    """One log row as a sentence, or "" when this page doesn't show it."""
    event, detail = row.get("event", ""), row.get("detail") or ""
    if event == "REENROL" and row.get("status") == "Failed":
        return "A new face scan was not saved"
    if event == "LOCK_FILE":                       # "plan.txt.locked (changes saved)"
        detail = detail.removesuffix(" (changes saved)").removesuffix(" (no changes)")
    name = detail.removesuffix(".locked").removesuffix(".folder")
    return _SENTENCES.get(event, "").format(name=name)


def clock(when: datetime) -> str:
    return f"{when:%I:%M %p}".lstrip("0")


def _day(day: date) -> str:
    today = date.today()
    if day == today:
        return "Today"
    if day == today - timedelta(days=1):
        return "Yesterday"
    return f"{day.day} {day:%B %Y}"


def render(wf) -> None:
    theme.page_header("Activity", "If you see a failed check that wasn't you, someone may have tried to get in.")
    row = wf.db.get_user(state.ensure_valid_active_user(wf))
    problems = st.toggle("Only show failed checks", key="activity_problems")
    rows = wf.log.query_logs(viewer_user_id=row["id"], scope="mine",
                             status="Failed" if problems else None, limit=300)

    days: dict = {}
    for r in rows:
        text = describe(r)
        if text:
            when = datetime.strptime(r["time"], "%Y-%m-%d %H:%M:%S")
            days.setdefault(when.date(), []).append((when, text, r.get("status") == "Failed"))
    if not days:
        with st.container(key="fv_panel"):
            theme.empty("No failed checks" if problems else "Nothing here yet",
                        "" if problems else "What you lock and unlock will show up here.")
        return
    for day, lines in days.items():
        items = "".join(
            f'<li class="{"is-bad" if bad else ""}"><span>{html.escape(text)}</span>'
            f'<time>{clock(when)}</time></li>' for when, text, bad in lines
        )
        st.markdown(f'<div class="fv-day"><h2>{_day(day)}</h2><ul>{items}</ul></div>', unsafe_allow_html=True)
