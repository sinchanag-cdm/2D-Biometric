"""Lightweight webcam stage for Streamlit: status chips, liveness callout, oval guide, and stall hints."""
import html
import re
import time
from typing import Any, Dict, Optional

import cv2
import streamlit as st

from ui import icons, theme

_CHALLENGE_MATCHERS = [
    ("blink", "blink", "Blink naturally once or twice"),
    ("left", "turn_left", "Turn your head gently to your left"),
    ("right", "turn_right", "Turn your head gently to your right"),
    ("look up", "look_up", "Tilt your head slightly upward"),
    ("look down", "look_down", "Tilt your head slightly downward"),
    ("nod", "nod", "Nod your head down, then back up"),
    ("mouth", "open_mouth", "Open your mouth wide briefly"),
    ("smile", "smile", "Give a clear smile"),
]

_CAPTURE_RE = re.compile(r"\((\d+)\s*/\s*(\d+)\)\s*$")
_TIMER_RE = re.compile(r"\((\d+)s\)\s*$")

_QUALITY_GUIDANCE = {
    "ok": ("Good alignment — hold steady", "ok"),
    "no_face": ("Look straight — center your face inside the oval", "warn"),
    "multiple_faces": ("Only one person should be in view", "warn"),
    "face_cut_off": ("Center your face inside the oval guide", "warn"),
    "face_too_small": ("Move closer to the camera", "warn"),
    "too_dark": ("More light needed — face a light source", "warn"),
    "too_bright": ("Reduce bright glare behind or on your face", "warn"),
    "too_blurry": ("Hold still — keep steady for a moment", "warn"),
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
        "headline": raw or "Looking for face...",
        "subtext": "Position your face inside the center oval.",
        "icon": "camera",
        "seconds_left": None,
        "captured": None,
        "total": None,
    }

    if not raw or "getting ready" in low:
        info["stage"] = "looking"
        info["headline"] = "Starting camera..."
        info["subtext"] = "Preparing face detector — look toward your webcam."
        return info

    if "checking your face" in low:
        info["stage"] = "verifying"
        info["headline"] = "Verifying identity..."
        info["subtext"] = "Matching your live scan securely."
        info["icon"] = "shield"
        return info

    if "look straight" in low and "(" not in raw:
        info["stage"] = "capturing"
        info["headline"] = "Liveness passed — look straight"
        info["subtext"] = "Center your face inside the oval to begin capture."
        info["icon"] = "camera"
        return info

    cap_match = _CAPTURE_RE.search(raw)
    if cap_match:
        captured = int(cap_match.group(1))
        total = max(1, int(cap_match.group(2)))
        info["stage"] = "capturing"
        info["headline"] = f"Capturing face ({captured} of {total})"
        info["subtext"] = "Hold still and look straight at the camera."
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
        color = (255, 184, 143)  # ice blue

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


def mount_camera_stage(container=None, *, modal: bool = False, preview_container=None, info_container=None) -> None:
    """Create placeholders for live frames (centered stack, or 2-column modal)."""
    if preview_container is not None and info_container is not None:
        st.session_state["_cam_img"] = preview_container.empty()
        st.session_state["_cam_chips"] = info_container.empty()
        st.session_state["_cam_banner"] = info_container.empty()
        st.session_state["_cam_prog"] = info_container.empty()
        st.session_state["_cam_hint"] = info_container.empty()
        is_modal = True
    elif modal:
        host = container if container is not None else st
        st.session_state["_cam_chips"] = host.empty()
        st.session_state["_cam_banner"] = host.empty()
        st.session_state["_cam_img"] = host.empty()
        st.session_state["_cam_prog"] = host.empty()
        st.session_state["_cam_hint"] = host.empty()
        is_modal = True
    else:
        host = container if container is not None else st
        _, center, _ = host.columns([1, 6, 1])
        with center:
            st.session_state["_cam_chips"] = st.empty()
            st.session_state["_cam_banner"] = st.empty()
            st.session_state["_cam_img"] = st.empty()
            st.session_state["_cam_prog"] = st.empty()
            st.session_state["_cam_hint"] = st.empty()
        is_modal = False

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
            "modal_mode": is_modal,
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
    stage = parsed["stage"]
    if stage == "liveness":
        secs = parsed["seconds_left"]
        timer_html = f'<div class="fv-countdown" aria-label="Time left">{secs}s</div>' if secs is not None else ""
        return (
            f'<div class="fv-challenge" role="status">'
            f'<div class="fv-challenge-icon">{icons.svg(parsed["icon"], 30)}</div>'
            f'<div><div class="fv-challenge-title">{html.escape(parsed["headline"])}</div>'
            f'<div class="fv-challenge-sub">{html.escape(parsed["subtext"])}</div></div>'
            f'{timer_html}'
            f'</div>'
        )
    return (
        f'<div class="fv-hint fv-hint-info" role="status">'
        f'{icons.svg(parsed["icon"], 18)}'
        f'<span><b>{html.escape(parsed["headline"])}</b> — {html.escape(parsed["subtext"])}</span>'
        f'</div>'
    )


