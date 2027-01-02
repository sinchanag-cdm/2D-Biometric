"""The admin page: all accounts, all activity. Separate from every user's login, with its own PIN.

Leaving the page ends the admin access, so the next person at this browser is not an admin."""
import html
import json
import secrets
from datetime import datetime
from pathlib import Path

import streamlit as st

from app.admin import LOCK_EVENTS, MANY, AdminView, suspicious
from storage.logs import AdminAccessError, AdminConfigError, get_configured_admin_pin
from ui import log_screen, state, theme

RESULTS = Path(__file__).resolve().parent.parent / "eval" / "results" / "accuracy.json"
_SAFE = ("Face data, passwords, keys and what is inside the files are not shown here, and this page has no way "
         "to read them.")


def _session_id() -> str:
    return st.session_state.setdefault("_fv_client_sid", secrets.token_hex(16))


def close(wf) -> None:
    """Called for every other page too. Does nothing if nobody was an admin in this tab."""
    token = st.session_state.pop("_fv_admin_token", None)
    if token:
        wf.log.revoke_admin_token(token, session_id=_session_id())


def _leave(wf) -> None:
    close(wf)
    state.navigate_to("Home")


def _gate(wf) -> None:
    with st.container(key="fv_door"):
        st.markdown('<div class="fv-door-title">Admin page</div><div class="fv-door-sub">This page shows the '
                    'activity of all accounts. It needs the admin PIN.</div>', unsafe_allow_html=True)
        try:
            get_configured_admin_pin()
        except AdminConfigError:
            theme.card_error("There is no admin PIN yet", "Nobody can open this page until there is one.",
                             "Double-click \"Set admin PIN\" in the folder you installed FaceVault from. Then open "
                             "this page again.")
        else:
            with st.form("fv_admin_pin_form", clear_on_submit=True, border=False):
                pin = st.text_input("Admin PIN", type="password", key="fv_admin_pin_input")
                if st.form_submit_button("Open the admin page", type="primary", width="stretch"):
                    try:
                        st.session_state["_fv_admin_token"] = wf.log.verify_admin_pin(pin, session_id=_session_id())
                        st.rerun()
                    except AdminAccessError as exc:
                        theme.card_error("That didn't work", str(exc))
        if st.button("Back", type="tertiary", width="stretch", key="admin_back"):
            _leave(wf)


def _when(ts) -> str:
    return datetime.fromtimestamp(ts).strftime("%d %b %Y, %H:%M") if ts else "Never"


def _table(heads, rows) -> None:
    """Cells are text, or ready-made HTML if they come from theme.badge()."""
    def cell(value):
        return value if str(value).startswith('<span class="fv-badge') else html.escape(str(value))
    body = "".join("<tr>" + "".join(f"<td>{cell(v)}</td>" for v in row) + "</tr>" for row in rows)
    st.markdown('<div class="fv-table-wrap"><table class="fv-table"><thead><tr>'
                + "".join(f"<th>{html.escape(h)}</th>" for h in heads)
                + f"</tr></thead><tbody>{body}</tbody></table></div>", unsafe_allow_html=True)


def _warnings(found) -> None:
    if not found:
        theme.empty("Nothing suspicious", f"{MANY} or more failed tries close together would show up here, and "
                                          "anybody who tries to register a known face.")
        return
    _table(("When", "Account", "What happened", "Details"),
           [(_when(f["ts"]), f["username"] or "(nobody)", theme.badge(f["title"], "err"), f["detail"]) for f in found])


def _overview(view) -> None:
    now = view.overview()
    theme.metric_row([
        ("Registered users", str(now["users"]), "Accounts on this computer"),
        ("Logged in now", str(len({a["user_id"] for a in now["active"]})), "In any browser tab"),
        ("Checks passed", str(now["auth_ok"]), "Face or password"),
        ("Checks failed", str(now["auth_failed"]), "Face, movements or password"),
    ])
    theme.metric_row([
        ("Files locked", str(now["locked"]), "Since the start"),
        ("Files opened", str(now["unlocked"]), "Since the start"),
        ("Open right now", str(now["open"]), "Lock themselves when closed"),
        ("Warnings", str(len(now["suspicious"])), "In the last 30 days"),
    ])
    st.markdown("### Warnings")
    _warnings(now["suspicious"][:5])
    st.markdown("### Latest activity")
    log_screen.render_table(view.rows(limit=12))
    st.caption(_SAFE)


def _users(wf, view) -> None:
    people = view.users()
    st.markdown("### Accounts")
    if people:
        _table(("Account", "Now", "Created", "Last login", "Failed checks", "Locked files"),
               [(f'{u["username"]} (#{u["id"]})', theme.badge("Logged in" if u["online"] else "Logged out",
                                                             "ok" if u["online"] else "neutral"),
                 _when(u["created_at"]), _when(u["last_login"]), u["failed"],
                 f'{u["files"]}' + (f' ({u["open"]} open now)' if u["open"] else "")) for u in people])
    else:
        theme.empty("No accounts yet")
    st.markdown("### Registration history")
    history = view.registrations()
    if history:
        log_screen.render_table(history[:200])
    else:
        theme.empty("Nothing here yet")
    _delete_user(wf, view, people)


