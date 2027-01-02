"""Shows how the key works, without ever showing the key, and tests the authenticator code."""
import streamlit as st

from app.workflow import AuthError, LockedOutError
from ui import camera_stage, state, theme

HOW = """
**How the key is made.** When you register, the computer's secure random generator makes a key of 256 random bits.
It doesn't come from your name, your password or your face, so nobody can work it out from those.

**How it is protected.** The key itself is never written down. What is saved is the key wrapped in three ways:

1. *By your face, with a fuzzy extractor.* Your face becomes a row of bits. An error-correcting code (BCH) rebuilds
   the same secret even if up to 27 of 127 bits differ. That secret, together with the key of this computer, unwraps your key.
2. *By a face match.* If more bits differ, your face is compared with your encrypted face template. Only above the limit
   does FaceVault unwrap the copy that is sealed with the key of this computer.
3. *By your password*, made slow to guess with scrypt.

All of this is encrypted once more with the key of this computer (`data/device.key`), so a copy of the database alone is
not enough. Somebody who copies the database **and** that key file has what the face steps protect.

**How it is used.** Your key encrypts each file with AES-256-GCM and a new random number per file. That also notices if
a locked file was changed. The key is only in memory while you are logged in, and never on a page or in the log.
"""


def render(wf) -> None:
    theme.back_to_settings()
    theme.page_header(
        "Key and code check",
        "Shows that your face brings back the same key every time, and tests the code from your authenticator app.",
    )
    chosen = state.ensure_valid_active_user(wf)

    tab_bio, tab_otp = st.tabs(["Biometric Key Reproducibility", "Confirm Enrollment OTP"])

    with tab_bio:
        with st.container(border=True):
            st.markdown("#### Live biometric key check")
            st.write("Scan your face. FaceVault rebuilds your key and compares it with the one that locked your "
                     "files. The key is never shown.")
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
                        _, key = wf.authenticate(chosen)
                    st.session_state["_keygen_demo"] = {
                        "ok": True,
                        "user": chosen,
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
                    camera_stage.release_camera(wf)

        demo = st.session_state.get("_keygen_demo")
        if demo and demo.get("user") == chosen:
            if demo["ok"]:
                theme.card_success(
                    f"Your face brought back the right {demo['bits']}-bit key",
                    "It is the same key as at your registration. All your locked files open with it.",
                )
            else:
                theme.card_error(demo["headline"], demo["detail"], demo["tip"])

        with st.expander("How the key is made, protected and rebuilt", expanded=True):
            st.markdown(HOW)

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
                        theme.card_error("Account not found", "Create an account first.")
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
