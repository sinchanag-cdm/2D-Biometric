"""Dedicated zero-typing face authentication screen."""
from datetime import datetime

import streamlit as st

from app.workflow import AuthError, LockedOutError
from ui import camera_stage, state, theme


def _run_face_auth(wf, username: str) -> None:
    stage_box = st.container()
    camera_stage.mount_camera_stage(stage_box)
    try:
        spinner_msg = (
            "Camera active — complete the on-screen challenge, then look straight ahead..."
            if state.is_real_mode()
            else "Running simulated face verification..."
        )
        with st.spinner(spinner_msg):
            uid, _ = wf._authenticate(username)
            try:
                wf.db.log_event("AUTH_OK", uid, "face authentication")
            except Exception:
                pass
        st.session_state["_auth_result"] = {
            "ok": True,
            "username": username,
            "when": datetime.now().strftime("%H:%M:%S"),
        }
    except LockedOutError as exc:
        headline, tip = state.friendly_error(str(exc))
        st.session_state["_auth_result"] = {
            "ok": False,
            "username": username,
            "headline": headline,
            "detail": str(exc),
            "tip": tip,
        }
    except AuthError as exc:
        headline, tip = state.friendly_error(str(exc))
        st.session_state["_auth_result"] = {
            "ok": False,
            "username": username,
            "headline": headline,
            "detail": str(exc),
            "tip": tip,
        }
    except Exception as exc:
        headline, tip = state.friendly_error(str(exc))
        st.session_state["_auth_result"] = {
            "ok": False,
            "username": username,
            "headline": headline,
            "detail": str(exc),
            "tip": tip,
        }
    finally:
        camera_stage.clear_camera_stage()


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

    # Idle or completed status chip preview
    res = st.session_state.get("_auth_result")
    if not start_clicked:
        if res and res.get("username") == chosen:
            st.markdown(theme.status_chips("result", failed=not res["ok"]), unsafe_allow_html=True)
        else:
            st.markdown(theme.status_chips("looking", failed=False), unsafe_allow_html=True)

    if start_clicked:
        _run_face_auth(wf, chosen)
        res = st.session_state.get("_auth_result")
        st.markdown(theme.status_chips("result", failed=not res["ok"]), unsafe_allow_html=True)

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
                _run_face_auth(wf, chosen)
                st.rerun()
        else:
            theme.card_error(res["headline"], res["detail"], res["tip"])
            t1, t2 = st.columns([1, 2])
            if t1.button("Try Again", type="primary", width="stretch", key="auth_retry_btn"):
                _run_face_auth(wf, chosen)
                st.rerun()
            t2.caption("Make sure your face is evenly lit and follow the liveness prompt.")