def _activity(view) -> None:
    people = view.users()
    kinds = {"Everything": None, "Checks and logins": ("Authentication", "Liveness", "Face Detection", "Security"),
             "Locking and opening files": ("File Lock", "File Unlock"), "Registration": ("Enrollment",),
             "Admin page": ("Admin Access",), "Errors": ("System",)}
    with st.container(border=True):
        a, b, c, d = st.columns(4)
        who = a.selectbox("Account", ["All accounts"] + [f'{u["username"]} (#{u["id"]})' for u in people],
                          key="admin_who")
        kind = b.selectbox("Kind", list(kinds), key="admin_kind")
        status = c.selectbox("Result", ["All", "Success", "Failed"], key="admin_status")
        period = d.selectbox("Period", list(log_screen.DATE_WINDOWS), key="admin_period")
        words = st.text_input("Search", placeholder="A name or a file", key="admin_search")
    uid = next((u["id"] for u in people if who == f'{u["username"]} (#{u["id"]})'), None)
    rows = view.rows(filter_user_id=uid, status=None if status == "All" else status, search=words,
                     since_ts=log_screen.since_timestamp(period), limit=5000)
    if kinds[kind]:
        rows = [r for r in rows if log_screen.classify_event(r["event"])["category"] in kinds[kind]]
    if not rows:
        theme.empty("Nothing found", "Choose something else above.")
        return
    files = sum(r["event"] in LOCK_EVENTS for r in rows)
    st.caption(f"{len(rows)} entries, {files} of them a file that was locked or opened. Newest first"
               + (", the first 300 are shown." if len(rows) > 300 else "."))
    log_screen.render_table(rows[:300])


def _percent(x: float) -> str:
    return f"{100 * x:.1f}%" if x == 0 or x >= 0.001 else f"{100 * x:.3f}%"


def _accuracy(view) -> None:
    st.markdown("### On this computer")
    names = {"check": "Login", "open": "Opening a file, one movement", "register": "Registration"}
    times = view.times()
    if times:
        _table(("Check", "How many", "From start to result", "Of that, comparing the face"),
               [(names[k], n, f"{whole:.1f} s", f"{compare:.2f} s") for k, (n, whole, compare) in times.items()])
        st.caption("Typical times. Most of a check is the movements in front of the camera.")
    else:
        theme.empty("No face checks yet", "How long they take will show up here.")

    st.markdown("### Test with public photos")
    try:
        data = json.loads(RESULTS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        theme.empty("No results", "Run eval/run_face_trials.py to make them.")
        return
    new, old = data["models"]["arcface"], data["models"]["facenet"]
    theme.metric_row([
        ("Accuracy", _percent(new["accuracy"]), f'Earlier model: {_percent(old["accuracy"])}'),
        ("FAR", _percent(new["far"]), f'Strangers accepted. Earlier: {_percent(old["far"])}'),
        ("FRR", _percent(new["frr"]), f'Right person refused. Earlier: {_percent(old["frr"])}'),
        ("EER", _percent(new["eer"]), f'Where both are equal. Earlier: {_percent(old["eer"])}'),
    ])
    _table(("Light", "Right person accepted", "Earlier model", "Strangers accepted"),
           [(name.capitalize() if name[:5] != "white" else "White LED", _percent(1 - r["arcface"]["frr"]),
             _percent(1 - r["facenet"]["frr"]), _percent(r["arcface"]["far"])) for name, r in data["light"].items()])
    _table(("Appearance", "People", "Right person accepted", "Strangers accepted"),
           [(name.capitalize(), r["people"], _percent(1 - r["frr"]), _percent(r["far"]))
            for name, r in data["appearance"].items()])
    st.caption(f'{new["tries"]:,} tries of the right person and {new["stranger_tries"]:,} of strangers, one picture '
               "each. The light and the glasses are simulated, so your webcam can do better or worse.")


def _delete_user(wf, view, people) -> None:
    done = st.session_state.pop("_fv_del_flash", None)
    if done:
        theme.card_success("Account deleted", done)
    if not people:
        return
    with st.expander("Delete an account"):
        st.caption("This removes the account, its face data and its password. The log stays. It can't be undone.")
        target = st.selectbox("Account", [u["username"] for u in people], key="admin_del_user_pick")
        files = next(u["files"] for u in people if u["username"] == target)
        if files:
            st.warning(f"{target} still has {files} locked file(s). Nobody could open them afterwards, so they have "
                       "to be unlocked first.")
        typed = st.text_input(f"Type {target} to confirm", key="admin_del_confirm", disabled=files > 0).strip()
        if st.button("Delete this account", type="primary", key="admin_del_btn", disabled=files > 0):
            if typed != target:
                theme.card_error("The name doesn't match", f"Type {target} exactly as it is written here.")
                return
            try:
                view.delete_user(target, typed)
            except AdminAccessError:
                raise
            except Exception as exc:
                theme.card_error("The account was not deleted", str(exc))
                return
            st.session_state.pop("admin_del_confirm", None)
            st.session_state["_fv_del_flash"] = f"{target} and the face data of this account are gone."
            st.rerun()


def render(wf) -> None:
    token = st.session_state.get("_fv_admin_token")
    if not wf.log.is_admin_token_valid(token, session_id=_session_id()):
        st.session_state.pop("_fv_admin_token", None)
        _gate(wf)
        return
    view = AdminView(wf, token, _session_id())
    theme.page_header("Admin page", "All accounts on this computer.")
    a, b, _ = st.columns([1, 1, 2])
    if a.button("Close admin page", icon=":material/logout:", width="stretch", key="admin_exit"):
        _leave(wf)
    b.button("Refresh", icon=":material/refresh:", width="stretch", key="admin_refresh")
    try:
        pages = st.tabs(["Overview", "Accounts", "Activity", "Warnings", "Accuracy"])
        with pages[0]:
            _overview(view)
        with pages[1]:
            _users(wf, view)
        with pages[2]:
            _activity(view)
        with pages[3]:
            _warnings(suspicious(view.rows(limit=100_000))[:200])
        with pages[4]:
            _accuracy(view)
    except AdminAccessError:                       # 30 minutes without using the page
        close(wf)
        st.rerun()
