"""Lock and unlock: lock something, see what is locked, unlock it. Home uses parts of this page.

A file opens as a private copy in its usual program (app/open_items.py). wf.auto (app/auto_lock.py) watches
it and locks it again when it is closed. With "Lock a file again when I close it" switched off, it is
unlocked to where it was, and stays so until the person locks it."""
import html
import os
from pathlib import Path

import streamlit as st

from app.auto_lock import PROBLEM, WAITING
from ui import camera_stage, icons, state, theme, viewer

SEARCH_FROM = 6       # show the search box only when the list is long enough to need it

_KINDS = {
    "pdf": "red", "doc": "blue", "docx": "blue", "txt": "blue", "rtf": "blue", "odt": "blue",
    "xls": "green", "xlsx": "green", "csv": "green", "ppt": "orange", "pptx": "orange",
    "jpg": "teal", "jpeg": "teal", "png": "teal", "gif": "teal", "webp": "teal",
    "mp4": "violet", "mov": "violet", "mkv": "violet", "mp3": "violet", "m4a": "violet", "wav": "violet",
}


def _size(path: Path) -> str:
    size = float(path.stat().st_size)
    for unit in ("B", "KB", "MB"):
        if size < 1024:
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"


def _is_folder(locked: Path) -> bool:
    return locked.name.endswith(".folder.locked")


def _log_error(wf, user: str, detail: str) -> None:
    row = wf.db.get_user(user)
    wf.log.log_app_error(row["id"] if row is not None else None, detail, username=user)


# ---------- the face check, then lock or unlock ----------
def _start(action: str, user: str, path: str | Path, space: str, listed: str | None = None) -> None:
    st.session_state.pop("_fv_modal_err", None)
    st.session_state["_fv_modal"] = {
        "action": action, "user": user, "path": str(path), "space": space, "listed": listed,
    }
    st.session_state["_fv_modal_run"] = True


def _lock(wf, user: str, path: Path, space: str) -> None:
    """Lock right away with the key from login. Without it (a new scan in another tab), check the face."""
    action, login = "lock_folder" if path.is_dir() else "lock", state.login(wf)
    if not wf.key_fits(user, login):
        _start(action, user, path, space)
        return
    lock = wf.lock_folder if path.is_dir() else wf.lock
    try:
        with st.spinner(f"Locking {path.name}"):
            locked = lock(user, path, None, delete_original=state.prefs(user)["delete_original"], login=login)
    except Exception as exc:
        _log_error(wf, user, f"lock failed ({path.name}): {exc}")
        headline, tip = state.friendly_error(str(exc))
        theme.card_error(f"{path.name} was not locked", headline, tip)
        return
    _locked(wf, user, path, locked, space)
    st.rerun()


def _locked(wf, user: str, path: Path, locked: Path, space: str) -> None:
    state.add_locked_entry(user, path, locked, space)
    _forget(wf, path)
    state.flash("ok", f"{path.name} is locked")


def _start_lock(wf, user: str, path: str | Path, space: str) -> None:
    """Lock a file or folder, but first refuse what can't be locked."""
    p = Path(path)
    if p.is_dir():
        from crypto.folder_lock import validate_folder_for_lock
        try:
            validate_folder_for_lock(p)
        except Exception as exc:
            theme.card_error("This folder can't be locked", str(exc))
            return
        _lock(wf, user, p, space)
    elif p.stat().st_size == 0:
        theme.card_error(f"{p.name} is an empty file", "There is nothing in it to lock.")
    else:
        _lock(wf, user, p, space)


def _unlock_target(locked: Path, listed: str | None, user: str, wf) -> Path:
    for entry in state.user_locked_entries(wf, user):
        if entry["locked"] == listed:
            return state.free_output_path(Path(entry["original"]))
    plain = locked.with_suffix("") if locked.suffix == ".locked" else locked.with_name(locked.name + ".unlocked")
    return state.free_output_path(plain)


