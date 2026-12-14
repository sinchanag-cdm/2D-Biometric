"""Protected file Lock / Unlock screen: zero typing, file picker, and one-click unlock."""
import html
import os
from pathlib import Path

import streamlit as st

from app.workflow import AuthError, LockedOutError
from ui import camera_stage, state, theme


def _format_size(path: Path) -> str:
    try:
        size = path.stat().st_size
    except OSError:
        return ""
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return ""


def _run_vault_action(action, fail_prefix: str):
    """Mount centered camera stage, run lock/unlock action, return (result, error_str)."""
    stage_box = st.container()
    camera_stage.mount_camera_stage(stage_box)
    try:
        spinner_msg = (
            "Camera active — complete the liveness check, then look straight ahead..."
            if state.is_real_mode()
            else "Running simulated face verification..."
        )
        with st.spinner(spinner_msg):
            return action(), None
    except LockedOutError as exc:
        return None, str(exc)
    except AuthError as exc:
        return None, f"{fail_prefix}: {exc}"
    except Exception as exc:
        return None, f"{fail_prefix}: {exc}"
    finally:
        camera_stage.clear_camera_stage()


def _do_lock(wf, user: str, path: str | Path, delete_original: bool) -> None:
    src = Path(path)
    result, err = _run_vault_action(
        lambda: wf.lock(user, src, None, delete_original=delete_original),
        "Could not lock file",
    )
    if err:
        headline, tip = state.friendly_error(err)
        st.session_state["_lock_last_err"] = {
            "action": "lock",
            "user": user,
            "path": str(src),
            "delete_original": delete_original,
            "headline": headline,
            "detail": err,
            "tip": tip,
        }
    else:
        st.session_state.pop("_lock_last_err", None)
        state.add_locked_entry(user, src, result)
        state.flash(
            "ok",
            f"Locked {src.name}",
            f"Saved as {Path(result).name} in {Path(result).parent}",
        )
    st.rerun()


def _do_unlock(wf, user: str, locked: Path, out: Path, open_after: bool, listed: str | None = None) -> None:
    result, err = _run_vault_action(
        lambda: wf.unlock(user, str(locked), str(out)),
        "Could not unlock file",
    )
    if err:
        headline, tip = state.friendly_error(err)
        st.session_state["_lock_last_err"] = {
            "action": "unlock",
            "user": user,
            "locked": str(locked),
            "out": str(out),
            "open_after": open_after,
            "listed": listed,
            "headline": headline,
            "detail": err,
            "tip": tip,
        }
    else:
        st.session_state.pop("_lock_last_err", None)
        if listed:
            state.remove_locked_entry(listed)
        state.flash(
            "ok",
            f"Unlocked {Path(result).name}",
            f"Restored to {Path(result).parent}",
        )
        if open_after:
            try:
                os.startfile(str(result))
            except Exception:
                pass
    st.rerun()


def _show_flash() -> None:
    item = state.pop_flash()
    if not item:
        return
    kind, title, detail = item
    if kind == "ok":
        theme.card_success(title, detail)
    else:
        theme.card_error(title, detail)


