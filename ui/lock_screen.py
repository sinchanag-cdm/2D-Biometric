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


def _log_ui_error(wf, user: str, detail: str) -> None:
    try:
        row = wf.db.get_user(user) if user else None
        uid = row["id"] if row is not None else None
        wf.log.log_app_error(uid, detail, username=user or None)
    except Exception:
        pass


def _do_lock(wf, user: str, path: str | Path, delete_original: bool) -> None:
    st.session_state.pop("_fv_modal_err", None)
    st.session_state["_fv_modal"] = {
        "action": "lock",
        "user": user,
        "path": str(path),
        "delete_original": delete_original,
    }
    st.session_state["_fv_modal_run"] = True


def _do_unlock(wf, user: str, locked: Path, out: Path, open_after: bool, listed: str | None = None) -> None:
    st.session_state.pop("_fv_modal_err", None)
    st.session_state["_fv_modal"] = {
        "action": "unlock",
        "user": user,
        "locked": str(locked),
        "out": str(out),
        "open_after": open_after,
        "listed": listed,
    }
    st.session_state["_fv_modal_run"] = True


def _do_lock_folder(wf, user: str, folder_path: str | Path, delete_original: bool) -> None:
    st.session_state.pop("_fv_modal_err", None)
    st.session_state["_fv_modal"] = {
        "action": "lock_folder",
        "user": user,
        "path": str(folder_path),
        "delete_original": delete_original,
    }
    st.session_state["_fv_modal_run"] = True


def _do_unlock_folder(wf, user: str, locked: Path, open_after: bool, listed: str | None = None) -> None:
    st.session_state.pop("_fv_modal_err", None)
    st.session_state["_fv_modal"] = {
        "action": "unlock_folder",
        "user": user,
        "locked": str(locked),
        "open_after": open_after,
        "listed": listed,
    }
    st.session_state["_fv_modal_run"] = True