def _open_dialog(wf, modal: dict) -> None:
    action, user, path = modal["action"], modal["user"], Path(modal["path"])
    space, options = modal["space"], state.prefs(user)
    locking = action in ("lock", "lock_folder")
    name = path.name if locking else path.name.removesuffix(".locked").removesuffix(".folder")
    quick = state.login(wf) if options["one_movement"] else None
    in_page = action == "unlock" and options["in_page"] and viewer.can_show(name, path)

    def _act(password=None):
        if action == "lock":
            return wf.lock(user, path, None, delete_original=options["delete_original"], password=password)
        if action == "lock_folder":
            return wf.lock_folder(user, path, None, delete_original=options["delete_original"], password=password)
        if options["auto_lock"] and not in_page:
            return wf.open_item(user, path, _original(wf, user, modal), password=password, quick_login=quick)
        if action == "unlock_folder":
            return wf.unlock_folder(user, str(path), password=password, quick_login=quick)
        if in_page:
            return wf.view(user, path, password=password, quick_login=quick)
        return wf.unlock(user, str(path), str(_unlock_target(path, modal["listed"], user, wf)), password=password,
                         quick_login=quick)

    def _ok(result) -> None:
        if in_page:
            data, login = result
            st.session_state["_fv_view"] = {"name": name, "data": data, "login": login, "modal": modal}
            return
        result = Path(result)
        if locking:
            _locked(wf, user, path, result, space)
            return
        _opened(wf, modal, result)

    camera_stage.run_webcam_dialog(
        f"{'Lock' if locking else 'Open'} {name}", wf, _act, _ok,
        unchanged=f"{name} was not {'locked' if locking else 'unlocked'}.", username=user,
    )


def _original(wf, user: str, modal: dict) -> str | None:
    """Where the file was before it was locked, if the list knows it."""
    return next((e["original"] for e in state.user_locked_entries(wf, user) if e["locked"] == modal["listed"]), None)


def _opened(wf, modal: dict, result: Path) -> None:
    """A file or folder was unlocked: open it in its program and wait for it to be closed."""
    user, space, path = modal["user"], modal["space"], Path(modal["path"])

    def _open_it() -> None:
        try:
            os.startfile(str(result))
        except Exception as exc:
            _log_error(wf, user, f"open unlocked item failed ({result.name}): {exc}")

    if wf.db.get_open_item(result) is None:          # unlocked to its own place, and it stays there
        state.remove_locked_entry(modal["listed"] or str(path))
        state.add_open_entry(user, result, space)
        state.flash("ok", f"{result.name} is unlocked", "Press Lock again when you have finished with it.")
        _open_it()
        return
    if not modal["listed"]:                          # picked with the Windows file window: now it is known
        plain = path.with_name(path.name.removesuffix(".locked").removesuffix(".folder"))
        state.add_locked_entry(user, plain, path, space)
    state.flash("ok", f"{result.name} is open", "Save your changes in the program. It locks again by itself "
                                                "when you close it.")
    try:
        wf.items.watch(wf.auto, result, _open_it)
    except Exception as exc:        # it stays listed as open, with a Lock button
        _log_error(wf, user, f"could not watch {result.name}: {exc}")


def _open_viewer(wf, view: dict) -> None:
    """The pop-up with the file. The locked file stays where it is, so closing is all it takes."""
    modal = view["modal"]

    def _closed() -> None:
        st.session_state.pop("_fv_view", None)
        state.flash("ok", f"{view['name']} is closed", "It is locked.")

    def _in_program() -> None:
        if state.prefs(modal["user"])["auto_lock"]:
            result = wf.open_item(modal["user"], modal["path"], _original(wf, modal["user"], modal), login=view["login"])
        else:
            target = _unlock_target(Path(modal["path"]), modal["listed"], modal["user"], wf)
            result = wf.unlock(modal["user"], modal["path"], str(target), login=view["login"])
        st.session_state.pop("_fv_view", None)
        _opened(wf, modal, Path(result))

    viewer.show(view["name"], view["data"], _closed, _in_program)


# ---------- lock again ----------
def _forget(wf, path: str | Path, m: str | None = None) -> None:
    """Stop watching an unlocked file, and forget its key."""
    wf.auto.stop(path)
    wf.forget_open(path)
    state.remove_open_entry(path, m)


def _relock(wf, entry: dict, m: str) -> None:
    """Lock an unlocked file with the key that is still in memory: no face check needed."""
    path = Path(entry["path"])
    locked = wf.relock(path)
    if locked is not None:
        state.add_locked_entry(entry["user"], path, locked, state.entry_space(entry), m)
        state.remove_open_entry(path, m)


def _lock_now(wf, user: str, entry: dict) -> None:
    path = Path(entry["path"])
    if not entry.get("item") and not wf.can_relock(path):          # FaceVault was restarted since: the key is gone
        _start_lock(wf, user, path, state.entry_space(entry))
        return
    try:
        if wf.auto.busy(path):
            raise PermissionError
        if entry.get("item"):
            wf.items.close(path)
        else:
            _relock(wf, entry, state.mode())
    except PermissionError:
        theme.card_error(f"{path.name} is still open", "", "Close it in its program first. Then it locks.")
    except Exception as exc:
        theme.card_error(f"{path.name} could not be locked", str(exc))
    else:
        wf.auto.stop(path)
        state.flash("ok", f"{path.name} is locked")
        st.rerun()


