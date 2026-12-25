"""User registration and guided face enrollment screen."""
import time

import streamlit as st

from app.workflow import AuthError
from ui import camera_stage, state, theme


def _preview_alignment(seconds: float = 4.0) -> None:
    """Short non-persistent camera preview to check lighting and oval alignment."""
    from face.camera import open_camera, read_frame
    from face.detect import analyze_frame

    stage_box = st.container()
    camera_stage.mount_camera_stage(stage_box)
    cap = None
    try:
        cap = open_camera()
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            frame = read_frame(cap)
            info = analyze_frame(frame)
            hint, _ = camera_stage.friendly_quality_hint(info.get("reason", "no_face"))
            # Reuse camera_stage preview with oval guide
            img_ph = st.session_state.get("_cam_img")
            hint_ph = st.session_state.get("_cam_hint")
            banner_ph = st.session_state.get("_cam_banner")
            if banner_ph is not None:
                banner_ph.markdown(
                    '<div class="fv-hint fv-hint-info"><span><b>Alignment preview</b> — center your face in the oval</span></div>',
                    unsafe_allow_html=True,
                )
            if hint_ph is not None:
                cls = "fv-hint-ok" if info.get("ok") else "fv-hint-warn"
                hint_ph.markdown(f'<div class="fv-hint {cls}"><span>{hint}</span></div>', unsafe_allow_html=True)
            if img_ph is not None:
                tone = "ok" if info.get("ok") else "warn"
                view = camera_stage.annotate_preview(frame, stage="looking", tone=tone)
                img_ph.image(view, channels="BGR", width="stretch")
            time.sleep(0.18)
    finally:
        if cap is not None:
            cap.release()
        camera_stage.clear_camera_stage()


def _open_register_modal(wf, modal_cfg: dict) -> None:
    username = modal_cfg["username"]
    kind = modal_cfg["kind"]
    is_reenroll = bool(modal_cfg.get("reenroll"))

    def _action():
        spinner_msg = (
            "Camera active — follow the liveness prompt, then hold still inside the oval..."
            if state.is_real_mode()
            else "Enrolling simulated biometric profile..."
        )
        with st.spinner(spinner_msg):
            if is_reenroll:
                _, secret = wf.reenroll(username, kind)
            else:
                _, secret = wf.register(username, kind)
        return secret

    def _on_success(secret: str) -> None:
        state.set_active_user(username)
        st.session_state["_reg_result"] = {
            "ok": True,
            "username": username,
            "kind": kind,
            "secret": secret,
        }

    def _on_cancel() -> None:
        detail = (
            "Camera closed before re-enrollment finished. Your existing account was kept unchanged."
            if is_reenroll
            else "Camera closed before enrollment finished. No account was created."
        )
        st.session_state["_reg_result"] = {
            "ok": False,
            "retryable": True,
            "reenroll": is_reenroll,
            "username": username,
            "kind": kind,
            "headline": "Re-enrollment cancelled" if is_reenroll else "Enrollment cancelled",
            "detail": detail,
            "tip": "Click Retake Capture when ready to try again.",
        }

    title = f"Re-enroll Face — {username}" if is_reenroll else f"Enroll Face — {username}"
    camera_stage.run_webcam_dialog(
        title,
        wf,
        _action,
        _on_success,
        _on_cancel,
    )


def _start_enrollment_modal(wf, username: str, kind: str, *, reenroll: bool = False) -> None:
    existing = wf.db.get_user(username)
    if reenroll:
        if existing is not None and wf.db.list_locked_files(existing["id"]):
            st.session_state["_reg_result"] = {
                "ok": False,
                "retryable": False,
                "reenroll": True,
                "username": username,
                "kind": kind,
                "headline": "Unlock files before re-enrolling",
                "detail": "Cannot re-enroll while locked files exist. Unlock your files first, because a new face key may not open them.",
                "tip": "Go to Lock / Unlock to unlock your files first.",
            }
            return
    elif existing is not None:
        wf.log.log_register(None, f"duplicate username: {username}", ok=False, username=username)
        st.session_state["_reg_result"] = {
            "ok": False,
            "retryable": False,
            "username": username,
            "kind": kind,
            "headline": "Username already registered",
            "detail": "Username already exists",
            "tip": "Choose a different username or switch to that account on the Home screen.",
        }
        return
    st.session_state.pop("_fv_modal_err", None)
    st.session_state["_fv_modal"] = {
        "action": "register",
        "username": username,
        "kind": kind,
        "reenroll": reenroll,
    }
    st.session_state["_fv_modal_run"] = True


