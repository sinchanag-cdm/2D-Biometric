"""Lightweight webcam stage for Streamlit: status chips, liveness callout, oval guide, and stall hints."""
import html
import re
import time
from typing import Any, Dict, Optional

import cv2
import streamlit as st

from ui import icons, theme

_CHALLENGE_MATCHERS = [
    ("blink", "blink", "Close your eyes for a moment, then open them"),
    ("left", "turn_left", "Slowly. Keep your eyes on the screen"),
    ("right", "turn_right", "Slowly. Keep your eyes on the screen"),
    ("head up", "look_up", "Slowly lift your chin"),
    ("head down", "look_down", "Slowly lower your chin"),
    ("mouth", "open_mouth", "Open it wide, then close it"),
    ("smile", "smile", "A big smile, with your head still"),
]

_CAPTURE_RE = re.compile(r"\((\d+)\s*/\s*(\d+)\)\s*$")
_TIMER_RE = re.compile(r"\((\d+)s\)\s*$")

_QUALITY_GUIDANCE = {
    "ok": ("That's good, hold still", "ok"),
    "no_face": ("Keep your face inside the oval", "warn"),
    "multiple_faces": ("Only one person can be in the picture", "warn"),
    "face_cut_off": ("Keep your whole face inside the oval", "warn"),
    "face_too_small": ("Move closer to the camera", "warn"),
    "too_dark": ("More light needed. Turn towards a light", "warn"),
    "too_bright": ("Too bright. Move away from the strong light", "warn"),
    "too_blurry": ("Hold still for a moment", "warn"),
}


def friendly_quality_hint(reason: str) -> tuple[str, str]:
    """Return (plain_language_message, tone) for a face.detect reason code."""
    return _QUALITY_GUIDANCE.get(reason, ("Look straight at the camera", "info"))


def parse_camera_message(text: str) -> Dict[str, Any]:
    """Parse CameraSession's text string into structured UI state."""
    raw = (text or "").strip()
    low = raw.lower()
    info: Dict[str, Any] = {
        "stage": "looking",
        "headline": raw or "Looking for your face",
        "subtext": "Keep your face inside the oval.",
        "icon": "camera",
        "seconds_left": None,
        "captured": None,
        "total": None,
    }

    if not raw or "getting ready" in low:
        info["stage"] = "looking"
        info["headline"] = "Starting the camera"
        info["subtext"] = "Sit facing a light and look at the screen."
        return info

    if raw.startswith("Not quite|"):
        _, reason, left = raw.split("|")
        info["headline"] = "Not quite. Here comes a different one"
        info["subtext"] = f"{reason}. {left} {'try' if left == '1' else 'tries'} left."
        info["icon"] = "alert"
        return info

    if "checking your face" in low:
        info["stage"] = "verifying"
        info["headline"] = "Checking your face"
        info["subtext"] = "This takes a moment. You can relax now."
        info["icon"] = "shield"
        return info

    if "look straight" in low and "(" not in raw:
        info["stage"] = "capturing"
        info["headline"] = "Now look straight at the camera"
        info["subtext"] = "Keep your face inside the oval, mouth closed."
        info["icon"] = "camera"
        return info

    cap_match = _CAPTURE_RE.search(raw)
    if cap_match:
        captured = int(cap_match.group(1))
        total = max(1, int(cap_match.group(2)))
        info["stage"] = "capturing"
        info["headline"] = "Hold still"
        info["subtext"] = "Keep looking straight at the camera."
        info["icon"] = "camera"
        info["captured"] = captured
        info["total"] = total
        return info

    tm = _TIMER_RE.search(raw)
    if tm:
        info["stage"] = "liveness"
        info["seconds_left"] = int(tm.group(1))
        prompt = raw[: tm.start()].strip()
        info["headline"] = prompt
        for needle, ico, tip in _CHALLENGE_MATCHERS:
            if needle in low:
                info["icon"] = ico
                info["subtext"] = tip
                break
        return info

    return info


