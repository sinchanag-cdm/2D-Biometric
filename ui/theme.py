"""FaceLock look and feel: colors, fonts and small reusable widgets.

Every color is a (light mode, dark mode) pair, the way CustomTkinter expects.
Change the colors here and the whole app follows.
"""
import sys
from pathlib import Path

import customtkinter as ctk

APP_NAME = "FaceLock"
TAGLINE = "Secure face vault"
SETTINGS_FILE = Path("data") / "appearance.txt"

# ---------------------------------------------------------------- colors
BG = ("#F4F6FB", "#0B1120")            # window background
CARD = ("#FFFFFF", "#111827")          # cards and panels
CARD_ALT = ("#F8FAFC", "#0F172A")      # rows inside cards
BORDER = ("#E2E8F0", "#1F2937")
TEXT = ("#0F172A", "#F1F5F9")
MUTED = ("#64748B", "#94A3B8")

PRIMARY = ("#4F46E5", "#6366F1")       # indigo
PRIMARY_HOVER = ("#4338CA", "#4F46E5")
PRIMARY_SOFT = ("#EEF2FF", "#1E1B4B")  # light indigo fill for secondary buttons
PRIMARY_SOFT_HOVER = ("#E0E7FF", "#312E81")
PRIMARY_SOFT_TEXT = ("#4338CA", "#C7D2FE")

SUCCESS = ("#059669", "#10B981")
SUCCESS_HOVER = ("#047857", "#059669")
SUCCESS_SOFT = ("#ECFDF5", "#052E22")
DANGER = ("#DC2626", "#F87171")
DANGER_SOFT = ("#FEF2F2", "#3B0D0D")
WARNING = ("#D97706", "#FBBF24")
WARNING_SOFT = ("#FFFBEB", "#3A2A05")

SIDEBAR = "#0F172A"                    # navy in both modes
SIDEBAR_ACTIVE = "#1E293B"
SIDEBAR_HOVER = "#172033"
SIDEBAR_TEXT = "#CBD5E1"
SIDEBAR_MUTED = "#64748B"
ACCENT = "#818CF8"

# older names, still used by a few labels
GREEN, RED, GREY = SUCCESS, DANGER, MUTED

# ---------------------------------------------------------------- fonts
FAMILY = "Segoe UI" if sys.platform.startswith("win") else None
MONO = "Consolas" if sys.platform.startswith("win") else "DejaVu Sans Mono"


def font(size=13, weight="normal", mono=False):
    family = MONO if mono else FAMILY
    if family:
        return ctk.CTkFont(family=family, size=size, weight=weight)
    return ctk.CTkFont(size=size, weight=weight)


# ---------------------------------------------------------------- appearance
def load_appearance() -> str:
    try:
        mode = SETTINGS_FILE.read_text().strip()
        return mode if mode in ("Light", "Dark", "System") else "Light"
    except OSError:
        return "Light"


def save_appearance(mode: str):
    SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS_FILE.write_text(mode)
    ctk.set_appearance_mode(mode)


# ---------------------------------------------------------------- widgets
def card(master, **kw):
    kw.setdefault("fg_color", CARD)
    kw.setdefault("corner_radius", 14)
    kw.setdefault("border_width", 1)
    kw.setdefault("border_color", BORDER)
    return ctk.CTkFrame(master, **kw)


def button(master, text, command=None, kind="primary", **kw):
    """kind: primary, secondary, success, danger, ghost."""
    styles = {
        "primary": dict(fg_color=PRIMARY, hover_color=PRIMARY_HOVER, text_color="#FFFFFF"),
        "secondary": dict(fg_color=PRIMARY_SOFT, hover_color=PRIMARY_SOFT_HOVER,
                          text_color=PRIMARY_SOFT_TEXT),
        "success": dict(fg_color=SUCCESS, hover_color=SUCCESS_HOVER, text_color="#FFFFFF"),
        "danger": dict(fg_color=DANGER_SOFT, hover_color=("#FEE2E2", "#4C1111"),
                       text_color=DANGER),
        "ghost": dict(fg_color="transparent", hover_color=CARD_ALT, text_color=MUTED,
                      border_width=1, border_color=BORDER),
    }
    opts = dict(styles[kind], corner_radius=10, height=36, font=font(13, "bold"))
    opts.update(kw)
    return ctk.CTkButton(master, text=text, command=command, **opts)


def pill(master, text, color, soft):
    """Small rounded status tag, e.g. 'Locked' or 'Open now'."""
    return ctk.CTkLabel(master, text=f"  {text}  ", fg_color=soft, text_color=color,
                        corner_radius=10, height=22, font=font(11, "bold"))


def page_header(master, title, subtitle=""):
    head = ctk.CTkFrame(master, fg_color="transparent")
    head.pack(fill="x", padx=28, pady=(24, 14))
    left = ctk.CTkFrame(head, fg_color="transparent")
    left.pack(side="left", anchor="w")
    head.title_label = ctk.CTkLabel(left, text=title, font=font(26, "bold"), text_color=TEXT,
                                    anchor="w")
    head.title_label.pack(anchor="w")
    if subtitle:
        ctk.CTkLabel(left, text=subtitle, font=font(13), text_color=MUTED,
                     anchor="w").pack(anchor="w")
    return head


def section_title(master, text, sub="", last=False):
    """Bold title with an optional grey line under it. last=True adds bottom space."""
    bottom = 18 if last else 0
    ctk.CTkLabel(master, text=text, font=font(15, "bold"), text_color=TEXT,
                 anchor="w").pack(anchor="w", padx=20, pady=(16, 0 if sub else bottom))
    if sub:
        ctk.CTkLabel(master, text=sub, font=font(12), text_color=MUTED, anchor="w",
                     justify="left").pack(anchor="w", padx=20, pady=(2, bottom))