def on_camera_frame(frame, text: str, reason: Optional[str] = None) -> None:
    """Callback passed to CameraSession(on_frame=...). Throttled for CPU-only laptops."""
    rt = _stage_runtime()
    now = time.monotonic()
    is_final_msg = frame is None and bool(text)
    if not is_final_msg and now - rt.get("last_draw", 0.0) < 0.2:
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
        if rt.get("modal_mode"):
            step_num = {"looking": 1, "liveness": 1, "capturing": 2, "verifying": 3}.get(stage, 1)
            step_name = {
                1: "Step 1 of 3 · Liveness Challenge",
                2: "Step 2 of 3 · Face Capture",
                3: "Step 3 of 3 · Identity Verification",
            }[step_num]
            chips_ph.markdown(f'<div class="fv-modal-step">{step_name}</div>', unsafe_allow_html=True)
        else:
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
                prog_ph.progress(
                    min(1.0, parsed["captured"] / parsed["total"]),
                    text=f"Face capture progress: {parsed['captured']} of {parsed['total']} frames",
                )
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
            hint_msg = "Good alignment — hold steady"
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
                    hint_msg += " · Tip: face a soft light source and keep still for ~1 second."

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
        img_ph.image(view, channels="BGR", width="stretch")


def run_webcam_dialog(title: str, wf, action_fn, on_success, on_cancel=None, *, modal_key: str = "_fv_modal") -> None:
    """Show a centered Light-theme webcam modal for Register, Lock, or Unlock."""
    def _handle_dismiss(rerun: bool = False) -> None:
        release_camera(wf)
        st.session_state.pop(modal_key, None)
        st.session_state.pop("_fv_modal_run", None)
        st.session_state.pop("_fv_modal_err", None)
        if callable(on_cancel):
            on_cancel()
        if rerun:
            st.rerun()

    @st.dialog(title, width="medium", position="center", on_dismiss=lambda: _handle_dismiss(rerun=False))
    def _dialog():
        cam_col, info_col = st.columns([1.15, 1], gap="medium")
        if st.session_state.pop("_fv_modal_run", False):
            st.session_state.pop("_fv_modal_err", None)
            mount_camera_stage(preview_container=cam_col, info_container=info_col)
            try:
                res = action_fn()
            except Exception as exc:
                release_camera(wf)
                st.session_state["_fv_modal_err"] = exc
            else:
                release_camera(wf)
                st.session_state.pop(modal_key, None)
                st.session_state.pop("_fv_modal_err", None)
                on_success(res)
                st.rerun()

        with info_col:
            err = st.session_state.get("_fv_modal_err")
            if err is not None:
                st.markdown('<div class="fv-modal-step">Step 1 of 3 · Stopped</div>', unsafe_allow_html=True)
                from ui import state
                headline, tip = state.friendly_error(str(err))
                theme.card_error(headline, str(err), tip)
            elif not st.session_state.get("_cam_rt"):
                st.markdown('<div class="fv-modal-step">Step 1 of 3 · Ready</div>', unsafe_allow_html=True)
                theme.card_info("Camera ready", "Click Retry to start a fresh liveness and face scan.")

            c1, c2 = st.columns(2)
            if c1.button("Cancel", width="stretch", key="fv_modal_cancel"):
                _handle_dismiss(rerun=True)
            if c2.button("Retry", type="primary", width="stretch", key="fv_modal_retry"):
                st.session_state.pop("_fv_modal_err", None)
                _stage_runtime().clear()
                st.session_state["_fv_modal_run"] = True
                st.rerun()

        with cam_col:
            if st.session_state.get("_fv_modal_err") is not None:
                theme.card_info("Camera standby", "Webcam released. Click Retry to scan again.")

    _dialog()