def annotate_preview(frame, stage: str = "looking", tone: str = "info"):
    """Mirror a frame copy and draw a lightweight oval face-position guide."""
    view = cv2.flip(frame, 1)
    h, w = view.shape[:2]
    cx, cy = w // 2, h // 2
    rx, ry = max(40, int(h * 0.27)), max(56, int(h * 0.37))

    if tone == "warn":
        color = (113, 113, 248)  # coral
    elif tone == "ok" or stage == "verifying":
        color = (164, 214, 95)   # emerald
    elif stage == "liveness":
        color = (75, 184, 242)   # amber/gold
    else:
        color = (248, 140, 129)  # indigo

    cv2.ellipse(view, (cx, cy), (rx, ry), 0, 0, 360, color, 2, lineType=cv2.LINE_AA)

    # Subtle corner brackets around the oval area
    bx1, by1 = max(8, cx - rx - 18), max(8, cy - ry - 12)
    bx2, by2 = min(w - 8, cx + rx + 18), min(h - 8, cy + ry + 12)
    arm = 18
    for (x, y, dx, dy) in (
        (bx1, by1, arm, arm),
        (bx2, by1, -arm, arm),
        (bx1, by2, arm, -arm),
        (bx2, by2, -arm, -arm),
    ):
        cv2.line(view, (x, y), (x + dx, y), color, 2, lineType=cv2.LINE_AA)
        cv2.line(view, (x, y), (x, y + dy), color, 2, lineType=cv2.LINE_AA)
    return view


def _stage_runtime() -> dict:
    rt = st.session_state.get("_cam_rt")
    if not isinstance(rt, dict):
        rt = {}
        st.session_state["_cam_rt"] = rt
    return rt


def mount_camera_stage(container=None, *, modal: bool = False) -> None:
    """Create placeholders for the live picture: full width in a dialog, centred on a page."""
    host = container if container is not None else st
    if not modal:
        _, host, _ = host.columns([1, 6, 1])
    for key in ("_cam_chips", "_cam_banner", "_cam_img", "_cam_prog", "_cam_hint"):
        st.session_state[key] = host.empty()

    rt = _stage_runtime()
    rt.clear()
    rt.update(
        {
            "last_draw": 0.0,
            "last_chips": None,
            "last_banner": None,
            "last_prog": None,
            "last_hint": None,
            "last_crop": -1,
            "last_crop_ts": time.monotonic(),
            "last_analyze_ts": 0.0,
            "cached_hint": None,
            "cached_tone": "info",
            "modal_mode": modal,
        }
    )


def release_camera(wf) -> None:
    """Release any open webcam handle on cancel, dismiss, or completion."""
    try:
        fn = getattr(wf.backend, "get_embedding", None)
        owner = getattr(fn, "__self__", None)
        if owner is not None and callable(getattr(owner, "close", None)):
            owner.close()
    except Exception:
        pass
    clear_camera_stage()


def clear_camera_stage() -> None:
    for key in ("_cam_chips", "_cam_banner", "_cam_img", "_cam_prog", "_cam_hint"):
        ph = st.session_state.get(key)
        if ph is not None:
            try:
                ph.empty()
            except Exception:
                pass


def _render_banner_html(parsed: Dict[str, Any]) -> str:
    secs = parsed["seconds_left"]
    timer = f'<div class="fv-countdown" aria-label="Seconds left">{secs}</div>' if secs is not None else ""
    return (
        f'<div class="fv-challenge" role="status">'
        f'<div class="fv-challenge-icon">{icons.svg(parsed["icon"], 30)}</div>'
        f'<div><div class="fv-challenge-title">{html.escape(parsed["headline"])}</div>'
        f'<div class="fv-challenge-sub">{html.escape(parsed["subtext"])}</div></div>'
        f'{timer}</div>'
    )