def render(wf) -> None:
    mode_label = "Real Webcam" if state.is_real_mode() else "Demo Stub"
    theme.page_header(
        "Lock / Unlock Files",
        "Encrypt sensitive files using your facial identity and unlock them with a single click — zero typing.",
        badge_text=mode_label,
        badge_tone="info",
    )
    _show_flash()

    users = state.list_registered_users(wf)
    user = state.ensure_valid_active_user(wf)

    if not users:
        theme.card_info(
            "No enrolled account found",
            "Enroll your face on the Register screen first, then return here to lock and unlock files.",
        )
        if st.button("Go to Register", type="primary", key="lock_go_reg"):
            state.navigate_to("Register")
        return

    # Active user bar (no typing required)
    with st.container(border=True):
        u_left, u_right = st.columns([3, 2])
        chosen = u_left.selectbox(
            "Active biometric account",
            options=users,
            index=users.index(user) if user in users else 0,
            key="lock_user_select",
        )
        if chosen != user:
            state.set_active_user(chosen)
            st.session_state.pop("_lock_last_err", None)
            st.rerun()
        user = chosen
        u_right.markdown("<div style='height:1.65rem'></div>", unsafe_allow_html=True)
        u_right.markdown(
            f"{theme.badge('Face-Only Unlock Active', 'ok')}",
            unsafe_allow_html=True,
        )

    # Retryable error banner if the previous lock/unlock failed
    last_err = st.session_state.get("_lock_last_err")
    if last_err and last_err.get("user") == user:
        theme.card_error(last_err["headline"], last_err["detail"], last_err["tip"])
        r1, r2 = st.columns([1, 3])
        if r1.button("Try Again", type="primary", width="stretch", key="lock_retry_last"):
            if last_err["action"] == "lock":
                _do_lock(wf, user, last_err["path"], last_err["delete_original"])
            else:
                _do_unlock(
                    wf,
                    user,
                    Path(last_err["locked"]),
                    Path(last_err["out"]),
                    last_err["open_after"],
                    listed=last_err.get("listed"),
                )
        if r2.button("Dismiss", key="lock_dismiss_err"):
            st.session_state.pop("_lock_last_err", None)
            st.rerun()

    # Primary Lock Card
    with st.container(border=True):
        c1, c2 = st.columns([3, 2])
        c1.markdown("#### Protect a file")
        c1.caption(
            "Choose any file from your computer. The encrypted `.locked` file is saved in the same folder by default."
        )
        with st.expander("File & unlock options"):
            delete_original = st.checkbox(
                "Remove the original file after locking",
                value=True,
                key="opt_delete",
            )
            open_after = st.checkbox(
                "Open the restored file automatically after unlocking",
                value=True,
                key="opt_open",
            )

        c2.markdown("<div style='height:0.6rem'></div>", unsafe_allow_html=True)
        if c2.button("Choose File & Lock", type="primary", width="stretch", key="lock_btn"):
            try:
                picked = state.browse_file("Choose a file to lock")
            except RuntimeError as exc:
                theme.card_error(
                    "Could not open the Windows file dialog",
                    str(exc),
                    "Use the file upload fallback below instead.",
                )
                picked = ""
            if picked:
                _do_lock(wf, user, picked, delete_original)

        with st.expander("Or drop / upload a file directly"):
            uploaded = st.file_uploader("Select a file to encrypt into your local vault", key="lock_uploader")
            if uploaded is not None:
                vault_dir = Path("data") / "vault_files" / user
                vault_dir.mkdir(parents=True, exist_ok=True)
                dest = vault_dir / Path(uploaded.name).name
                if st.button(f"Lock '{uploaded.name}'", type="primary", key="lock_uploaded_btn"):
                    dest.write_bytes(uploaded.getvalue())
                    _do_lock(wf, user, dest, delete_original=True)

    # Locked files list with one-click unlock
    st.subheader("Your protected files")
    items = state.user_locked_entries(wf, user)
    if not items:
        theme.card_info(
            "No locked files yet",
            "Click 'Choose File & Lock' above to protect a PDF, document, or archive with your face.",
        )
    else:
        for idx, entry in enumerate(items):
            locked = Path(entry["locked"])
            orig = Path(entry["original"])
            ext = orig.suffix.upper().lstrip(".") or "FILE"
            exists = locked.is_file()
            size_txt = _format_size(locked) if exists else ""
            meta_parts = [f"Locked {entry['when']}"]
            if size_txt:
                meta_parts.append(size_txt)
            meta_parts.append(str(locked.parent))

            with st.container(border=True):
                info, status_col, action = st.columns([5, 2, 2])
                info.markdown(
                    f'<div class="fv-file">'
                    f'<div class="fv-file-title">{html.escape(orig.name)} &nbsp; {theme.badge(ext, "neutral")}</div>'
                    f'<div class="fv-file-meta">{html.escape(" · ".join(meta_parts))}</div>'
                    f'</div>',
                    unsafe_allow_html=True,
                )
                if exists:
                    status_col.markdown(theme.badge("Locked", "warn"), unsafe_allow_html=True)
                    if action.button("Unlock", type="primary", width="stretch", key=f"unlock_{idx}_{entry['locked']}"):
                        out = state.free_output_path(orig)
                        _do_unlock(wf, user, locked, out, open_after, listed=entry["locked"])
                else:
                    status_col.markdown(theme.badge("File Missing", "err"), unsafe_allow_html=True)
                    if action.button("Remove", width="stretch", key=f"drop_{idx}_{entry['locked']}"):
                        state.remove_locked_entry(entry["locked"])
                        st.rerun()

    with st.expander("Unlock a .locked file from another folder"):
        st.caption("Pick any `.locked` file on disk that is not shown in the list above.")
        if st.button("Browse for .locked File", key="pick_locked"):
            try:
                picked = state.browse_file("Choose a locked file", locked_only=True)
            except RuntimeError as exc:
                theme.card_error("Could not open the Windows file dialog", str(exc))
                picked = ""
            if picked:
                p = Path(picked)
                target = p.with_suffix("") if p.suffix == ".locked" else p.with_name(p.name + ".unlocked")
                _do_unlock(wf, user, p, state.free_output_path(target), open_after)

    theme.privacy_banner()
