"""Security audit logs screen with My Activity (default) and backend-gated All Users modes."""
import html
import secrets
import time
from datetime import datetime, timedelta
from typing import Dict, List, Optional

import streamlit as st

from storage.logs import AdminAccessError, AdminConfigError, get_configured_admin_pin
from ui import state, theme

_EVENT_META = {
    "REGISTER": ("Enrollment", "Registration", "info", "success"),
    "REGISTER_FAIL": ("Enrollment", "Registration Failed", "err", "failure"),
    "REENROL": ("Enrollment", "Face Re-enrolled", "info", "success"),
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

_DATE_WINDOWS = ("All time", "Today", "Last 7 days", "Last 30 days")


def classify_event(event_code: str) -> Dict[str, str]:
    """Return display category, activity label, CSS tone, and outcome ('success'|'failure')."""
    cat, label, tone, outcome = _EVENT_META.get(
        event_code,
        (event_code or "Other", event_code or "Event", "neutral", "success"),
    )
    return {"category": cat, "badge": label, "tone": tone, "outcome": outcome}


def _since_timestamp(date_window: str, now: Optional[datetime] = None) -> Optional[float]:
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


def _session_id() -> str:
    sid = st.session_state.get("_fv_client_sid")
    if not sid:
        sid = secrets.token_hex(16)
        st.session_state["_fv_client_sid"] = sid
    return sid


def _render_admin_gate(wf, session_id: str) -> Optional[str]:
    """Render backend-verified Admin PIN gate when All Users mode is not yet unlocked."""
    try:
        get_configured_admin_pin()
    except AdminConfigError as exc:
        theme.card_error(
            "Administrator PIN is not configured",
            str(exc),
            "Create a local .env file in the project root with FACEVAULT_ADMIN_PIN=your_pin (never commit .env), then restart the app.",
        )
        return None

    with st.container(border=True):
        st.markdown("#### Admin Access Required")
        st.caption(
            "Enter the administrator PIN configured in FACEVAULT_ADMIN_PIN to view activity across all registered users."
        )
        with st.form("fv_admin_pin_form", clear_on_submit=True):
            pin_val = st.text_input("Administrator PIN", type="password", key="fv_admin_pin_input")
            submitted = st.form_submit_button("Verify Admin PIN", type="primary")

        if submitted:
            try:
                token = wf.log.verify_admin_pin(pin_val, session_id=session_id)
                st.session_state["_fv_admin_token"] = token
                st.rerun()
            except AdminAccessError as exc:
                theme.card_error("Administrator verification failed", str(exc))
    return None


def _render_table(rows: List[Dict]) -> None:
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


def _render_admin_delete_user(wf, admin_users: List[Dict], admin_token: str, session_id: str) -> None:
    """Admin-only user deletion panel inside Logs -> All Users."""
    flash_msg = st.session_state.pop("_fv_del_flash", None)
    if flash_msg:
        theme.card_success("User deleted", flash_msg)

    usernames = [u["username"] for u in admin_users]
    if not usernames:
        return

    with st.expander("Delete User (Admin)", expanded=False):
        st.caption(
            "Removes the user's account, face template, and OTP keys. "
            "Audit logs are kept, and a future account with the same username will not see past activity."
        )
        target = st.selectbox("Select user to delete", options=usernames, key="admin_del_user_pick")
        target_row = wf.db.get_user(target)
        locked_count = len(wf.db.list_locked_files(target_row["id"])) if target_row is not None else 0

        if locked_count > 0:
            st.warning(
                f"Cannot delete **{target}**: {locked_count} locked file(s) still exist. "
                "Unlock their files first."
            )

        confirm = st.text_input(
            f"Type '{target}' to confirm deletion",
            key="admin_del_confirm",
            placeholder=target,
            disabled=locked_count > 0,
        ).strip()

        del_clicked = st.button(
            "Delete User",
            type="primary",
            key="admin_del_btn",
            disabled=(locked_count > 0),
        )
        if del_clicked:
            if not confirm:
                theme.card_error(
                    "Confirmation required",
                    f"Type the exact username '{target}' before clicking Delete User.",
                )
                return
            if confirm != target:
                theme.card_error(
                    "Username confirmation does not match",
                    f"You typed '{confirm}'. Type '{target}' exactly to confirm deletion.",
                )
                return
            try:
                wf.admin_delete_user(
                    target,
                    confirm_username=confirm,
                    admin_token=admin_token,
                    session_id=session_id,
                )
            except AdminAccessError as exc:
                st.session_state.pop("_fv_admin_token", None)
                theme.card_error("Admin session expired or unauthorized", str(exc))
                return
            except Exception as exc:
                theme.card_error("Could not delete user", str(exc))
                return

            if state.get_active_user() == target:
                state.set_active_user("")
                for k in ("_reg_result", "_auth_result", "_keygen_demo", "_lock_last_err", "_fv_modal", "_fv_modal_err"):
                    st.session_state.pop(k, None)
            st.session_state.pop("admin_del_confirm", None)
            st.session_state["_fv_del_flash"] = f"Account '{target}' and its biometric data were removed."
            st.rerun()


def render(wf) -> None:
    mode_label = "Real Webcam" if state.is_real_mode() else "Demo Stub"
    theme.page_header(
        "Security Logs",
        "View your own account activity, or unlock Admin Access to audit all registered users.",
        badge_text=mode_label,
        badge_tone="info",
    )

    view_mode = st.radio(
        "Log scope",
        options=["My Activity", "All Users (Admin Access)"],
        horizontal=True,
        key="log_view_mode",
    )
    want_all = view_mode.startswith("All Users")

    session_id = _session_id()
    admin_token = st.session_state.get("_fv_admin_token")
    if want_all:
        if not wf.log.is_admin_token_valid(admin_token, session_id=session_id):
            st.session_state.pop("_fv_admin_token", None)
            admin_token = _render_admin_gate(wf, session_id)
            if not admin_token:
                return

        top_l, top_r = st.columns([4, 1])
        top_l.markdown(
            f"{theme.badge('Admin Access Active', 'ok')} &nbsp; Showing activity across all registered users.",
            unsafe_allow_html=True,
        )
        if top_r.button("Exit Admin", width="stretch", key="log_exit_admin"):
            wf.log.revoke_admin_token(admin_token, session_id=session_id)
            st.session_state.pop("_fv_admin_token", None)
            st.rerun()

        try:
            summary = wf.log.get_summary(scope="all", admin_token=admin_token, session_id=session_id)
            admin_users = wf.log.list_users_for_admin(admin_token=admin_token, session_id=session_id)
        except AdminAccessError as exc:
            st.session_state.pop("_fv_admin_token", None)
            theme.card_error("Admin session expired or unauthorized", str(exc))
            return

        theme.metric_row(
            [
                ("Registered Users", str(summary["total_users"]), "In active database"),
                ("Recorded Activities", str(summary["total_activities"]), "All users combined"),
                ("Auth Successes", str(summary["auth_success"]), "Verified authentications"),
                ("Auth Failures", str(summary["auth_failed"]), "Failed / denied / liveness"),
            ]
        )

        # Filters in All Users mode
        user_options = ["All"] + [f"{u['username']} (#{u['id']})" for u in admin_users]
        category_options = ["All"] + sorted({v[0] for v in _EVENT_META.values()})

        with st.container(border=True):
            c1, c2, c3, c4 = st.columns(4)
            user_pick = c1.selectbox("User", user_options, key="log_all_user")
            status_pick = c2.selectbox("Status", ["All", "Success", "Failed"], key="log_all_status")
            cat_pick = c3.selectbox("Activity type", category_options, key="log_all_cat")
            date_pick = c4.selectbox("Date range", list(_DATE_WINDOWS), key="log_all_date")

            s_col, r_col = st.columns([4, 1])
            search_q = s_col.text_input(
                "Search by username, user ID, or details",
                placeholder="e.g. pandu or 4 or unlock",
                key="log_all_search",
            )
            r_col.markdown("<div style='height:1.65rem'></div>", unsafe_allow_html=True)
            if r_col.button("Refresh", width="stretch", key="log_all_refresh"):
                st.rerun()

        filter_uid = None
        if user_pick != "All" and "(#" in user_pick:
            try:
                filter_uid = int(user_pick.rsplit("(#", 1)[1].rstrip(")"))
            except ValueError:
                filter_uid = None

        try:
            rows = wf.log.query_logs(
                scope="all",
                admin_token=admin_token,
                session_id=session_id,
                filter_user_id=filter_uid,
                status=None if status_pick == "All" else status_pick,
                search=search_q,
                since_ts=_since_timestamp(date_pick),
                limit=500,
            )
        except AdminAccessError as exc:
            st.session_state.pop("_fv_admin_token", None)
            theme.card_error("Administrator authorization required", str(exc))
            return

        filtered = filter_logs(rows, event_type=cat_pick)
        if not filtered:
            theme.card_info("No matching activity records", "Adjust your filters or search query above.")
        else:
            st.caption(f"Showing {len(filtered)} activity record(s), newest first.")
            _render_table(filtered)

        _render_admin_delete_user(wf, admin_users, admin_token, session_id)
        return

    # -------- My Activity (default, restricted to active user only) --------
    active = state.ensure_valid_active_user(wf)
    if not active:
        theme.card_info(
            "No active account selected",
            "Register an account or select your account on the Home screen to view your activity.",
        )
        return

    user_row = wf.db.get_user(active)
    if user_row is None:
        theme.card_info("Account not found", "Register on the Register screen first.")
        return

    viewer_uid = user_row["id"]
    summary = wf.log.get_summary(viewer_user_id=viewer_uid, scope="mine")
    theme.metric_row(
        [
            ("Account", f"{active} (#{viewer_uid})", "My Activity scope"),
            ("My Activities", str(summary["total_activities"]), "Recorded for you"),
            ("Auth Successes", str(summary["auth_success"]), "Verified checks"),
            ("Auth Failures", str(summary["auth_failed"]), "Failed / liveness / denied"),
        ]
    )

    category_options = ["All"] + sorted({v[0] for v in _EVENT_META.values()})
    with st.container(border=True):
        c1, c2, c3 = st.columns(3)
        status_pick = c1.selectbox("Status", ["All", "Success", "Failed"], key="log_my_status")
        cat_pick = c2.selectbox("Activity type", category_options, key="log_my_cat")
        date_pick = c3.selectbox("Date range", list(_DATE_WINDOWS), key="log_my_date")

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
        since_ts=_since_timestamp(date_pick),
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
    _render_table(filtered)