def on_camera_frame(frame, text: str, reason: Optional[str] = None) -> None:
    """Callback passed to CameraSession(on_frame=...). Throttled for CPU-only laptops."""
    rt = _stage_runtime()
    now = time.monotonic()
    is_final_msg = frame is None and bool(text)
    if not is_final_msg and now - rt.get("last_draw", 0.0) < 0.07:
        return
    rt["last_draw"] = now

    parsed = parse_camera_message(text)
    stage = parsed["stage"]
    # Map cleanly to the 4-chip pipeline: looking -> liveness -> verifying -> result
    if stage in ("looking", "liveness", "verifying"):
        chip_key = stage
    else:
        chip_key = "liveness" if parsed["captured"] is None else "verifying"

    chips_ph = st.session_state.get("_cam_chips")
    if chips_ph is not None and rt.get("last_chips") != chip_key:
        rt["last_chips"] = chip_key
        if not rt.get("modal_mode"):          # the dialog shows only the instruction
            chips_ph.markdown(theme.status_chips(chip_key), unsafe_allow_html=True)

    banner_ph = st.session_state.get("_cam_banner")
    banner_sig = (parsed["stage"], parsed["headline"], parsed["seconds_left"])
    if banner_ph is not None and rt.get("last_banner") != banner_sig:
        rt["last_banner"] = banner_sig
        banner_ph.markdown(_render_banner_html(parsed), unsafe_allow_html=True)

    prog_ph = st.session_state.get("_cam_prog")
    if prog_ph is not None:
        if parsed["captured"] is not None and parsed["total"]:
            prog_sig = (parsed["captured"], parsed["total"])
            if rt.get("last_prog") != prog_sig:
                rt["last_prog"] = prog_sig
                prog_ph.progress(min(1.0, parsed["captured"] / parsed["total"]))
        elif stage == "liveness" and parsed["seconds_left"] is not None:
            prog_sig = ("live", parsed["seconds_left"])
            if rt.get("last_prog") != prog_sig:
                rt["last_prog"] = prog_sig
                prog_ph.progress(min(1.0, max(0.0, parsed["seconds_left"] / 12.0)))
        elif rt.get("last_prog") is not None:
            rt["last_prog"] = None
            prog_ph.empty()

    # Stall detection & quality hint using the reason passed from CameraSession (no duplicate analyze_frame)
    hint_msg = ""
    hint_tone = "info"
    if stage == "capturing" and parsed["captured"] is not None:
        cap_n = parsed["captured"]
        if cap_n != rt.get("last_crop", -1):
            rt["last_crop"] = cap_n
            rt["last_crop_ts"] = now
            rt["cached_hint"] = None
            rt["cached_tone"] = "ok"
            hint_msg = "That's good, hold still"
            hint_tone = "ok"
        else:
            stalled_for = now - rt.get("last_crop_ts", now)
            if stalled_for >= 0.8 and reason:
                msg, tone = friendly_quality_hint(reason)
                rt["cached_hint"] = msg
                rt["cached_tone"] = tone
            if rt.get("cached_hint"):
                hint_msg = rt["cached_hint"]
                hint_tone = rt.get("cached_tone", "warn")
                if stalled_for >= 4.0 and hint_tone == "warn":
                    hint_msg += ". Face a soft light and keep still."

    hint_ph = st.session_state.get("_cam_hint")
    if hint_ph is not None:
        hint_sig = (hint_msg, hint_tone)
        if rt.get("last_hint") != hint_sig:
            rt["last_hint"] = hint_sig
            if hint_msg:
                cls = f"fv-hint-{hint_tone if hint_tone in ('ok', 'warn') else 'info'}"
                hint_ph.markdown(
                    f'<div class="fv-hint {cls}">{icons.svg("check" if hint_tone == "ok" else "alert", 17)}'
                    f'<span>{html.escape(hint_msg)}</span></div>',
                    unsafe_allow_html=True,
                )
            else:
                hint_ph.empty()

    img_ph = st.session_state.get("_cam_img")
    if img_ph is not None and frame is not None:
        view = annotate_preview(frame, stage=stage, tone=hint_tone)
        ok, jpeg = cv2.imencode(".jpg", view, [cv2.IMWRITE_JPEG_QUALITY, 80])    # much faster than st.image does it
        if ok:
            img_ph.image(jpeg.tobytes(), width="stretch")