def stat_tile(master, label, value, color):
    tile = card(master)
    ctk.CTkFrame(tile, width=4, height=40, fg_color=color, corner_radius=2).pack(
        side="left", padx=(14, 0), pady=16)
    box = ctk.CTkFrame(tile, fg_color="transparent")
    box.pack(side="left", padx=14, pady=12)
    num = ctk.CTkLabel(box, text=str(value), font=font(24, "bold"), text_color=TEXT, anchor="w")
    num.pack(anchor="w")
    ctk.CTkLabel(box, text=label, font=font(12), text_color=MUTED, anchor="w").pack(anchor="w")
    return tile, num


def file_badge(master, name, folder):
    """Colored square showing the file type (PDF, DOCX, DIR ...)."""
    if folder:
        text, color = "DIR", ("#D97706", "#FBBF24")
    else:
        ext = Path(name).suffix.lstrip(".").upper()[:4] or "FILE"
        text = ext
        palette = {
            "PDF": ("#DC2626", "#F87171"), "DOC": ("#2563EB", "#60A5FA"),
            "DOCX": ("#2563EB", "#60A5FA"), "XLS": ("#059669", "#34D399"),
            "XLSX": ("#059669", "#34D399"), "CSV": ("#059669", "#34D399"),
            "PPT": ("#EA580C", "#FB923C"), "PPTX": ("#EA580C", "#FB923C"),
            "JPG": ("#9333EA", "#C084FC"), "JPEG": ("#9333EA", "#C084FC"),
            "PNG": ("#9333EA", "#C084FC"), "ZIP": ("#475569", "#94A3B8"),
        }
        color = palette.get(ext, PRIMARY)
    return ctk.CTkLabel(master, text=text, width=48, height=48, corner_radius=12,
                        fg_color=PRIMARY_SOFT if not folder else WARNING_SOFT,
                        text_color=color, font=font(11 if len(text) > 3 else 12, "bold"))


def action_card(master, icon, title, text, command, color, soft, shortcut=""):
    """Big clickable card for the most-used actions (whole card is the button)."""
    tile = card(master, corner_radius=16)
    body = ctk.CTkFrame(tile, fg_color="transparent")
    body.pack(fill="both", expand=True, padx=14, pady=14)
    icon_lbl = ctk.CTkLabel(body, text=icon, width=46, height=46, corner_radius=12, fg_color=soft,
                            text_color=color, font=font(20))
    icon_lbl.pack(side="left", anchor="n")
    words = ctk.CTkFrame(body, fg_color="transparent")
    words.pack(side="left", fill="x", expand=True, padx=(12, 0))
    top = ctk.CTkFrame(words, fg_color="transparent")
    top.pack(fill="x")
    ctk.CTkLabel(top, text=title, font=font(15, "bold"), text_color=TEXT,
                 anchor="w").pack(side="left")
    if shortcut:
        ctk.CTkLabel(top, text=f" {shortcut} ", font=font(10, "bold"), text_color=MUTED,
                     fg_color=CARD_ALT, corner_radius=6, height=20).pack(side="right")
    ctk.CTkLabel(words, text=text, font=font(12), text_color=MUTED, anchor="w",
                 justify="left", wraplength=200).pack(anchor="w")

    def enter(_):
        tile.configure(border_color=color)

    def leave(_):
        tile.configure(border_color=BORDER)

    widgets = [tile, body, icon_lbl, words, top] + list(words.winfo_children()) + list(top.winfo_children())
    for w in widgets:
        w.bind("<Button-1>", lambda _e: command())
        w.bind("<Enter>", enter)
        w.bind("<Leave>", leave)
        try:
            w.configure(cursor="hand2")
        except Exception:
            pass
    return tile


def greeting() -> str:
    from datetime import datetime
    hour = datetime.now().hour
    return "Good morning" if hour < 12 else ("Good afternoon" if hour < 17 else "Good evening")


# ---------------------------------------------------------------- small saved settings
def load_pref(name: str, default: str) -> str:
    try:
        return (Path("data") / f"{name}.txt").read_text().strip() or default
    except OSError:
        return default


def save_pref(name: str, value: str):
    Path("data").mkdir(parents=True, exist_ok=True)
    (Path("data") / f"{name}.txt").write_text(value)


# ---------------------------------------------------------------- file types
CATEGORIES = [            # (name, sidebar icon, extensions)
    ("Documents", "📄", {"pdf", "doc", "docx", "txt", "rtf", "odt", "md", "xls", "xlsx", "csv",
                         "ods", "ppt", "pptx", "odp", "json", "xml", "html"}),
    ("Images", "🖼", {"jpg", "jpeg", "png", "gif", "bmp", "webp", "heic", "tif", "tiff", "svg",
                      "ico", "raw"}),
    ("Videos", "🎬", {"mp4", "mov", "avi", "mkv", "wmv", "webm", "m4v", "flv", "3gp"}),
    ("Audio", "🎵", {"mp3", "wav", "m4a", "aac", "flac", "ogg", "wma", "opus"}),
    ("Folders", "📁", set()),
    ("Other", "🗃", set()),
]


def category_of(name: str, folder: bool) -> str:
    if folder:
        return "Folders"
    ext = Path(name).suffix.lstrip(".").lower()
    for cat, _icon, exts in CATEGORIES:
        if ext in exts:
            return cat
    return "Other"
