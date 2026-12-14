"""Security audit logs screen with filters, metrics, and accessible status badges."""
import html
from datetime import datetime, timedelta
from typing import Dict, List

import streamlit as st

from ui import theme

_EVENT_META = {
    "REGISTER": ("Enrollment", "✦ Enrolled", "info", "success"),
    "LOCK_FILE": ("File Locked", "Locked File", "info", "success"),
    "UNLOCK_OK": ("File Unlocked", "✓ Unlocked", "ok", "success"),
    "AUTH_OK": ("Face Verified", "✓ Face Verified", "ok", "success"),
    "UNLOCK_FAIL": ("Auth Failed", "✕ Auth Failed", "err", "failure"),
    "LIVENESS_FAIL": ("Liveness Failed", "⚠ Liveness Failed", "warn", "failure"),
    "LOCKED_OUT": ("Locked Out", "⛔ Locked Out", "err", "failure"),
    "OTP_OK": ("OTP Verified", "✓ OTP Verified", "ok", "success"),
    "OTP_FAIL": ("OTP Failed", "✕ OTP Failed", "err", "failure"),
    "ATTEMPT_OK": ("Auth Attempt", "✓ Attempt OK", "ok", "success"),
    "ATTEMPT_FAIL": ("Auth Attempt", "✕ Attempt Failed", "err", "failure"),
}


def classify_event(event_code: str) -> Dict[str, str]:
    """Return display category, badge text, CSS tone, and outcome ('success'|'failure')."""
    cat, badge_text, tone, outcome = _EVENT_META.get(
        event_code,
        (event_code or "Other", event_code or "Event", "neutral", "success"),
    )
    return {"category": cat, "badge": badge_text, "tone": tone, "outcome": outcome}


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
    now: datetime | None = None,
) -> List[Dict]:
    """Filter log rows by event category, outcome, date window, and username."""
    ref = now or datetime.now()
    cutoff = None
    if date_window == "Today":
        cutoff = ref.replace(hour=0, minute=0, second=0, microsecond=0)
    elif date_window == "Last 7 days":
        cutoff = ref - timedelta(days=7)
    elif date_window == "Last 30 days":
        cutoff = ref - timedelta(days=30)

    out = []
    for r in rows:
        meta = classify_event(r.get("event", ""))
        if event_type != "All" and meta["category"] != event_type:
            continue
        if outcome == "Success" and meta["outcome"] != "success":
            continue
        if outcome == "Failed / Warning" and meta["outcome"] != "failure":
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
        out.append(r)
    return out


def render(wf) -> None:
    theme.page_header(
        "Security Logs",
        "Complete audit trail of enrollments, face verifications, file locks, unlocks, and failed checks.",
        badge_text="Audit Trail",
        badge_tone="neutral",
    )

    try:
        rows = fetch_logs(wf)
    except Exception as exc:
        theme.card_error("Could not load audit logs", str(exc))
        return

    if not rows:
        theme.card_info(
            "No events recorded yet",
            "Enroll an identity or lock/unlock a file to start recording activity.",
        )
        return

    ok_n = sum(1 for r in rows if classify_event(r.get("event", ""))["outcome"] == "success")
    fail_n = len(rows) - ok_n
    latest_t = rows[0].get("time", "—")
    theme.metric_row(
        [
            ("Total Events", str(len(rows)), "Recorded in local audit log"),
            ("Successful", str(ok_n), "Verified actions"),
            ("Alerts / Failed", str(fail_n), "Mismatches, liveness, lockouts"),
            ("Latest Event", latest_t.split(" ")[-1] if " " in latest_t else latest_t, latest_t.split(" ")[0] if " " in latest_t else ""),
        ]
    )

    # Filter bar
    categories = ["All"] + sorted({classify_event(r.get("event", ""))["category"] for r in rows})
    users = ["All"] + sorted({(r.get("username") or "(system)") for r in rows})

    with st.container(border=True):
        f1, f2, f3, f4, f5 = st.columns([2, 2, 2, 2, 1])
        ev_filter = f1.selectbox("Event type", categories, key="log_f_type")
        out_filter = f2.selectbox("Outcome", ["All", "Success", "Failed / Warning"], key="log_f_outcome")
        date_filter = f3.selectbox("Date range", ["All time", "Today", "Last 7 days", "Last 30 days"], key="log_f_date")
        user_filter = f4.selectbox("Account", users, key="log_f_user")
        f5.markdown("<div style='height:1.65rem'></div>", unsafe_allow_html=True)
        if f5.button("Refresh", width="stretch", key="log_refresh"):
            st.rerun()

    filtered = filter_logs(
        rows,
        event_type=ev_filter,
        outcome=out_filter,
        date_window=date_filter,
        username=user_filter,
    )

    if not filtered:
        theme.card_info(
            "No matching log entries",
            "Try clearing one of the filters above to see more events.",
        )
        return

    st.caption(f"Showing {len(filtered)} of {len(rows)} recorded events (newest first).")

    table_rows = []
    for r in filtered:
        meta = classify_event(r.get("event", ""))
        badge_html = theme.badge(meta["badge"], meta["tone"])
        who = html.escape(r.get("username") or "(system)")
        detail = html.escape(r.get("detail") or "—")
        when = html.escape(r.get("time") or "")
        table_rows.append(
            f"<tr>"
            f"<td>{when}</td>"
            f"<td><b>{who}</b></td>"
            f"<td>{badge_html}</td>"
            f"<td>{detail}</td>"
            f"</tr>"
        )

    st.markdown(
        '<div class="fv-table-wrap"><table class="fv-table">'
        "<thead><tr><th>Time</th><th>Account</th><th>Status</th><th>Details</th></tr></thead>"
        f"<tbody>{''.join(table_rows)}</tbody>"
        "</table></div>",
        unsafe_allow_html=True,
    )
