"""Home dashboard: enrollment status, quick actions, and recent security activity."""
import html

import streamlit as st

from ui import state, theme

_EVENT_LABELS = {
    "REGISTER": ("Enrolled", "info"),
    "REGISTER_FAIL": ("Enroll Failed", "err"),
    "REENROL": ("Re-enrolled", "info"),
    "AUTH_START": ("Auth Started", "info"),
    "AUTH_OK": ("Face Verified", "ok"),
    "AUTH_FAIL": ("Auth Failed", "err"),
    "FACE_NOT_DETECTED": ("No Face", "warn"),
    "LIVENESS_OK": ("Liveness OK", "ok"),
    "LIVENESS_FAIL": ("Liveness Failed", "warn"),
    "LOCK_REQUEST": ("Lock Requested", "info"),
    "LOCK_FILE": ("File Locked", "info"),
    "LOCK_FAIL": ("Lock Failed", "err"),
    "UNLOCK_REQUEST": ("Unlock Requested", "info"),
    "UNLOCK_OK": ("Unlocked", "ok"),
    "UNLOCK_DENIED": ("Unlock Denied", "err"),
    "UNLOCK_FAIL": ("Unlock Failed", "err"),
    "LOCKED_OUT": ("Locked Out", "err"),
    "OTP_OK": ("OTP Verified", "ok"),
    "OTP_FAIL": ("OTP Failed", "err"),
    "APP_ERROR": ("App Error", "err"),
}


def render(wf) -> None:
    mode_badge = "Real Webcam" if state.is_real_mode() else "Demo Stub Mode"
    theme.hero(
        title="FaceVault",
        subtitle="Passwordless 2D biometric authentication. Enroll your face once, then verify identity and unlock protected files without typing.",
    )

    active = state.ensure_valid_active_user(wf)
    users = state.list_registered_users(wf)
    locked_count = len(state.user_locked_entries(wf, active)) if active else 0

    active_row = wf.db.get_user(active) if active else None
    active_uid = active_row["id"] if active_row is not None else None
    try:
        recent_rows = wf.log.query_logs(viewer_user_id=active_uid, scope="mine", limit=5)
        summary = wf.log.get_summary(viewer_user_id=active_uid, scope="mine")
        ok_count = summary["auth_success"]
    except Exception:
        recent_rows = []
        ok_count = 0

    theme.metric_row(
        [
            ("Identity", active or "Not selected", "Face enrolled" if active else f"{len(users)} registered"),
            ("Protected Files", str(locked_count), "Ready for 1-click unlock" if active else "Select or enroll"),
            ("Recent Activity", str(ok_count), "Successful events"),
            ("Camera Pipeline", mode_badge, "CPU-optimized local check"),
        ]
    )

    # Enrollment status & quick user switch (zero typing)
    with st.container(border=True):
        c1, c2 = st.columns([3, 2])
        if active:
            c1.markdown(
                f"**Active account:** `{active}` &nbsp; {theme.badge('Enrolled & Ready', 'ok')}",
                unsafe_allow_html=True,
            )
            c1.caption("All authentication and file-unlock flows are ready with zero typing.")
            btn_a, btn_b = c2.columns(2)
            if btn_a.button("Authenticate", type="primary", width="stretch", key="home_go_auth"):
                state.navigate_to("Face Auth")
            if btn_b.button("My Files", width="stretch", key="home_go_lock"):
                state.navigate_to("Lock / Unlock")
            if len(users) > 1:
                chosen = st.selectbox(
                    "Switch active account",
                    options=users,
                    index=users.index(active) if active in users else 0,
                    key="home_user_switch",
                )
                if chosen != active:
                    state.set_active_user(chosen)
                    st.rerun()
        elif users:
            c1.markdown("**Welcome back.** Choose your registered account to continue without typing.")
            picked = c1.selectbox("Registered accounts", options=users, key="home_pick_existing")
            if c2.button("Use Selected Account", type="primary", width="stretch", key="home_use_acct"):
                state.set_active_user(picked)
                st.rerun()
        else:
            c1.markdown("**No biometric profile enrolled yet**")
            c1.caption("Create your identity in under 30 seconds using a webcam scan and a one-time backup setup.")
            if c2.button("Enroll Your Face", type="primary", width="stretch", key="home_start_reg"):
                state.navigate_to("Register")

    st.subheader("Quick actions")
    col_a, col_b = st.columns(2)
    with col_a:
        with st.container(border=True):
            st.markdown("#### 1. Enroll Identity")
            st.caption("Register a username, complete a guided webcam scan, and save your one-time setup code.")
            if st.button("Open Register", width="stretch", key="qa_reg"):
                state.navigate_to("Register")
        with st.container(border=True):
            st.markdown("#### 3. Lock & Unlock Files")
            st.caption("Pick any file on your PC to encrypt it in place, then unlock with one click and your face.")
            if st.button("Open Lock / Unlock", width="stretch", key="qa_lock"):
                state.navigate_to("Lock / Unlock")

    with col_b:
        with st.container(border=True):
            st.markdown("#### 2. Face Authentication")
            st.caption("Run a live liveness challenge and face check with real-time alignment feedback.")
            if st.button("Open Face Auth", width="stretch", key="qa_auth"):
                state.navigate_to("Face Auth")
        with st.container(border=True):
            st.markdown("#### 4. Audit Logs & Keys")
            st.caption("Verify enrollment OTP codes, test key reproducibility, and inspect security history.")
            if st.button("Open Logs", width="stretch", key="qa_logs"):
                state.navigate_to("Logs")

    st.subheader("Recent activity")
    if not recent_rows:
        theme.card_info(
            "No activity recorded yet",
            "Enroll an identity or run a face verification to see audit events appear here.",
        )
    else:
        for row in recent_rows[:5]:
            ev = row.get("event", "")
            label, tone = _EVENT_LABELS.get(ev, (ev or "Event", "neutral"))
            who = row.get("username") or "System"
            detail = row.get("detail") or ""
            when = row.get("time") or ""
            with st.container(border=True):
                left, right = st.columns([4, 1])
                left.markdown(
                    f"{theme.badge(label, tone)} &nbsp; **{html.escape(who)}** "
                    f"<span style='color:var(--fv-muted);font-size:0.86rem;'>— {html.escape(detail)}</span>",
                    unsafe_allow_html=True,
                )
                right.caption(when)

    theme.privacy_banner()
    st.caption(
        "Academic mini-project demonstration (CPU-only local pipeline). Not intended as production security software."
    )