def render(wf) -> None:
    mode_label = "Real Webcam" if state.is_real_mode() else "Demo Stub"
    theme.page_header(
        "Enroll Your Identity",
        "Register once with your face and a backup authenticator code. Every future unlock uses your face alone.",
        badge_text=mode_label,
        badge_tone="info",
    )
    theme.privacy_banner(
        "Privacy guarantee: Your camera activates only during enrollment. Raw face photos are discarded immediately — only an encrypted biometric template is kept."
    )

    res = st.session_state.get("_reg_result")
    if res and res.get("ok"):
        step_states = [
            ("1. Identity", "done"),
            ("2. Face & Liveness", "done"),
            ("3. Save Setup Code", "active"),
        ]
    elif res and not res.get("ok"):
        step_states = [
            ("1. Identity", "done"),
            ("2. Face & Liveness", "err"),
            ("3. Save Setup Code", "pending"),
        ]
    else:
        step_states = [
            ("1. Identity", "active"),
            ("2. Face & Liveness", "pending"),
            ("3. Save Setup Code", "pending"),
        ]
    st.markdown(theme.render_steps(step_states), unsafe_allow_html=True)

    with st.container(border=True):
        st.markdown("#### Step 1 · Account details")
        col_u, col_k = st.columns([2, 1])
        username = col_u.text_input(
            "Choose a username",
            placeholder="e.g. alex",
            key="reg_user",
        ).strip()
        kind = col_k.selectbox(
            "One-time backup password type",
            ["TOTP", "HOTP"],
            help="Used only during initial setup to verify your authenticator app. Future unlocks require only your face.",
            key="reg_kind",
        )

        st.markdown("#### Step 2 · Guided face scan")
        st.caption(
            "When you click Start Face Enrollment, FaceVault will ask for one quick liveness movement "
            "(such as blinking or turning your head) and then capture 7 clear frames."
        )

        b1, b2 = st.columns([2, 1])
        start_clicked = b1.button(
            "Start Face Enrollment",
            type="primary",
            disabled=not username,
            width="stretch",
            key="reg_start_btn",
        )
        preview_clicked = False
        if state.is_real_mode():
            preview_clicked = b2.button(
                "Check Camera Position",
                width="stretch",
                key="reg_preview_btn",
                help="Opens the webcam for 4 seconds to check lighting and oval framing before enrolling.",
            )
        else:
            b2.caption("Demo stub mode active — no camera needed.")

    if preview_clicked:
        try:
            with st.spinner("Opening camera for a 4-second alignment preview..."):
                _preview_alignment(4.0)
            theme.card_info("Alignment check finished", "Lighting and position look ready — click Start Face Enrollment when ready.")
        except Exception as exc:
            headline, tip = state.friendly_error(str(exc))
            theme.card_error(headline, str(exc), tip)

    if start_clicked and username:
        _start_enrollment_modal(wf, username, kind)

    modal_cfg = st.session_state.get("_fv_modal")
    if isinstance(modal_cfg, dict) and modal_cfg.get("action") == "register":
        _open_register_modal(wf, modal_cfg)

    # Show result card + Retake controls
    res = st.session_state.get("_reg_result")
    if res:
        if res.get("ok"):
            theme.card_success(
                f"Enrolled {res['username']} successfully",
                "Your face profile is active. All future locks and unlocks need only your face.",
            )
            with st.container(border=True):
                st.markdown("#### Step 3 · Save your one-time setup code")
                st.warning(
                    "Copy or add this secret to your authenticator app now. For your security, it is shown only once."
                )
                st.code(res["secret"], language=None)

                a1, a2, a3 = st.columns(3)
                if a1.button("Test Face Auth", type="primary", width="stretch", key="reg_go_auth"):
                    state.navigate_to("Face Auth")
                if a2.button("Lock a File", width="stretch", key="reg_go_lock"):
                    state.navigate_to("Lock / Unlock")

                # Allow retaking face scan only when no files are locked under this user
                can_retake = False
                locked_count = 0
                try:
                    u = wf.db.get_user(res["username"])
                    if u is not None:
                        locked_count = len(wf.db.list_locked_files(u["id"]))
                        can_retake = locked_count == 0
                except Exception:
                    can_retake = False

                if locked_count > 0:
                    st.warning(
                        "You still have locked files. Unlock them before retaking your face scan, "
                        "because a new face key may not open existing locked files."
                    )

                if can_retake and a3.button(
                    "Retake Face Scan",
                    width="stretch",
                    key="reg_retake_ok",
                    help="Re-scan your face if you want a cleaner capture (issues a new setup code).",
                ):
                    _start_enrollment_modal(wf, res["username"], res["kind"], reenroll=True)
                    st.rerun()
        else:
            theme.card_error(res["headline"], res["detail"], res["tip"])
            if res.get("retryable", True):
                r1, r2 = st.columns([1, 2])
                if r1.button("Retake Capture", type="primary", width="stretch", key="reg_retake_fail"):
                    _start_enrollment_modal(
                        wf,
                        res["username"],
                        res["kind"],
                        reenroll=bool(res.get("reenroll")),
                    )
                    st.rerun()
                r2.caption("Adjust lighting or distance, then press Retake Capture.")
