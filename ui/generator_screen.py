"""Biometric key reproducibility demo and enrollment OTP verification screen."""
import hashlib

import streamlit as st

from app.workflow import AuthError, LockedOutError
from ui import camera_stage, state, theme


def _key_fingerprint(key: bytes) -> str:
    """Return a non-reversible masked fingerprint for demonstration display."""
    digest = hashlib.sha256(b"fv-display:" + key).hexdigest().upper()
    return f"{digest[:4]} · {digest[4:8]} · {digest[8:12]} · ···· · {digest[-4:]}"


def render(wf) -> None:
    mode_label = "Real Webcam" if state.is_real_mode() else "Demo Stub"
    theme.page_header(
        "Key Generator",
        "Verify biometric key reproducibility from your face alone, or confirm your registration authenticator code.",
        badge_text=mode_label,
        badge_tone="info",
    )

    users = state.list_registered_users(wf)
    active = state.ensure_valid_active_user(wf)

    if not users:
        theme.card_info(
            "No enrolled account yet",
            "Enroll your identity on the Register screen first to test key generation and one-time passwords.",
        )
        if st.button("Go to Register", type="primary", key="gen_go_reg"):
            state.navigate_to("Register")
        return

    chosen = st.selectbox(
        "Select enrolled account",
        options=users,
        index=users.index(active) if active in users else 0,
        key="gen_user_select",
    )
    if chosen != active:
        state.set_active_user(chosen)
        st.session_state.pop("_keygen_demo", None)
        st.rerun()

    tab_bio, tab_otp = st.tabs(["Biometric Key Reproducibility", "Confirm Enrollment OTP"])

    with tab_bio:
        with st.container(border=True):
            st.markdown("#### Live biometric key check")
            st.write(
                "FaceVault does not store your file encryption key on disk. Every time you unlock a file, "
                "your live face scan reproduces the exact same 256-bit key in memory."
            )
            if st.button("Verify Key Reproducibility", type="primary", key="gen_bio_btn"):
                stage_box = st.container()
                camera_stage.mount_camera_stage(stage_box)
                try:
                    spinner_msg = (
                        "Camera active — complete the liveness check and look straight ahead..."
                        if state.is_real_mode()
                        else "Reproducing simulated biometric key..."
                    )
                    with st.spinner(spinner_msg):
                        _, key = wf._authenticate(chosen)
                    st.session_state["_keygen_demo"] = {
                        "ok": True,
                        "user": chosen,
                        "fp": _key_fingerprint(key),
                        "bits": len(key) * 8,
                    }
                except (LockedOutError, AuthError) as exc:
                    headline, tip = state.friendly_error(str(exc))
                    st.session_state["_keygen_demo"] = {
                        "ok": False,
                        "user": chosen,
                        "headline": headline,
                        "detail": str(exc),
                        "tip": tip,
                    }
                except Exception as exc:
                    headline, tip = state.friendly_error(str(exc))
                    st.session_state["_keygen_demo"] = {
                        "ok": False,
                        "user": chosen,
                        "headline": headline,
                        "detail": str(exc),
                        "tip": tip,
                    }
                finally:
                    camera_stage.clear_camera_stage()

        demo = st.session_state.get("_keygen_demo")
        if demo and demo.get("user") == chosen:
            if demo["ok"]:
                theme.card_success(
                    f"Exact {demo['bits']}-bit key reproduced for {chosen}",
                    f"Verified fingerprint (non-reversible): {demo['fp']}",
                )
            else:
                theme.card_error(demo["headline"], demo["detail"], demo["tip"])

    with tab_otp:
        with st.container(border=True):
            st.markdown("#### Confirm your one-time password")
            st.caption(
                "One-time passwords are used only at registration to confirm your authenticator app. "
                "Everyday locking and unlocking never ask for a code."
            )
            col_kind, col_code = st.columns([1, 2])
            kind = col_kind.selectbox("Password type", ["TOTP", "HOTP"], key="otp_kind")
            code = col_code.text_input(
                "6-digit code from authenticator app",
                key="otp_code",
                max_chars=8,
                placeholder="123456",
            ).strip()

            if st.button("Check Code", type="primary", disabled=not code, key="otp_check_btn"):
                if not code.isdigit():
                    theme.card_error(
                        "Invalid code format",
                        "The verification code should contain digits only.",
                        "Enter the 6-digit number shown in your authenticator app.",
                    )
                    return

                with st.spinner("Verifying one-time code..."):
                    user_row = wf.db.get_user(chosen)
                    if user_row is None:
                        theme.card_error("Account not found", "Register on the Register screen first.")
                        return
                    ok = wf.otp.verify(user_row["id"], kind, code)

                if ok:
                    theme.card_success(
                        "Code accepted",
                        f"Your {kind} authenticator setup is working properly for {chosen}.",
                    )
                else:
                    theme.card_error(
                        "Code not accepted",
                        f"The {kind} code did not match.",
                        "Confirm you selected the right password type (TOTP vs HOTP), wait for a fresh code if it just rolled over, and avoid reusing a previously accepted code.",
                    )
