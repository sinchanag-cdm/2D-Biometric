"""The full log of the person who is logged in. The one of all accounts is on the admin page."""
import html
from datetime import datetime, timedelta
from typing import Dict, List, Optional

import streamlit as st

from ui import state, theme

EVENT_META = {
    "REGISTER": ("Enrollment", "Registration", "info", "success"),
    "REGISTER_FAIL": ("Enrollment", "Registration Failed", "err", "failure"),
    "REENROL": ("Enrollment", "Face Re-enrolled", "info", "success"),
    "LOGIN": ("Authentication", "Logged In", "ok", "success"),
    "FORGOT_PASSWORD": ("Authentication", "Forgot Password", "warn", "success"),
    "NEW_LOOK": ("Enrollment", "New Look Learned", "info", "success"),
    "LOGOUT": ("Authentication", "Logged Out", "info", "success"),
    "LEFT_UNLOCKED": ("File Unlock", "Left Unlocked", "warn", "success"),
    "PASSWORD_FAIL": ("Authentication", "Wrong Password", "err", "failure"),
    "VIEW_FILE": ("File Unlock", "File Viewed", "ok", "success"),
    "BACKUP_PASSWORD": ("Enrollment", "New Password", "info", "success"),
    "AUTH_START": ("Authentication", "Auth Started", "info", "success"),
    "AUTH_OK": ("Authentication", "Face Verified", "ok", "success"),
    "AUTH_FAIL": ("Authentication", "Auth Failed", "err", "failure"),
    "FACE_NOT_DETECTED": ("Face Detection", "Face Not Detected", "warn", "failure"),
    "LIVENESS_OK": ("Liveness", "Liveness Passed", "ok", "success"),
    "LIVENESS_FAIL": ("Liveness", "Liveness Failed", "warn", "failure"),
    "LOCK_REQUEST": ("File Lock", "Lock Requested", "info", "success"),
    "LOCK_FILE": ("File Lock", "File Locked", "info", "success"),
    "LOCK_FAIL": ("File Lock", "Lock Failed", "err", "failure"),
    "UNLOCK_REQUEST": ("File Unlock", "Unlock Requested", "info", "success"),
    "UNLOCK_OK": ("File Unlock", "File Unlocked", "ok", "success"),
    "UNLOCK_DENIED": ("File Unlock", "Unlock Denied", "err", "failure"),
    "UNLOCK_FAIL": ("File Unlock", "Unlock Failed", "err", "failure"),
    "LOCKED_OUT": ("Security", "Locked Out", "err", "failure"),
    "OTP_OK": ("OTP Check", "OTP Verified", "ok", "success"),
    "OTP_FAIL": ("OTP Check", "OTP Failed", "err", "failure"),
    "APP_ERROR": ("System", "Application Error", "err", "failure"),
    "ADMIN_ACCESS_OK": ("Admin Access", "Admin Unlocked", "info", "success"),
    "ADMIN_ACCESS_FAIL": ("Admin Access", "Admin Denied", "err", "failure"),
    "USER_DELETED": ("Admin Access", "User Deleted", "warn", "success"),
    "ATTEMPT_OK": ("Vault Attempt", "Attempt OK", "ok", "success"),
    "ATTEMPT_FAIL": ("Vault Attempt", "Attempt Failed", "err", "failure"),
}

DATE_WINDOWS = ("All time", "Today", "Last 7 days", "Last 30 days")


def classify_event(event_code: str) -> Dict[str, str]:
    """Return display category, activity label, CSS tone, and outcome ('success'|'failure')."""
    cat, label, tone, outcome = EVENT_META.get(
        event_code,
        (event_code or "Other", event_code or "Event", "neutral", "success"),
    )
    return {"category": cat, "badge": label, "tone": tone, "outcome": outcome}


def since_timestamp(date_window: str, now: Optional[datetime] = None) -> Optional[float]:
    ref = now or datetime.now()
    if date_window == "Today":
        return ref.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    if date_window == "Last 7 days":
        return (ref - timedelta(days=7)).timestamp()
    if date_window == "Last 30 days":
        return (ref - timedelta(days=30)).timestamp()
    return None


def fetch_logs(wf, limit: int = 300) -> List[Dict]:
    for obj in (wf.log, wf.db):
        for name in ("recent", "get_logs", "list_events", "get_events", "all_events"):
            fn = getattr(obj, name, None)
            if callable(fn):
                try:
                    rows = fn(limit)
                except TypeError:
                    rows = fn()
                return [dict(r) for r in rows]
    raise AttributeError("No log-reading function found.")