@st.fragment(run_every=1)
def _count_down() -> None:
    """A button that shows how long to wait, and becomes Try again."""
    left = st.session_state.get("_fv_wait_until", 0) - time.time()
    if left <= 0:
        st.session_state.pop("_fv_modal_err", None)
        st.rerun()
    st.button(f"Try again in {left:.0f} s", width="stretch", disabled=True, key="fv_modal_wait")


def run_webcam_dialog(title: str, wf, action_fn, on_success, on_cancel=None, *,
                      unchanged: str = "", username: str = "", modal_key: str = "_fv_modal") -> None:
    """The face check, used for everything: one instruction, the camera picture, progress.

    action_fn(password=None) does the work. With `username`, the password can be used
    instead of the face, if that account has one.
    `unchanged` is shown after a failed check, to say that nothing happened to the file."""
    def _close() -> None:
        for key in (modal_key, "_fv_modal_run", "_fv_modal_err"):
            st.session_state.pop(key, None)

    def _handle_dismiss(rerun: bool = False) -> None:
        release_camera(wf)
        _close()
        if callable(on_cancel):
            on_cancel()
        if rerun:
            st.rerun()

    def _switch(use_password: bool) -> None:
        release_camera(wf)
        st.session_state["_fv_use_password"] = use_password
        st.session_state.pop("_fv_modal_err", None)
        st.session_state["_fv_modal_run"] = not use_password
        st.rerun()

    def _attempt(**how) -> bool:
        """Do the work. True if it went well; otherwise the error is kept for the message."""
        st.session_state.pop("_fv_modal_err", None)
        try:
            res = action_fn(**how)
        except Exception as exc:
            st.session_state["_fv_modal_err"] = exc
            st.session_state["_fv_wait_until"] = time.time() + getattr(exc, "seconds", 0)
            return False
        finally:
            release_camera(wf)
        _close()
        on_success(res)
        return True

    def _show_error() -> None:
        from ui import state
        headline, tip = state.friendly_error(str(st.session_state["_fv_modal_err"]))
        theme.card_error(headline, unchanged, tip)

    can_use_password = bool(username) and wf.has_backup(username)

    def _password_page() -> None:
        with st.form("fv_password_form", border=False):
            password = st.text_input("Password", type="password", key="fv_password",
                                     help="The 6 characters you chose for FaceVault.")
            sent = st.form_submit_button("Continue", type="primary", width="stretch", key="fv_password_go")
        if sent and password.strip():
            _attempt(password=password)
            st.rerun()
        if "_fv_modal_err" in st.session_state:
            _show_error()
        if st.button("I forgot my password", type="tertiary", width="stretch", key="fv_forgot"):
            from ui import register_screen
            _handle_dismiss()
            register_screen.start_forgot(username)
            st.rerun()
        if st.button("Use my face instead", type="tertiary", width="stretch", key="fv_use_face"):
            _switch(False)

    @st.dialog(title, width="medium", position="center", on_dismiss=lambda: _handle_dismiss(rerun=False))
    def _dialog():
        if can_use_password and st.session_state.get("_fv_use_password"):
            _password_page()
            return
        stage = st.empty()
        buttons = st.container()
        if can_use_password and buttons.button("Use my password", type="tertiary", width="stretch",
                                               key="fv_use_password"):
            _switch(True)
        if st.session_state.pop("_fv_modal_run", False):
            mount_camera_stage(stage.container(), modal=True)
            on_camera_frame(None, "Getting ready ...")
            if _attempt():
                st.rerun()
            stage.empty()

        with stage.container():
            if "_fv_modal_err" in st.session_state:
                _show_error()
            else:
                theme.card_info("Ready when you are", "Press Try again to start the face check.")
            c1, c2 = st.columns(2)
            if c1.button("Close", width="stretch", key="fv_modal_cancel"):
                _handle_dismiss(rerun=True)
            with c2:
                if st.session_state.get("_fv_wait_until", 0) > time.time():
                    _count_down()
                elif st.button("Try again", type="primary", width="stretch", key="fv_modal_retry"):
                    _switch(False)

    _dialog()