def _leave_unlocked(wf, user: str, entry: dict) -> None:
    path = Path(entry["path"])
    if not entry.get("item"):
        _forget(wf, path)
        st.rerun()
    row = wf.db.get_open_item(path)
    try:
        if wf.auto.busy(path):
            raise PermissionError
        target = wf.items.keep_unlocked(path)
    except PermissionError:
        theme.card_error(f"{path.name} is still open", "", "Close it in its program first.")
        return
    except Exception as exc:
        theme.card_error(f"{path.name} could not be moved back", str(exc))
        return
    wf.auto.stop(path)
    state.remove_locked_entry(row["locked_path"])
    wf.db.log_event("LEFT_UNLOCKED", row["user_id"], target.name, username=user)
    state.flash("ok", f"{target.name} is unlocked", f"It is in {target.parent} again.")
    st.rerun()


def lock_leftovers(wf, user: str, key: bytes) -> list:
    """After login: lock what an earlier version unlocked to its own place and didn't lock again."""
    done = []
    if not state.prefs(user)["auto_lock"]:
        return done
    for entry in state.user_open_entries(user):
        path = Path(entry["path"])
        if wf.auto.state(path):
            continue
        wf.remember_open(path, user, key)
        try:
            if wf.auto.busy(path):           # still open in its program: lock it when that closes
                m = state.mode()
                wf.auto.watch(path, lambda: None, lambda e=entry, m=m: _relock(wf, e, m),
                              lambda p=path, m=m: _forget(wf, p, m))
                continue
            _relock(wf, entry, state.mode())
            done.append(path.name)
        except Exception as exc:
            _log_error(wf, user, f"could not lock again ({path.name}): {exc}")
    return done


@st.fragment(run_every=2)
def _refresh_when_changed(wf, user: str, drawn: list) -> None:
    """Redraw the page when a file was locked by itself."""
    if signature(wf, user) != drawn:
        st.rerun()


# ---------- page ----------
def _pick(wf, user: str, picker, *args, **kwargs) -> str:
    """Open the Windows file or folder window. Returns "" when it was closed."""
    try:
        return picker(*args, **kwargs)
    except RuntimeError as exc:
        _log_error(wf, user, f"file picker error: {exc}")
        theme.card_error("The Windows file window didn't open", str(exc), "Please try again.")
        return ""


def render_actions(wf, user: str, space: str) -> None:
    c1, c2, c3 = st.columns(3)
    lock_file = c1.button("Lock a file", icon=":material/lock:", width="stretch", key="lock_btn")
    lock_folder = c2.button("Lock a folder", icon=":material/folder:", width="stretch", key="lock_folder_btn")
    other = c3.button("Open a locked file", icon=":material/lock_open:", width="stretch", key="pick_locked")
    if lock_file:
        picked = _pick(wf, user, state.browse_file, "Choose a file to lock")
        if picked:
            _start_lock(wf, user, picked, space)
    if lock_folder:
        picked = _pick(wf, user, state.browse_folder, "Choose a folder to lock")
        if picked:
            _start_lock(wf, user, picked, space)
    if other:
        picked = _pick(wf, user, state.browse_file, "Choose a locked file", locked_only=True)
        if picked:
            listed = next((e["locked"] for e in state.user_locked_entries(wf, user)
                           if Path(e["locked"]) == Path(picked)), None)
            _start("unlock_folder" if _is_folder(Path(picked)) else "unlock", user, picked, space, listed)


def _name_html(name: str, meta: str, folder: bool) -> str:
    ext = Path(name).suffix.lstrip(".").lower()
    label, tone = (ext or "file")[:4].upper(), _KINDS.get(ext, "grey")
    if folder:
        label, tone = icons.svg("folder", 24), "amber"
    return (
        f'<div class="fv-file"><div class="fv-tile fv-tile-{tone}" aria-hidden="true">{label if folder else html.escape(label)}</div>'
        f'<div class="fv-file-text"><div class="fv-file-title">{html.escape(name)}</div>'
        f'<div class="fv-file-meta">{html.escape(meta)}</div></div></div>'
    )


def _open_text(watched) -> str:
    if watched is None:
        return "Unlocked. Anyone using this laptop can open it."
    what, why = watched
    if what == WAITING:
        return "Closed. It locks as soon as its program lets go of it."
    if what == PROBLEM:
        return f"It could not be locked by itself. {why}"
    return "Open now. It locks by itself when you close it."


