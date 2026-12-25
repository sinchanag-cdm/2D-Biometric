"""Dedicated zero-typing face authentication screen."""
from datetime import datetime

import streamlit as st

from app.workflow import AuthError, LockedOutError
from ui import camera_stage, state, theme


def _open_auth_modal(wf, username: str) -> None:
    def _act():
        spinner_msg = (
            "Camera active — complete the on-screen challenge, then look straight ahead..."
            if state.is_real_mode()
            else "Running simulated face verification..."
        )
        with st.spinner(spinner_msg):
            wf._authenticate(username)
        return datetime.now().strftime("%H:%M:%S")

    def _ok(when: str) -> None:
        st.session_state["_auth_result"] = {
            "ok": True,
            "username": username,
            "when": when,
        }

    def _cancel() -> None:
        st.session_state["_auth_result"] = {
            "ok": False,
            "username": username,
            "headline": "Authentication cancelled",
            "detail": "Camera closed before verification completed.",
            "tip": "Click Start Face Authentication to try again.",
        }

    camera_stage.run_webcam_dialog(f"Face Authentication — {username}", wf, _act, _ok, _cancel)


def render(wf) -> None:
    mode_label = "Real Webcam" if state.is_real_mode() else "Demo Stub"
    theme.page_header(
        "Face Authentication",
        "Verify your identity with your face alone — no passwords, no PINs, no typing.",
        badge_text=mode_label,
        badge_tone="info",
    )

    users = state.list_registered_users(wf)
    active = state.ensure_valid_active_user(wf)

    if not users:
        theme.card_info(
            "No enrolled accounts yet",
            "Enroll your face on the Register screen first before authenticating.",
        )
        if st.button("Go to Register", type="primary", key="auth_go_reg"):
            state.navigate_to("Register")
        return

    with st.container(border=True):
        c1, c2 = st.columns([3, 2])
        chosen = c1.selectbox(
            "Select account (no typing needed)",
            options=users,
            index=users.index(active) if active in users else 0,
            key="auth_user_select",
        )
        if chosen != active:
            state.set_active_user(chosen)
            st.session_state.pop("_auth_result", None)
            st.rerun()

        c2.markdown("<div style='height:1.65rem'></div>", unsafe_allow_html=True)
        start_clicked = c2.button(
            "Start Face Authentication",
            type="primary",
            width="stretch",
            key="auth_start_btn",
        )

    theme.privacy_banner(
        "Camera standby: The webcam turns on only after you click Start Face Authentication and shuts off immediately once verified."
    )

    if start_clicked:
        st.session_state.pop("_fv_modal_err", None)
        st.session_state["_fv_modal"] = {"action": "auth", "username": chosen}
        st.session_state["_fv_modal_run"] = True

    modal_cfg = st.session_state.get("_fv_modal")
    if isinstance(modal_cfg, dict) and modal_cfg.get("action") == "auth":
        _open_auth_modal(wf, modal_cfg["username"])

    # Idle or completed status chip preview
    res = st.session_state.get("_auth_result")
    if res and res.get("username") == chosen:
        st.markdown(theme.status_chips("result", failed=not res["ok"]), unsafe_allow_html=True)
    else:
        st.markdown(theme.status_chips("looking", failed=False), unsafe_allow_html=True)

    if res and res.get("username") == chosen:
        if res["ok"]:
            theme.card_success(
                f"Identity verified for {chosen}",
                f"Live face and liveness check passed at {res['when']}.",
            )
            b1, b2 = st.columns(2)
            if b1.button("Unlock Protected Files", type="primary", width="stretch", key="auth_go_files"):
                state.navigate_to("Lock / Unlock")
            if b2.button("Verify Again", width="stretch", key="auth_again_ok"):
                st.session_state.pop("_fv_modal_err", None)
                st.session_state["_fv_modal"] = {"action": "auth", "username": chosen}
                st.session_state["_fv_modal_run"] = True
                st.rerun()
        else:
            theme.card_error(res["headline"], res["detail"], res["tip"])
            t1, t2 = st.columns([1, 2])
            if t1.button("Try Again", type="primary", width="stretch", key="auth_retry_btn"):
                st.session_state.pop("_fv_modal_err", None)
                st.session_state["_fv_modal"] = {"action": "auth", "username": chosen}
                st.session_state["_fv_modal_run"] = True
                st.rerun()
            t2.caption("Make sure your face is evenly lit and follow the liveness prompt.")