def filter_logs(
    rows: List[Dict],
    event_type: str = "All",
    outcome: str = "All",
    date_window: str = "All time",
    username: str = "All",
    search: str = "",
    now: datetime | None = None,
) -> List[Dict]:
    """Filter formatted log rows by activity category, outcome, date window, username, and search."""
    ref = now or datetime.now()
    cutoff = None
    if date_window == "Today":
        cutoff = ref.replace(hour=0, minute=0, second=0, microsecond=0)
    elif date_window == "Last 7 days":
        cutoff = ref - timedelta(days=7)
    elif date_window == "Last 30 days":
        cutoff = ref - timedelta(days=30)

    q = (search or "").strip().lower()
    out = []
    for r in rows:
        meta = classify_event(r.get("event", ""))
        if event_type != "All" and meta["category"] != event_type:
            continue
        row_status = r.get("status") or ("Success" if meta["outcome"] == "success" else "Failed")
        if outcome in ("Success", "Failed / Warning", "Failed"):
            want = "Success" if outcome == "Success" else "Failed"
            if row_status != want:
                continue
        who = r.get("username") or "(system)"
        if username != "All" and who != username:
            continue
        if cutoff is not None and r.get("time"):
            try:
                ts = datetime.strptime(r["time"], "%Y-%m-%d %H:%M:%S")
                if ts < cutoff:
                    continue
            except ValueError:
                pass
        if q:
            uid_str = str(r.get("user_id") or "")
            hay = f"{who} {uid_str} {meta['badge']} {r.get('event', '')} {r.get('detail', '')}".lower()
            if q not in hay:
                continue
        out.append(r)
    return out


def render_table(rows: List[Dict]) -> None:
    table_rows = []
    for r in rows:
        meta = classify_event(r.get("event", ""))
        raw_who = r.get("username") or "(system)"
        uid = r.get("user_id")
        who_label = f"{raw_who} (#{uid})" if uid is not None else raw_who

        row_status = r.get("status") or ("Success" if meta["outcome"] == "success" else "Failed")
        status_badge = theme.badge(
            "✓ Success" if row_status == "Success" else "✕ Failed",
            "ok" if row_status == "Success" else "err",
        )
        activity_badge = theme.badge(meta["badge"], meta["tone"])
        detail = html.escape(r.get("detail") or "—")
        when = html.escape(r.get("time") or "")
        table_rows.append(
            f"<tr>"
            f"<td><b>{html.escape(who_label)}</b></td>"
            f"<td>{activity_badge}</td>"
            f"<td>{when}</td>"
            f"<td>{status_badge}</td>"
            f"<td>{detail}</td>"
            f"</tr>"
        )

    st.markdown(
        '<div class="fv-table-wrap"><table class="fv-table">'
        "<thead><tr><th>Username</th><th>Activity</th><th>Date & Time</th><th>Status</th><th>Details</th></tr></thead>"
        f"<tbody>{''.join(table_rows)}</tbody>"
        "</table></div>",
        unsafe_allow_html=True,
    )


def render(wf) -> None:
    theme.back_to_settings()
    theme.page_header("My full log", "Every recorded event of your account.")

    active = state.ensure_valid_active_user(wf)
    if not active:
        theme.card_info(
            "No active account selected",
            "Log in to see your activity.",
        )
        return

    user_row = wf.db.get_user(active)
    if user_row is None:
        theme.card_info("Account not found", "Create an account first.")
        return

    viewer_uid = user_row["id"]
    summary = wf.log.get_summary(viewer_user_id=viewer_uid, scope="mine")
    theme.metric_row(
        [
            ("Account", f"{active} (#{viewer_uid})", "Only your account"),
            ("My Activities", str(summary["total_activities"]), "Recorded for you"),
            ("Auth Successes", str(summary["auth_success"]), "Verified checks"),
            ("Auth Failures", str(summary["auth_failed"]), "Failed / liveness / denied"),
        ]
    )

    category_options = ["All"] + sorted({v[0] for v in EVENT_META.values()})
    with st.container(border=True):
        c1, c2, c3 = st.columns(3)
        status_pick = c1.selectbox("Status", ["All", "Success", "Failed"], key="log_my_status")
        cat_pick = c2.selectbox("Activity type", category_options, key="log_my_cat")
        date_pick = c3.selectbox("Date range", list(DATE_WINDOWS), key="log_my_date")

        s_col, r_col = st.columns([4, 1])
        search_q = s_col.text_input(
            "Search your activity",
            placeholder="Filter by activity or file name",
            key="log_my_search",
        )
        r_col.markdown("<div style='height:1.65rem'></div>", unsafe_allow_html=True)
        if r_col.button("Refresh", width="stretch", key="log_my_refresh"):
            st.rerun()

    rows = wf.log.query_logs(
        viewer_user_id=viewer_uid,
        scope="mine",
        status=None if status_pick == "All" else status_pick,
        search=search_q,
        since_ts=since_timestamp(date_pick),
        limit=500,
    )
    filtered = filter_logs(rows, event_type=cat_pick)
    if not filtered:
        theme.card_info(
            "No matching activity for this account",
            "Register, authenticate, or lock/unlock a file to see your activity here.",
        )
        return

    st.caption(f"Showing {len(filtered)} record(s) for **{active}**, newest first.")
    render_table(filtered)