def _open_vault_modal(wf, modal_cfg: dict) -> None:
    action = modal_cfg.get("action")
    user = modal_cfg["user"]

    if action == "lock":
        src = Path(modal_cfg["path"])
        delete_original = bool(modal_cfg["delete_original"])

        def _act():
            spinner_msg = (
                "Camera active — complete the liveness check, then look straight ahead..."
                if state.is_real_mode()
                else "Running simulated face verification..."
            )
            with st.spinner(spinner_msg):
                return wf.lock(user, src, None, delete_original=delete_original)

        def _ok(result):
            st.session_state.pop("_lock_last_err", None)
            state.add_locked_entry(user, src, result)
            state.flash(
                "ok",
                f"Locked {src.name}",
                f"Saved as {Path(result).name} in {Path(result).parent}",
            )

        def _cancel():
            st.session_state["_lock_last_err"] = {
                "action": "lock",
                "user": user,
                "path": str(src),
                "delete_original": delete_original,
                "headline": "Lock cancelled — File was NOT locked",
                "detail": "Camera closed before locking completed. File was NOT locked and your original file is untouched.",
                "tip": "Click Try Again when ready.",
            }

        camera_stage.run_webcam_dialog(f"Lock File — {src.name}", wf, _act, _ok, _cancel)
        return

    if action == "unlock":
        locked = Path(modal_cfg["locked"])
        out = Path(modal_cfg["out"])
        open_after = bool(modal_cfg["open_after"])
        listed = modal_cfg.get("listed")

        def _act():
            spinner_msg = (
                "Camera active — complete the liveness check, then look straight ahead..."
                if state.is_real_mode()
                else "Running simulated face verification..."
            )
            with st.spinner(spinner_msg):
                return wf.unlock(user, str(locked), str(out))

        def _ok(result):
            st.session_state.pop("_lock_last_err", None)
            state.remove_locked_entry(listed or str(locked))
            state.flash(
                "ok",
                f"Unlocked {Path(result).name}",
                f"Restored to {Path(result).parent}",
            )
            if open_after:
                try:
                    os.startfile(str(result))
                except Exception as exc:
                    _log_ui_error(wf, user, f"open unlocked file failed ({Path(result).name}): {exc}")

        def _cancel():
            st.session_state["_lock_last_err"] = {
                "action": "unlock",
                "user": user,
                "locked": str(locked),
                "out": str(out),
                "open_after": open_after,
                "listed": listed,
                "headline": "Unlock cancelled",
                "detail": "Camera closed before unlocking completed.",
                "tip": "Click Try Again when ready.",
            }

        camera_stage.run_webcam_dialog(f"Unlock File — {locked.name}", wf, _act, _ok, _cancel)
        return

    if action == "lock_folder":
        src = Path(modal_cfg["path"])
        delete_original = bool(modal_cfg["delete_original"])

        def _act():
            spinner_msg = (
                "Camera active — complete the liveness check, then look straight ahead..."
                if state.is_real_mode()
                else "Running simulated face verification..."
            )
            with st.spinner(spinner_msg):
                return wf.lock_folder(user, src, None, delete_original=delete_original)

        def _ok(result):
            st.session_state.pop("_lock_last_err", None)
            state.add_locked_entry(user, src, result)
            state.flash(
                "ok",
                f"Locked folder {src.name}",
                f"Saved as {Path(result).name} in {Path(result).parent}",
            )

        def _cancel():
            st.session_state["_lock_last_err"] = {
                "action": "lock_folder",
                "user": user,
                "path": str(src),
                "delete_original": delete_original,
                "headline": "Folder lock cancelled — Folder was NOT locked",
                "detail": "Camera closed before locking completed. Folder was NOT locked and your original folder is untouched.",
                "tip": "Click Try Again when ready.",
            }

        camera_stage.run_webcam_dialog(f"Lock Folder — {src.name}", wf, _act, _ok, _cancel)
        return

    if action == "unlock_folder":
        locked = Path(modal_cfg["locked"])
        open_after = bool(modal_cfg["open_after"])
        listed = modal_cfg.get("listed")

        def _act():
            spinner_msg = (
                "Camera active — complete the liveness check, then look straight ahead..."
                if state.is_real_mode()
                else "Running simulated face verification..."
            )
            with st.spinner(spinner_msg):
                return wf.unlock_folder(user, str(locked))

        def _ok(result):
            st.session_state.pop("_lock_last_err", None)
            state.remove_locked_entry(listed or str(locked))
            state.flash(
                "ok",
                f"Unlocked folder {Path(result).name}",
                f"Restored to {Path(result)}",
            )
            if open_after:
                try:
                    os.startfile(str(result))
                except Exception as exc:
                    _log_ui_error(wf, user, f"open unlocked folder failed ({Path(result).name}): {exc}")

        def _cancel():
            st.session_state["_lock_last_err"] = {
                "action": "unlock_folder",
                "user": user,
                "locked": str(locked),
                "open_after": open_after,
                "listed": listed,
                "headline": "Folder unlock cancelled",
                "detail": "Camera closed before unlocking completed.",
                "tip": "Click Try Again when ready.",
            }

        camera_stage.run_webcam_dialog(f"Unlock Folder — {locked.name}", wf, _act, _ok, _cancel)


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
            elif last_err["action"] == "lock_folder":
                _do_lock_folder(wf, user, last_err["path"], last_err["delete_original"])
            elif last_err["action"] == "unlock_folder":
                _do_unlock_folder(
                    wf,
                    user,
                    Path(last_err["locked"]),
                    last_err["open_after"],
                    listed=last_err.get("listed"),
                )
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
            st.caption(
                "Note: Removing the original deletes it from this folder, but copies may remain in backups or on SSDs."
            )

        c2.markdown("<div style='height:0.6rem'></div>", unsafe_allow_html=True)
        if c2.button("Choose File & Lock", type="primary", width="stretch", key="lock_btn"):
            try:
                picked = state.browse_file("Choose a file to lock")
            except RuntimeError as exc:
                _log_ui_error(wf, user, f"file picker error (lock): {exc}")
                theme.card_error(
                    "Could not open the Windows file dialog",
                    str(exc),
                )
                picked = ""
            if picked:
                picked_p = Path(picked)
                if picked_p.is_file() and picked_p.stat().st_size == 0:
                    try:
                        row = wf.db.get_user(user)
                        wf.log.log_lock_fail(
                            row["id"] if row is not None else None,
                            f"{picked_p.name}: empty file (0 bytes)",
                            username=user,
                        )
                    except Exception:
                        pass
                    theme.card_error(
                        "Cannot lock an empty file — File was NOT locked",
                        f"'{picked_p.name}' is 0 bytes. Save your content to the file before locking.",
                    )
                else:
                    _do_lock(wf, user, picked, delete_original)

        if c2.button("Lock Folder", width="stretch", key="lock_folder_btn"):
            try:
                picked_dir = state.browse_folder("Choose a folder to lock")
            except RuntimeError as exc:
                _log_ui_error(wf, user, f"folder picker error (lock): {exc}")
                theme.card_error("Could not open the Windows folder dialog", str(exc))
                picked_dir = ""
            if picked_dir:
                try:
                    from crypto.folder_lock import validate_folder_for_lock
                    validate_folder_for_lock(picked_dir)
                except Exception as exc:
                    _log_ui_error(wf, user, f"folder validation failed ({Path(picked_dir).name}): {exc}")
                    theme.card_error("Cannot lock this folder — Folder was NOT locked", str(exc))
                else:
                    _do_lock_folder(wf, user, picked_dir, delete_original)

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
            is_folder = locked.name.endswith(".folder.locked")
            ext = "FOLDER" if is_folder else (orig.suffix.upper().lstrip(".") or "FILE")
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
                        if is_folder:
                            _do_unlock_folder(wf, user, locked, open_after, listed=entry["locked"])
                        else:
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
                _log_ui_error(wf, user, f"file picker error (unlock): {exc}")
                theme.card_error("Could not open the Windows file dialog", str(exc))
                picked = ""
            if picked:
                p = Path(picked)
                if p.name.endswith(".folder.locked"):
                    _do_unlock_folder(wf, user, p, open_after)
                else:
                    target = p.with_suffix("") if p.suffix == ".locked" else p.with_name(p.name + ".unlocked")
                    _do_unlock(wf, user, p, state.free_output_path(target), open_after)

        if st.button("Unlock Folder (.folder.locked)", key="pick_locked_folder"):
            try:
                picked_f = state.browse_file("Choose a locked folder (.folder.locked)", locked_only=True)
            except RuntimeError as exc:
                _log_ui_error(wf, user, f"file picker error (unlock folder): {exc}")
                theme.card_error("Could not open the Windows file dialog", str(exc))
                picked_f = ""
            if picked_f:
                pf = Path(picked_f)
                if not pf.name.endswith(".folder.locked"):
                    theme.card_error(
                        "Not a locked folder archive",
                        f"'{pf.name}' does not end with '.folder.locked'. Use 'Browse for .locked File' for single files.",
                    )
                else:
                    _do_unlock_folder(wf, user, pf, open_after)

    theme.privacy_banner()

    modal_cfg = st.session_state.get("_fv_modal")
    if isinstance(modal_cfg, dict) and modal_cfg.get("action") in ("lock", "unlock", "lock_folder", "unlock_folder"):
        _open_vault_modal(wf, modal_cfg)
