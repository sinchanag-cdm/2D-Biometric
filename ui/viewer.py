"""The pop-up that shows an unlocked picture, PDF, video, sound, text or Office file on the same page.

The content comes straight from the locked file into memory: it is never written to the disk, and
the locked file stays locked. Pictures, pages and text are sent inside the page itself. Video and
sound go through Streamlit's media address, where ui/serve.py tells the browser not to keep them.
"""
import base64
import html
import io
from pathlib import Path

import streamlit as st

from ui import office_view, theme

PICTURES = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp"}
VIDEOS = {".mp4": "video/mp4", ".m4v": "video/mp4", ".webm": "video/webm", ".mov": "video/mp4"}
SOUNDS = {".mp3": "audio/mpeg", ".wav": "audio/wav", ".m4a": "audio/mp4", ".aac": "audio/aac",
          ".ogg": "audio/ogg", ".opus": "audio/ogg", ".flac": "audio/flac"}
TEXTS = {".txt", ".md", ".csv", ".log", ".json", ".xml", ".ini", ".py", ".java", ".c", ".cpp", ".js", ".css", ".sql"}
MAX_BYTES = 300 * 1024 * 1024       # bigger files open in their program
MAX_TEXT = 500_000                  # characters
WIDEST = 2000                       # pixels; photos are made smaller than this for the screen


def can_show(name: str, locked: Path) -> bool:
    kind = Path(name).suffix.lower()
    known = kind in PICTURES or kind in VIDEOS or kind in SOUNDS or kind in TEXTS or kind in office_view.KINDS or kind == ".pdf"
    try:
        return known and locked.stat().st_size <= MAX_BYTES
    except OSError:
        return False


def _img(data: bytes, mime: str, alt: str, cls: str = "") -> None:
    st.markdown(f'<div class="fv-view {cls}"><img alt="{html.escape(alt)}" '
                f'src="data:{mime};base64,{base64.b64encode(data).decode()}"></div>', unsafe_allow_html=True)


def _jpeg(picture) -> bytes:
    out = io.BytesIO()
    picture.convert("RGB").save(out, "JPEG", quality=88)
    return out.getvalue()


def _picture(name: str, data: bytes) -> None:
    from PIL import Image, ImageOps

    picture = Image.open(io.BytesIO(data))
    if getattr(picture, "is_animated", False):
        _img(data, Image.MIME[picture.format], name)
        return
    picture = ImageOps.exif_transpose(picture)           # phone photos say which side is up
    picture.thumbnail((WIDEST, WIDEST))
    if picture.mode in ("RGBA", "LA", "P"):
        out = io.BytesIO()
        picture.convert("RGBA").save(out, "PNG")
        _img(out.getvalue(), "image/png", name)
    else:
        _img(_jpeg(picture), "image/jpeg", name)


def _pdf(name: str, data: bytes) -> None:
    import pypdfium2

    document = pypdfium2.PdfDocument(data)
    try:
        count = len(document)
        number = min(st.session_state.get("fv_page", 1), count)
        page = document[number - 1]
        _img(_jpeg(page.render(scale=min(3.0, 1500 / page.get_width())).to_pil()), "image/jpeg",
             f"{name}, page {number}", "is-page")
    finally:
        document.close()
    if count > 1:
        before, where, after = st.columns([1, 2, 1], vertical_alignment="center")
        before.button("Previous", icon=":material/chevron_left:", width="stretch", disabled=number == 1,
                      key="fv_page_before", on_click=_turn_to, args=(number - 1,))
        where.markdown(f'<div class="fv-page-no">Page {number} of {count}</div>', unsafe_allow_html=True)
        after.button("Next", icon=":material/chevron_right:", width="stretch", disabled=number == count,
                     key="fv_page_after", on_click=_turn_to, args=(number + 1,))


def _turn_to(number: int) -> None:
    st.session_state["fv_page"] = number


def _text(data: bytes) -> None:
    for encoding in ("utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig", "cp1252", "latin-1"):
        try:
            text = data.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    # A blank line would end the HTML block for Markdown, so line ends are written as &#10;
    shown = html.escape(text[:MAX_TEXT]).replace("\r\n", "\n").replace("\r", "\n").replace("\n", "&#10;")
    st.markdown(f'<div class="fv-view"><div class="fv-text" tabindex="0">{shown}</div></div>', unsafe_allow_html=True)
    if len(text) > MAX_TEXT:
        st.caption("This is the first part. Open it in its usual program to see all of it.")


def _content(name: str, data: bytes) -> None:
    kind = Path(name).suffix.lower()
    if kind in PICTURES:
        _picture(name, data)
    elif kind == ".pdf":
        _pdf(name, data)
    elif kind in TEXTS:
        _text(data)
    elif kind in office_view.KINDS:
        st.markdown(f'<div class="fv-view"><div class="fv-office" tabindex="0">{office_view.to_html(kind, data)}</div></div>'
                    .replace("\n", " "), unsafe_allow_html=True)
        st.caption("This shows what is in the file. The layout can look different in its usual program.")
    else:
        st.markdown('<div class="fv-view"></div>', unsafe_allow_html=True)
        if kind in VIDEOS:
            st.video(data, format=VIDEOS[kind])
        else:
            st.audio(data, format=SOUNDS[kind])


def show(name: str, data: bytes, on_close, in_program) -> None:
    """on_close() when the pop-up was closed. in_program() unlocks it and opens its usual program."""
    def _closed() -> None:
        st.session_state.pop("fv_page", None)
        on_close()

    @st.dialog(name, width="large", on_dismiss=_closed)
    def _dialog() -> None:
        try:
            _content(name, data)
        except Exception:                   # a damaged file, or a PDF with its own password
            st.markdown('<div class="fv-view"></div>', unsafe_allow_html=True)
            theme.card_info("FaceVault can't show this file here", "Open it in its usual program instead.")
        program, close = st.columns(2)
        if program.button("Open in its usual program", icon=":material/open_in_new:", width="stretch",
                          key="fv_view_program", help="Use this to change, print or copy it. "
                                                      "It locks again when you close it there."):
            try:
                in_program()
            except Exception as exc:
                theme.card_error(f"{name} could not be opened", str(exc))
            else:
                st.session_state.pop("fv_page", None)
                st.rerun()
        if close.button("Close and lock", type="primary", icon=":material/lock:", width="stretch", key="fv_view_close"):
            _closed()
            st.rerun()

    _dialog()