def render_open_row(wf, user: str, entry: dict, idx: int) -> None:
    path = Path(entry["path"])
    watched = wf.auto.state(path)
    with st.container(key=f"fv_row_open_{idx}"):
        info, main, more = st.columns([6, 2, 0.7], vertical_alignment="center")
        info.markdown(_name_html(path.name, _open_text(watched), path.is_dir()),
                      unsafe_allow_html=True)
        if main.button("Lock now" if watched else "Lock again", width="stretch", key=f"relock_{idx}"):
            _lock_now(wf, user, entry)
        with more.popover("", icon=":material/more_horiz:", key=f"more_open_{idx}", help="More options"):
            st.caption(str(Path(entry.get("original", path)).parent))
            if st.button("Leave it unlocked", icon=":material/close:", width="stretch", key=f"forget_{idx}",
                         help="Puts it back where it was. Anyone using this laptop can open it then."):
                _leave_unlocked(wf, user, entry)


def render_locked_row(user: str, entry: dict, idx: int) -> None:
    locked, name, space = Path(entry["locked"]), Path(entry["original"]).name, state.entry_space(entry)
    exists, folder = locked.is_file(), _is_folder(locked)
    meta = (f"Locked {entry['when'].split(',')[0]}, {_size(locked)}" if exists
            else "Not found. It was moved, renamed or deleted.")
    with st.container(key=f"fv_row_locked_{idx}"):
        info, main, more = st.columns([6, 2, 0.7], vertical_alignment="center")
        info.markdown(_name_html(name, meta, folder), unsafe_allow_html=True)
        if not exists:
            if main.button("Remove", width="stretch", key=f"drop_{idx}", help="Takes it off this list only"):
                state.remove_locked_entry(entry["locked"])
                st.rerun()
            return
        if main.button("Unlock", width="stretch", key=f"unlock_{idx}"):
            _start("unlock_folder" if folder else "unlock", user, locked, space, entry["locked"])
        with more.popover("", icon=":material/more_horiz:", key=f"more_{idx}", help="More options"):
            st.caption(str(locked.parent))
            target = next(s for s in state.SPACES if s != space)
            if st.button(f"Move to {target}", icon=":material/swap_horiz:", width="stretch", key=f"move_{idx}"):
                state.move_entry(entry, target)
                st.rerun()


def show_flash() -> None:
    flash = state.pop_flash()
    if flash:
        theme.card_success(flash[1], flash[2])


def finish(wf, user: str, opened: list, drawn: list) -> None:
    """Call it at the end of a page with files: shows the face check, or waits for a file to lock."""
    modal = st.session_state.get("_fv_modal")
    if isinstance(modal, dict) and modal.get("action") in ("lock", "unlock", "lock_folder", "unlock_folder"):
        _open_dialog(wf, modal)
    elif "_fv_view" in st.session_state:
        _open_viewer(wf, st.session_state["_fv_view"])
    elif opened:
        _refresh_when_changed(wf, user, drawn)


def signature(wf, user: str) -> list:
    """What the page shows about unlocked files. When it changes, the page is drawn again."""
    return [(e["path"], wf.auto.state(e["path"])) for e in state.file_lists(wf, user)[1]]


def render(wf) -> None:
    user = state.ensure_valid_active_user(wf)
    locked, opened = state.file_lists(wf, user)
    drawn = signature(wf, user)
    space = st.session_state.get("space", state.SPACES[0])

    theme.page_header("Lock and unlock", "Locking is instant. Unlocking asks for your face.")
    show_flash()
    render_actions(wf, user, space)

    with st.container(key="fv_panel"):
        mine = [e for e in locked if state.entry_space(e) == space]
        left, right = st.columns([3, 2], vertical_alignment="center")
        left.segmented_control(
            "Show", state.SPACES, default=state.SPACES[0], required=True, key="space",
            label_visibility="collapsed",
            format_func=lambda s: f"{s} ({sum(state.entry_space(e) == s for e in locked)})",
        )
        query = ""
        if len(mine) >= SEARCH_FROM:
            query = right.text_input("Search", placeholder="Search by name", icon=":material/search:",
                                     key="file_search", label_visibility="collapsed").strip().lower()

        open_here = [e for e in opened if state.entry_space(e) == space]
        for idx, entry in enumerate(open_here):
            render_open_row(wf, user, entry, idx)
        shown = [e for e in mine if query in Path(e["original"]).name.lower()]
        for idx, entry in enumerate(shown):
            render_locked_row(user, entry, idx)

        if not mine and not open_here:
            theme.empty(f"No {space.lower()} files locked yet",
                        "Press Lock a file and choose any document, photo or video.")
        elif query and not shown:
            theme.empty(f"Nothing is called “{query}”", "Try a shorter word.")

    finish(wf, user, opened, drawn)
