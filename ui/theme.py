"""FaceVault design system: Light & Dark tokens, typography, cards, status chips, and banners."""
import html
from pathlib import Path
from typing import Iterable

import streamlit as st

from ui import icons

_THEMES = {
    "light": {
        "bg": "#EEF2FB",
        "sidebar": "#FFFFFF",
        "card": "#ffffff",
        "card_alt": "#F1F5FD",
        "border": "rgba(15, 23, 42, 0.12)",
        "border_strong": "rgba(15, 23, 42, 0.24)",
        "text": "#14213D",
        "muted": "#52607F",
        "accent": "#1F4FD8",
        "accent_hover": "#1740B5",
        "accent_ink": "#ffffff",
        "ice": "#1F4FD8",
        "ok": "#047857",
        "ok_bg": "rgba(16, 185, 129, 0.12)",
        "ok_border": "rgba(5, 150, 105, 0.35)",
        "err": "#b91c1c",
        "err_bg": "rgba(239, 68, 68, 0.10)",
        "err_border": "rgba(220, 38, 38, 0.35)",
        "warn": "#b45309",
        "warn_bg": "rgba(245, 158, 11, 0.12)",
        "warn_border": "rgba(217, 119, 6, 0.38)",
        "info_bg": "#E8EFFF",
        "info_border": "rgba(31, 79, 216, 0.22)",
        "input_bg": "#ffffff",
        "shadow": "none",
        "line": "#E3E9F6",
        "tint": "#DCE7FF",
        "tint_hover": "#D0DEFF",
        "tint_ink": "#1740B5",
        "nav": "#3B4866",
        "open_row": "#E9FAF2",
        "done": "#D1FAE5",
        "tile_red": "#FEE2E2; color: #B91C1C",
        "tile_blue": "#DBEAFE; color: #1D4ED8",
        "tile_green": "#DCFCE7; color: #166534",
        "tile_orange": "#FFEDD5; color: #B93A0B",
        "tile_teal": "#CFFAFE; color: #0E7490",
        "tile_violet": "#EDE9FE; color: #6D28D9",
        "tile_amber": "#FEF3C7; color: #92400E",
        "tile_grey": "#E8EAF3; color: #475569",
    },
    "dark": {
        "bg": "#0E1628",
        "sidebar": "#131E36",
        "card": "#18243F",
        "card_alt": "#1F2D4D",
        "border": "rgba(163, 184, 224, 0.18)",
        "border_strong": "rgba(163, 184, 224, 0.34)",
        "text": "#EAF0FF",
        "muted": "#A7B6D6",
        "accent": "#3B6BEA",
        "accent_hover": "#4C7BF5",
        "accent_ink": "#ffffff",
        "ice": "#9DBBFF",
        "ok": "#4ADE9C",
        "ok_bg": "rgba(52, 211, 153, 0.14)",
        "ok_border": "rgba(52, 211, 153, 0.36)",
        "err": "#FF9C94",
        "err_bg": "rgba(248, 113, 113, 0.14)",
        "err_border": "rgba(248, 113, 113, 0.38)",
        "warn": "#FBC25C",
        "warn_bg": "rgba(251, 191, 36, 0.13)",
        "warn_border": "rgba(251, 191, 36, 0.36)",
        "info_bg": "#21345F",
        "info_border": "rgba(125, 162, 255, 0.34)",
        "input_bg": "#101A30",
        "shadow": "none",
        "line": "#26365B",
        "tint": "#25396A",
        "tint_hover": "#2E467F",
        "tint_ink": "#B9CEFF",
        "nav": "#C3CFE8",
        "open_row": "#173A36",
        "done": "#173A36",
        "tile_red": "#4A2433; color: #FFB4AC",
        "tile_blue": "#233E73; color: #B4CDFF",
        "tile_green": "#1B4238; color: #8FE3B4",
        "tile_orange": "#4B3026; color: #FFBF97",
        "tile_teal": "#1B3F58; color: #9BDCF5",
        "tile_violet": "#392F66; color: #CFC1FF",
        "tile_amber": "#493A1D; color: #FBD27A",
        "tile_grey": "#2A3756; color: #C3CFE8",
    },
}

_BASE_CSS = """
:root {{
  --fv-bg: {bg};
  --fv-sidebar: {sidebar};
  --fv-card: {card};
  --fv-card-alt: {card_alt};
  --fv-border: {border};
  --fv-border-strong: {border_strong};
  --fv-text: {text};
  --fv-muted: {muted};
  --fv-accent: {accent};
  --fv-accent-hover: {accent_hover};
  --fv-accent-ink: {accent_ink};
  --fv-ice: {ice};
  --fv-ok: {ok};
  --fv-ok-bg: {ok_bg};
  --fv-ok-border: {ok_border};
  --fv-err: {err};
  --fv-err-bg: {err_bg};
  --fv-err-border: {err_border};
  --fv-warn: {warn};
  --fv-warn-bg: {warn_bg};
  --fv-warn-border: {warn_border};
  --fv-info-bg: {info_bg};
  --fv-info-border: {info_border};
  --fv-input-bg: {input_bg};
  --fv-shadow: {shadow};
  --fv-line: {line};
  --fv-tint: {tint};
  --fv-tint-hover: {tint_hover};
  --fv-tint-ink: {tint_ink};
  --fv-nav: {nav};
}}


/* App & sidebar surfaces */
[data-testid="stAppViewContainer"] {{
  background: var(--fv-bg);
  color: var(--fv-text);
}}
[data-testid="stHeader"] {{
  background: transparent;
}}
[data-testid="stSidebar"] {{
  background: var(--fv-sidebar);
  border-right: 1px solid var(--fv-border);
}}
[data-testid="stSidebar"] * {{
  color: var(--fv-nav);
}}
.block-container {{
  padding: 2rem 2.2rem 3rem !important;
  padding-bottom: 3rem;
  max-width: 1120px;
}}

h1, h2, h3, h4, .fv-title {{
  color: var(--fv-text) !important;
  letter-spacing: -0.015em;
}}

/* Inputs & widgets */
[data-testid="stTextInput"] input,
[data-testid="stSelectbox"] div[data-baseweb="select"] > div,
[data-testid="stDateInput"] input {{
  background: var(--fv-input-bg) !important;
  color: var(--fv-text) !important;
  border-color: var(--fv-border-strong) !important;
  border-radius: 10px !important;
}}
[data-testid="stTextInput"] label,
[data-testid="stSelectbox"] label,
[data-testid="stCheckbox"] label,
[data-testid="stRadio"] label {{
  color: var(--fv-text) !important;
}}

/* Buttons */
button[kind="primary"], button[data-testid="stBaseButton-primary"] {{
  background: var(--fv-accent) !important;
  border: 0 !important;
  border-radius: 10px !important;
  font-weight: 600 !important;
  transition: transform .12s ease, background .15s ease;
}}
button[kind="primary"] p, button[data-testid="stBaseButton-primary"] p,
button[kind="primary"] span, button[data-testid="stBaseButton-primary"] span {{
  color: var(--fv-accent-ink) !important;
}}
button[kind="primary"]:hover, button[data-testid="stBaseButton-primary"]:hover {{
  background: var(--fv-accent-hover) !important;
  transform: translateY(-1px);
}}
button[kind="secondary"], button[data-testid="stBaseButton-secondary"] {{
  background: var(--fv-card) !important;
  color: var(--fv-text) !important;
  border-radius: 10px !important;
  border: 1px solid var(--fv-border-strong) !important;
}}
button[kind="secondary"] p, button[data-testid="stBaseButton-secondary"] p {{
  color: var(--fv-text) !important;
}}
button[kind="secondary"]:hover, button[data-testid="stBaseButton-secondary"]:hover {{
  border-color: var(--fv-accent) !important;
}}
button[kind="secondary"]:hover p, button[data-testid="stBaseButton-secondary"]:hover p {{
  color: var(--fv-accent) !important;
}}
button:focus-visible {{
  outline: 2px solid var(--fv-accent) !important;
  outline-offset: 2px !important;
}}

/* Tabs */
[data-baseweb="tab-highlight"] {{
  background-color: var(--fv-accent) !important;
}}
button[role="tab"] p {{
  color: var(--fv-muted) !important;
  font-weight: 600;
}}
button[role="tab"][aria-selected="true"] p {{
  color: var(--fv-accent) !important;
}}

/* Cards & containers */
[data-testid="stVerticalBlockBorderWrapper"] {{
  background: var(--fv-card);
  border-radius: 14px !important;
  border: 1px solid var(--fv-border) !important;
  box-shadow: var(--fv-shadow);
}}
[data-testid="stExpander"] {{
  background: var(--fv-card);
  border-radius: 12px !important;
  border: 1px solid var(--fv-border) !important;
}}
[data-testid="stAlert"] {{
  border-radius: 12px !important;
}}

/* Camera preview */
[data-testid="stImage"] {{
  display: flex;
  justify-content: center;
}}
[data-testid="stImage"] img {{
  border-radius: 18px;
  border: 2px solid var(--fv-accent);
  box-shadow: 0 0 0 6px var(--fv-info-bg);
}}

/* Sidebar navigation rows (scoped strictly to sidebar nav container) */
[data-testid="stSidebar"] .st-key-fv_sidebar_nav {{
  display: flex !important;
  flex-direction: column !important;
  gap: 4px !important;
  width: 100% !important;
  padding: 0 !important;
  margin: 0 !important;
}}
[data-testid="stSidebar"] .st-key-fv_sidebar_nav [data-testid="stElementContainer"],
[data-testid="stSidebar"] .st-key-fv_sidebar_nav [data-testid="stButton"] {{
  width: 100% !important;
  margin: 0 !important;
}}
[data-testid="stSidebar"] .st-key-fv_sidebar_nav button {{
  display: flex !important;
  align-items: center !important;
  justify-content: flex-start !important;
  text-align: left !important;
  width: 100% !important;
  height: 46px !important;
  min-height: 46px !important;
  padding: 0 12px !important;
  margin: 0 !important;
  box-sizing: border-box !important;
  background: transparent !important;
  border: 0 !important;
  box-shadow: none !important;
  border-radius: 12px !important;
  color: var(--fv-nav) !important;
  font-weight: 500 !important;
  transition: background .15s ease, color .15s ease;
}}
[data-testid="stSidebar"] .st-key-fv_sidebar_nav button > div {{
  display: flex !important;
  align-items: center !important;
  justify-content: flex-start !important;
  gap: 12px !important;
  width: 100% !important;
  margin: 0 !important;
}}
[data-testid="stSidebar"] .st-key-fv_sidebar_nav button [data-testid="stIconMaterial"] {{
  width: 20px !important;
  min-width: 20px !important;
  height: 20px !important;
  display: inline-flex !important;
  align-items: center !important;
  justify-content: center !important;
  font-size: 19px !important;
  line-height: 1 !important;
  margin: 0 !important;
  color: var(--fv-nav) !important;
}}
[data-testid="stSidebar"] .st-key-fv_sidebar_nav button [data-testid="stMarkdownContainer"],
[data-testid="stSidebar"] .st-key-fv_sidebar_nav button p {{
  margin: 0 !important;
  text-align: left !important;
  color: var(--fv-nav) !important;
  font-weight: 500 !important;
  line-height: 1.25 !important;
}}
[data-testid="stSidebar"] .st-key-fv_sidebar_nav button:hover {{
  background: rgba(148, 163, 184, 0.12) !important;
}}
[data-testid="stSidebar"] .st-key-fv_sidebar_nav [class*="st-key-fv_nav_active_"] button {{
  background: var(--fv-tint) !important;
  color: var(--fv-tint-ink) !important;
  font-weight: 600 !important;
}}
[data-testid="stSidebar"] .st-key-fv_sidebar_nav [class*="st-key-fv_nav_active_"] button [data-testid="stIconMaterial"],
[data-testid="stSidebar"] .st-key-fv_sidebar_nav [class*="st-key-fv_nav_active_"] button p {{
  color: var(--fv-tint-ink) !important;
  font-weight: 600 !important;
}}
[data-testid="stSidebar"] .st-key-fv_sidebar_nav [class*="st-key-fv_nav_active_"] button:hover {{
  background: var(--fv-tint) !important;
}}

/* Page Header */
.fv-page-head {{
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 1rem;
  flex-wrap: wrap;
  margin-bottom: 1rem;
}}
.fv-page-head h1 {{
  font-size: 1.95rem;
  margin: 0;
  padding: 0;
  font-weight: 700;
}}
.fv-page-head p {{
  margin: 0.3rem 0 0;
  color: var(--fv-muted);
  font-size: 0.95rem;
}}

/* Badges */
.fv-badge {{
  display: inline-flex;
  align-items: center;
  gap: 0.38rem;
  padding: 0.24rem 0.65rem;
  border-radius: 999px;
  font-size: 0.78rem;
  font-weight: 600;
  border: 1px solid transparent;
  white-space: nowrap;
}}
.fv-badge-ok {{ background: var(--fv-ok-bg); color: var(--fv-ok); border-color: var(--fv-ok-border); }}
.fv-badge-err {{ background: var(--fv-err-bg); color: var(--fv-err); border-color: var(--fv-err-border); }}
.fv-badge-warn {{ background: var(--fv-warn-bg); color: var(--fv-warn); border-color: var(--fv-warn-border); }}
.fv-badge-info {{ background: var(--fv-info-bg); color: var(--fv-ice); border-color: var(--fv-info-border); }}
.fv-badge-neutral {{ background: var(--fv-card-alt); color: var(--fv-muted); border-color: var(--fv-border); }}

/* Metrics */
.fv-metrics {{
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  gap: 0.85rem;
  margin: 0.6rem 0 1.2rem;
}}
.fv-metric {{
  background: var(--fv-card);
  border: 1px solid var(--fv-border);
  border-radius: 14px;
  padding: 0.9rem 1rem;
  box-shadow: var(--fv-shadow);
}}
.fv-metric-label {{
  font-size: 0.78rem;
  color: var(--fv-muted);
  font-weight: 600;
}}
.fv-metric-val {{
  font-size: 1.55rem;
  font-weight: 700;
  color: var(--fv-text);
  margin-top: 0.2rem;
  line-height: 1.15;
}}
.fv-metric-sub {{
  font-size: 0.8rem;
  color: var(--fv-muted);
  margin-top: 0.2rem;
}}

/* Step pills */
.fv-steps {{
  display: flex;
  align-items: center;
  gap: 0.5rem;
  flex-wrap: wrap;
  margin: 0.4rem 0 1rem;
}}
.fv-step {{
  display: inline-flex;
  align-items: center;
  gap: 0.45rem;
  padding: 0.35rem 0.75rem;
  border-radius: 999px;
  font-size: 0.82rem;
  font-weight: 600;
  border: 1px solid var(--fv-border);
  background: var(--fv-card);
  color: var(--fv-muted);
}}
.fv-step.is-active {{
  border-color: var(--fv-accent);
  background: var(--fv-info-bg);
  color: var(--fv-text);
}}
.fv-step.is-done {{
  border-color: var(--fv-ok-border);
  background: var(--fv-ok-bg);
  color: var(--fv-ok);
}}
.fv-step.is-err {{
  border-color: var(--fv-err-border);
  background: var(--fv-err-bg);
  color: var(--fv-err);
}}
.fv-step-dot {{
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: currentColor;
}}
.fv-step.is-active .fv-step-dot {{
  animation: fv-pulse 1.3s ease-in-out infinite;
}}

/* Liveness challenge callout */
.fv-challenge {{
  display: flex;
  align-items: center;
  gap: 1rem;
  padding: 1rem 1.2rem;
  border-radius: 16px;
  background: var(--fv-card);
  border: 1.5px solid var(--fv-accent);
  box-shadow: var(--fv-shadow);
  margin: 0.5rem 0 0.85rem;
}}
.fv-challenge-icon {{
  width: 52px;
  height: 52px;
  border-radius: 14px;
  display: grid;
  place-items: center;
  background: var(--fv-warn-bg);
  color: var(--fv-accent);
  flex: none;
}}
.fv-challenge-title {{
  font-size: 1.18rem;
  font-weight: 700;
  color: var(--fv-text);
  line-height: 1.2;
}}
.fv-challenge-sub {{
  font-size: 0.88rem;
  color: var(--fv-muted);
  margin-top: 0.2rem;
}}
.fv-countdown {{
  margin-left: auto;
  font-variant-numeric: tabular-nums;
  font-size: 1.1rem;
  font-weight: 700;
  padding: 0.35rem 0.7rem;
  border-radius: 10px;
  background: var(--fv-card-alt);
  color: var(--fv-accent);
  border: 1px solid var(--fv-border);
}}

/* Quality / hint banner */
.fv-hint {{
  display: flex;
  align-items: center;
  gap: 0.65rem;
  padding: 0.65rem 0.95rem;
  border-radius: 12px;
  margin-top: 0.5rem;
  font-size: 0.92rem;
  font-weight: 600;
}}
.fv-hint-ok {{ background: var(--fv-ok-bg); color: var(--fv-ok); border: 1px solid var(--fv-ok-border); }}
.fv-hint-warn {{ background: var(--fv-warn-bg); color: var(--fv-warn); border: 1px solid var(--fv-warn-border); }}
.fv-hint-info {{ background: var(--fv-info-bg); color: var(--fv-ice); border: 1px solid var(--fv-info-border); }}

/* Alert cards */
.fv-card-msg {{
  display: flex;
  gap: 0.9rem;
  align-items: flex-start;
  padding: 0.95rem 1.15rem;
  margin: 0.5rem 0 1rem;
  border-radius: 14px;
}}
.fv-card-ok {{
  background: var(--fv-ok-bg);
  border: 1px solid var(--fv-ok-border);
}}
.fv-card-err {{
  background: var(--fv-err-bg);
  border: 1px solid var(--fv-err-border);
}}
.fv-card-info {{
  background: var(--fv-info-bg);
  border: 1px solid var(--fv-info-border);
}}
.fv-card-warn {{
  background: var(--fv-warn-bg);
  border: 1px solid var(--fv-warn-border);
}}
.fv-card-title {{
  font-weight: 700;
  font-size: 1rem;
  color: var(--fv-text);
}}
.fv-card-detail {{
  font-size: 0.9rem;
  color: var(--fv-muted);
  margin-top: 0.18rem;
  word-break: break-word;
}}
.fv-check {{
  flex: none;
  width: 34px;
  height: 34px;
  border-radius: 50%;
  background: #047857;
  position: relative;
  animation: fv-pop .32s ease-out backwards;
}}
.fv-check::after {{
  content: "";
  position: absolute;
  left: 12px;
  top: 6px;
  width: 8px;
  height: 15px;
  border: solid #FFFFFF;
  border-width: 0 3px 3px 0;
  transform: rotate(45deg);
}}
.fv-icon-circle {{
  flex: none;
  width: 34px;
  height: 34px;
  border-radius: 50%;
  display: grid;
  place-items: center;
}}

/* Log table badges */
.fv-table-wrap {{
  overflow-x: auto;
  border-radius: 14px;
  border: 1px solid var(--fv-border);
  background: var(--fv-card);
  box-shadow: var(--fv-shadow);
  margin-bottom: 1rem;
}}
table.fv-table {{
  width: 100%;
  border-collapse: collapse;
  font-size: 0.9rem;
}}
table.fv-table th {{
  text-align: left;
  padding: 0.75rem 0.9rem;
  font-size: 0.76rem;
  color: var(--fv-muted);
  background: var(--fv-card-alt);
  border-bottom: 1px solid var(--fv-border);
}}
table.fv-table td {{
  padding: 0.72rem 0.9rem;
  color: var(--fv-text);
  border-bottom: 1px solid var(--fv-border);
  vertical-align: middle;
}}
table.fv-table tr:last-child td {{
  border-bottom: none;
}}

@keyframes fv-pop {{
  from {{ transform: scale(0.45); opacity: 0; }}
}}
@keyframes fv-pulse {{
  0%, 100% {{ opacity: 1; transform: scale(1); }}
  50% {{ opacity: 0.45; transform: scale(1.28); }}
}}
@media (prefers-reduced-motion: reduce) {{
  .fv-check, .fv-step.is-active .fv-step-dot {{ animation: none; }}
}}

/* Centered webcam modal (Light theme, single panel, fits 1366x768 without scrolling) */
[data-testid="stDialog"] > div {{
  width: min(600px, 94vw) !important;
  max-width: 94vw !important;
  margin: auto !important;
}}
[data-testid="stDialog"] [role="dialog"],
[data-testid="stDialog"] > div > div {{
  background: var(--fv-card) !important;
  color: var(--fv-text) !important;
  border-radius: 16px !important;
  width: 100% !important;
  max-width: 100% !important;
  max-height: 90vh !important;
  overflow-y: auto !important;
  box-sizing: border-box !important;
}}
[data-testid="stDialog"] [role="dialog"] {{
  border: 1px solid var(--fv-border-strong) !important;
  box-shadow: var(--fv-shadow) !important;
  padding-bottom: 0.9rem !important;
}}
[data-testid="stDialog"] button[aria-label="Close"],
[data-testid="stDialog"] button[aria-label="Close"] svg {{
  color: var(--fv-text) !important;
  fill: var(--fv-text) !important;
}}
[data-testid="stDialog"] [role="dialog"] > div,
[data-testid="stDialog"] [role="dialog"] [data-testid="stVerticalBlockBorderWrapper"] {{
  background: var(--fv-card) !important;
  color: var(--fv-text) !important;
}}
[data-testid="stDialog"] [role="dialog"] h1,
[data-testid="stDialog"] [role="dialog"] h2,
[data-testid="stDialog"] [role="dialog"] h3,
[data-testid="stDialog"] [role="dialog"] p,
[data-testid="stDialog"] [role="dialog"] span,
[data-testid="stDialog"] [role="dialog"] label,
[data-testid="stProgress"] p,
[data-testid="stProgress"] span,
[data-testid="stSpinner"] p,
[data-testid="stSpinner"] div {{
  color: var(--fv-text) !important;
}}
[data-testid="stDialog"] [data-testid="stImage"] img,
[data-testid="stDialog"] [data-testid="stFullScreenFrame"] img {{
  max-height: 360px !important;
  width: auto !important;
  margin: 0 auto !important;
  max-width: 100% !important;
  object-fit: contain !important;
}}
[data-testid="stDialog"] .fv-challenge {{
  margin: 0.25rem 0 0.55rem !important;
  padding: 0.7rem 0.95rem !important;
}}
[data-testid="stDialog"] .fv-hint {{
  margin-top: 0.4rem !important;
  padding: 0.5rem 0.75rem !important;
}}

/* The pop-up that shows a file */
.fv-view .fv-office {{
  width: 100%; max-height: 62vh; overflow: auto; padding: 1.2rem 1.4rem; border-radius: 10px;
  background: var(--fv-card-alt); color: var(--fv-text); line-height: 1.55; overflow-wrap: anywhere; text-align: left;
}}
.fv-office p {{ margin: 0 0 0.45rem; }}
.fv-office h3 {{ font-size: 1.1rem; margin: 0.9rem 0 0.4rem; padding: 0; }}
.fv-office table {{ border-collapse: collapse; margin: 0.4rem 0 0.9rem; }}
.fv-office td {{ border: 1px solid var(--fv-border); padding: 0.3rem 0.6rem; overflow-wrap: normal; }}
.fv-office img {{ display: block; margin: 0.5rem 0; }}
[data-testid="stDialog"]:has(.fv-view) > div {{ width: min(1060px, 94vw) !important; }}
[data-testid="stMarkdownContainer"]:has(> .fv-view) {{ margin-bottom: 0 !important; }}
.fv-view {{ display: grid; place-items: center; }}
.fv-view img {{ max-width: 100%; max-height: 64vh; border-radius: 10px; }}
.fv-view.is-page {{ max-height: 58vh; overflow: auto; background: var(--fv-card-alt); border-radius: 10px; padding: 10px; }}
.fv-view.is-page img {{ max-height: none; border-radius: 2px; }}
.fv-view .fv-text {{
  width: 100%; max-height: 62vh; overflow: auto; margin: 0; padding: 1rem 1.1rem; border-radius: 10px;
  background: var(--fv-card-alt); color: var(--fv-text); white-space: pre-wrap; overflow-wrap: anywhere;
  font: 0.95rem/1.55 Consolas, 'Cascadia Mono', 'DejaVu Sans Mono', monospace;
}}
.fv-page-no {{ text-align: center; color: var(--fv-muted); line-height: 40px; }}
[data-testid="stMarkdownContainer"]:has(> .fv-page-no) {{ margin-bottom: 0 !important; }}
.st-key-fv_view_close button [data-testid="stIconMaterial"] {{ color: #fff !important; }}
[data-testid="stDialog"] video {{ max-height: 62vh; }}

/* Sidebar: brand, who is logged in */
.fv-brand {{ display: flex; align-items: center; gap: 0.75rem; padding: 0 0 1.1rem; }}
.fv-brand-icon {{
  width: 42px; height: 42px; border-radius: 12px; display: grid; place-items: center;
  background: var(--fv-tint);
}}
.fv-brand-icon svg, .fv-brand-icon svg * {{ color: var(--fv-tint-ink); }}
.fv-brand-name {{ font-size: 1.3rem; font-weight: 700; letter-spacing: -0.01em; color: var(--fv-text); }}
[data-testid="stSidebarUserContent"] {{ min-height: calc(100vh - 7rem); display: flex; flex-direction: column; }}
.st-key-fv_me {{ margin-top: auto; padding-top: 1.1rem; border-top: 1px solid rgba(148, 163, 184, 0.22); }}
.st-key-fv_me button, .st-key-fv_me button:hover {{
  background: transparent !important; border: 1px solid rgba(148, 163, 184, 0.35) !important;
}}
.st-key-fv_me button:hover {{ background: rgba(148, 163, 184, 0.12) !important; }}
.st-key-fv_me button p, .st-key-fv_me button span {{ color: var(--fv-nav) !important; }}
.fv-me {{ margin-bottom: 0.9rem; display: flex; align-items: center; gap: 0.7rem; }}
.fv-me-name {{ font-weight: 600; color: var(--fv-text); overflow-wrap: anywhere; }}
.fv-initial {{
  flex: none; width: 36px; height: 36px; border-radius: 50%; display: grid; place-items: center;
  background: var(--fv-tint); color: var(--fv-tint-ink) !important; font-weight: 700;
}}
.st-key-fv_demo {{ margin-top: 1.5rem; }}
.st-key-fv_demo p {{ color: var(--fv-warn) !important; }}

/* Text inside coloured buttons, also in dialogs */
button[data-testid="stBaseButton-primary"] p, button[data-testid="stBaseButton-primary"] span,
button[data-testid="stBaseButton-primaryFormSubmit"] p,
[data-testid="stDialog"] [role="dialog"] button[data-testid="stBaseButton-primaryFormSubmit"] p,
[data-testid="stDialog"] [role="dialog"] button[data-testid="stBaseButton-primary"] p {{
  color: #FFFFFF !important; font-weight: 600;
}}
[data-testid="stDialog"] [data-testid="stElementContainer"]:has([data-testid="stImage"]),
[data-testid="stDialog"] [data-testid="stFullScreenFrame"],
[data-testid="stDialog"] [data-testid="stImage"], [data-testid="stDialog"] [data-testid="stImageContainer"] {{
  width: 100% !important; display: flex !important; justify-content: center;
}}

[data-testid="stSidebarHeader"] {{ height: 2.4rem; margin-bottom: 0; }}
[data-testid="stSidebarUserContent"] > div, [data-testid="stSidebarUserContent"] > div > [data-testid="stVerticalBlock"] {{
  flex: 1; display: flex; flex-direction: column;
}}

[data-testid="stTextInputRootElement"] {{ background: var(--fv-input-bg) !important; }}

/* Light or dark */
.st-key-look button {{ border: 0 !important; justify-content: flex-start; padding: 0 12px !important; }}
.st-key-look button p, .st-key-look button span {{ color: var(--fv-nav) !important; font-weight: 550; }}
.st-key-look_door, .st-key-look_door [data-testid="stButton"] {{ display: flex; justify-content: center; width: 100% !important; }}
.st-key-look_door {{ margin-top: 1rem; }}
.st-key-look_door button p, .st-key-look_door button span {{ color: var(--fv-muted) !important; }}

/* Login and account pages: the face frame is the one thing to look at */
.st-key-fv_door {{
  max-width: 410px; margin: 4vh auto 0; gap: 0.8rem;
}}
.fv-finder {{
  position: relative; width: 168px; height: 168px; margin: 0 auto 1.2rem; display: grid; place-items: center;
}}
.fv-finder i {{ position: absolute; width: 40px; height: 40px; border: 5px solid var(--fv-accent); }}
.fv-finder i:nth-of-type(1) {{ top: 0; left: 0; border-right: 0; border-bottom: 0; border-top-left-radius: 24px; }}
.fv-finder i:nth-of-type(2) {{ top: 0; right: 0; border-left: 0; border-bottom: 0; border-top-right-radius: 24px; }}
.fv-finder i:nth-of-type(3) {{ bottom: 0; left: 0; border-right: 0; border-top: 0; border-bottom-left-radius: 24px; }}
.fv-finder i:nth-of-type(4) {{ bottom: 0; right: 0; border-left: 0; border-top: 0; border-bottom-right-radius: 24px; }}
.fv-finder-face {{
  width: 100px; height: 124px; border-radius: 50%; display: grid; place-items: center;
  background: var(--fv-tint); color: var(--fv-tint-ink); font-size: 3rem; font-weight: 700;
}}
.fv-finder.is-done i {{ border-color: var(--fv-ok); }}
.fv-finder.is-done .fv-finder-face {{ background: {done}; color: var(--fv-ok); }}
.fv-door-title {{ text-align: center; font-size: 2rem; font-weight: 700; letter-spacing: -0.02em; line-height: 1.15; }}
.fv-door-sub {{ text-align: center; color: var(--fv-muted); margin: 0.45rem 0 1.3rem; line-height: 1.5; }}
button[data-testid="stBaseButton-primary"]:disabled {{ opacity: 0.45; cursor: not-allowed; }}
.fv-password {{
  text-align: center; font-family: Consolas, 'Cascadia Mono', 'DejaVu Sans Mono', monospace; font-size: 2.5rem;
  font-weight: 700; letter-spacing: 0.18em; text-indent: 0.18em; padding: 0.7rem 0; margin-bottom: 0.4rem;
  background: var(--fv-card); border: 2px solid var(--fv-accent); border-radius: 16px; user-select: all;
}}
.st-key-fv_door button {{ min-height: 50px; }}
.st-key-fv_door button[data-testid="stBaseButton-tertiary"] p {{ color: var(--fv-ice); font-weight: 600; }}

/* The three things you can do */
.st-key-lock_btn button, .st-key-lock_folder_btn button, .st-key-pick_locked button {{
  height: 84px; padding: 0 1.1rem !important; border-radius: 18px !important; justify-content: flex-start !important;
}}
.st-key-lock_btn button p, .st-key-lock_folder_btn button p, .st-key-pick_locked button p {{
  font-size: 1.1rem; font-weight: 650; text-align: left;
}}
.st-key-lock_btn button p::after, .st-key-lock_folder_btn button p::after, .st-key-pick_locked button p::after {{
  display: block; font-size: 0.86rem; font-weight: 450; opacity: 0.8; margin-top: 0.1rem; white-space: normal;
}}
.st-key-lock_btn button p::after {{ content: "Document, photo or video"; }}
.st-key-lock_folder_btn button p::after {{ content: "Everything inside it"; }}
.st-key-pick_locked button p::after {{ content: "With your face or password"; }}
.st-key-lock_btn button *, .st-key-lock_folder_btn button *, .st-key-pick_locked button * {{
  text-align: left !important; justify-content: flex-start;
}}
.st-key-lock_btn [data-testid="stIconMaterial"], .st-key-lock_folder_btn [data-testid="stIconMaterial"],
.st-key-pick_locked [data-testid="stIconMaterial"] {{ flex: none; }}
.st-key-lock_btn button p, .st-key-lock_folder_btn button p, .st-key-pick_locked button p {{
  display: block !important; margin: 0 0 0 0.9rem !important;
}}
.st-key-lock_btn [data-testid="stIconMaterial"], .st-key-lock_folder_btn [data-testid="stIconMaterial"],
.st-key-pick_locked [data-testid="stIconMaterial"] {{ font-size: 25px; width: 46px; height: 46px;
  background: var(--fv-tint); color: var(--fv-tint-ink) !important; border-radius: 13px;
  display: flex; align-items: center; justify-content: center !important; }}
.st-key-lock_btn span:has(> [data-testid="stIconMaterial"]), .st-key-lock_folder_btn span:has(> [data-testid="stIconMaterial"]),
.st-key-pick_locked span:has(> [data-testid="stIconMaterial"]) {{ flex: none; width: 46px; max-width: none; height: 46px; }}
.st-key-lock_btn button, .st-key-lock_folder_btn button, .st-key-pick_locked button {{ border: 1px solid transparent !important; }}

/* Home */
.st-key-fv_hero {{ background: var(--fv-card); border-radius: 20px; padding: 1.1rem 1.5rem; }}
.fv-hero h1 {{ font-size: 1.9rem; padding: 0; margin: 0; font-weight: 750; overflow-wrap: anywhere; }}
.fv-hero p {{ color: var(--fv-muted); margin: 0.3rem 0 0; }}
.st-key-check_btn button {{ min-height: 46px; }}
.fv-stats {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 1rem; }}
.fv-stats div {{ background: var(--fv-card); border-radius: 15px; padding: 0.85rem 1.15rem; }}
.fv-stats span {{ display: block; color: var(--fv-muted); font-size: 0.88rem; }}
.fv-stats b {{ display: block; font-size: 1.4rem; font-weight: 700; letter-spacing: -0.01em; line-height: 1.35; }}
.st-key-fv_recent_head h2 {{ font-size: 1.2rem; padding: 0; }}
.st-key-see_all, .st-key-see_all [data-testid="stButton"] {{ display: flex; justify-content: flex-end; width: 100% !important; }}
.st-key-see_all button p {{ color: var(--fv-ice); font-weight: 600; }}

[data-testid="stMarkdownContainer"]:has(> .fv-stats), [data-testid="stMarkdownContainer"]:has(> .fv-day),
[data-testid="stMarkdownContainer"]:has(> .fv-hero) {{ margin-bottom: 0 !important; }}

/* List of files */
.st-key-fv_panel {{
  background: var(--fv-card); border-radius: 20px; padding: 1.1rem 1.25rem 0.9rem; margin-top: 0.6rem; gap: 0;
}}
[class*="st-key-fv_row_"] {{ padding: 0.8rem 0; border-top: 1px solid var(--fv-line); }}
[class*="st-key-fv_row_"]:first-of-type {{ margin-top: 0.9rem; }}
[class*="st-key-fv_row_open_"] {{
  background: {open_row}; border-top: 0; border-radius: 14px; padding: 0.8rem; margin: 0.9rem 0 0.1rem;
}}
[class*="st-key-relock_"] button {{ background: #047857 !important; border: 0 !important; }}
[class*="st-key-relock_"] button p, [class*="st-key-relock_"] button:hover p {{ color: #FFFFFF !important; }}
[class*="st-key-unlock_"] button {{ background: var(--fv-info-bg) !important; border: 0 !important; }}
[class*="st-key-unlock_"] button p {{ color: var(--fv-tint-ink) !important; font-weight: 600; }}
[class*="st-key-unlock_"] button:hover {{ background: var(--fv-tint-hover) !important; }}
[class*="st-key-fv_row_"] [data-testid="stMarkdownContainer"] {{ margin-bottom: 0 !important; }}
.fv-file {{ display: flex; align-items: center; gap: 0.9rem; }}
.fv-file-text {{ min-width: 0; }}
.fv-file-title {{ font-weight: 600; font-size: 1.02rem; overflow-wrap: anywhere; line-height: 1.3; }}
.fv-file-meta {{ color: var(--fv-muted); font-size: 0.88rem; }}
.fv-tile {{
  flex: none; width: 46px; height: 46px; border-radius: 12px; display: grid; place-items: center;
  font-size: 0.72rem; font-weight: 700;
}}
.fv-tile-red {{ background: {tile_red}; }}
.fv-tile-blue {{ background: {tile_blue}; }}
.fv-tile-green {{ background: {tile_green}; }}
.fv-tile-orange {{ background: {tile_orange}; }}
.fv-tile-teal {{ background: {tile_teal}; }}
.fv-tile-violet {{ background: {tile_violet}; }}
.fv-tile-amber {{ background: {tile_amber}; }}
.fv-tile-grey {{ background: {tile_grey}; }}
.fv-empty {{ text-align: center; padding: 2.4rem 1rem 2rem; }}
.fv-empty b {{ display: block; font-size: 1.1rem; }}
.fv-empty span {{ color: var(--fv-muted); }}

/* Settings */
[class*="st-key-fv_card_"] {{ background: var(--fv-card); border-radius: 18px; padding: 1.1rem 1.35rem; gap: 0.5rem; }}
[class*="st-key-fv_card_"] h3 {{ font-size: 1.15rem; padding: 0 0 1.1rem; }}

/* People */
.fv-person {{ display: flex; align-items: center; gap: 0.8rem; font-weight: 600; }}
.fv-day li:has(.fv-person) {{ align-items: center; }}

/* Activity */
.fv-day h2 {{ font-size: 1.05rem; padding: 0.9rem 0 0.5rem; }}
.fv-day ul {{ list-style: none; margin: 0; padding: 0.3rem 1.25rem; background: var(--fv-card); border-radius: 18px; }}
.fv-day li {{
  display: flex; justify-content: space-between; gap: 1rem; margin: 0; padding: 0.75rem 0;
  border-top: 1px solid var(--fv-line); overflow-wrap: anywhere;
}}
.fv-day li:first-child {{ border-top: 0; }}
.fv-day li.is-bad span {{ color: var(--fv-err); font-weight: 600; }}
.fv-day time {{ color: var(--fv-muted); font-variant-numeric: tabular-nums; flex: none; }}
"""


# Light or dark is kept for the whole laptop, so the login page has it too.
_MODE_FILE = Path("data/look.txt")


def look() -> str:
    try:
        saved = _MODE_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        saved = ""
    return saved if saved in _THEMES else "light"


def _switch_look() -> None:
    new = "light" if look() == "dark" else "dark"
    _MODE_FILE.parent.mkdir(parents=True, exist_ok=True)
    _MODE_FILE.write_text(new, encoding="utf-8")


def look_button(key: str) -> None:
    dark = look() == "dark"
    st.button("Light mode" if dark else "Dark mode", icon=f":material/{'light' if dark else 'dark'}_mode:",
              type="tertiary", on_click=_switch_look, key=key, width="stretch")


def apply() -> None:
    """Put the colours and styles on the page."""
    mode = look()
    colours = _THEMES[mode]
    # Streamlit draws its own parts (text boxes, menus, switches) from these options. It sends them
    # to the browser when a page run starts, so after a change the page has to run once more.
    wanted = {"base": mode, "primaryColor": colours["accent"], "backgroundColor": colours["bg"],
              "secondaryBackgroundColor": colours["card"], "textColor": colours["text"]}
    if any(st.get_option(f"theme.{name}") != value for name, value in wanted.items()):
        for name, value in wanted.items():
            st._config.set_option(f"theme.{name}", value)
        st.rerun()
    st.markdown("<style>" + _BASE_CSS.format(**colours) + "</style>", unsafe_allow_html=True)


def sidebar_brand() -> None:
    st.sidebar.markdown(
        f'<div class="fv-brand"><div class="fv-brand-icon">{icons.svg("brand", 26)}</div>'
        f'<div class="fv-brand-name">FaceVault</div></div>',
        unsafe_allow_html=True,
    )


def hide_sidebar() -> None:
    """Before login there is nothing to navigate to."""
    st.markdown(
        '<style>[data-testid="stSidebar"], [data-testid="stExpandSidebarButton"] { display: none; }</style>',
        unsafe_allow_html=True,
    )


def me(name: str) -> None:
    st.markdown(
        f'<div class="fv-me"><div class="fv-initial" aria-hidden="true">{html.escape(name[:1].upper())}</div>'
        f'<div class="fv-me-name">{html.escape(name)}</div></div>',
        unsafe_allow_html=True,
    )


def viewfinder(name: str, done: bool = False) -> None:
    """The face frame on the login and account pages."""
    inside = icons.svg("check", 46) if done else html.escape(name[:1].upper()) or icons.svg("user", 46)
    st.markdown(
        f'<div class="fv-finder {"is-done" if done else ""}" aria-hidden="true"><i></i><i></i><i></i><i></i>'
        f'<div class="fv-finder-face">{inside}</div></div>',
        unsafe_allow_html=True,
    )


def empty(title: str, detail: str = "") -> None:
    st.markdown(f'<div class="fv-empty"><b>{html.escape(title)}</b><span>{html.escape(detail)}</span></div>',
                unsafe_allow_html=True)


def back_to_settings() -> None:
    from ui import state

    if st.button("Back to settings", icon=":material/arrow_back:", type="tertiary", key="back_to_settings"):
        state.navigate_to("Settings")


def page_header(title: str, subtitle: str = "", badge_text: str = "", badge_tone: str = "info") -> None:
    badge_html = badge(badge_text, badge_tone) if badge_text else ""
    sub_html = f"<p>{html.escape(subtitle)}</p>" if subtitle else ""
    st.markdown(
        f'<div class="fv-page-head"><div><h1>{html.escape(title)}</h1>{sub_html}</div>{badge_html}</div>',
        unsafe_allow_html=True,
    )


def badge(label: str, tone: str = "neutral") -> str:
    tone_cls = {
        "ok": "fv-badge-ok",
        "err": "fv-badge-err",
        "warn": "fv-badge-warn",
        "info": "fv-badge-info",
    }.get(tone, "fv-badge-neutral")
    return f'<span class="fv-badge {tone_cls}">{html.escape(label)}</span>'


def card_success(title: str, detail: str = "") -> None:
    more = f'<div class="fv-card-detail">{html.escape(detail)}</div>' if detail else ""
    st.markdown(
        f'<div class="fv-card-msg fv-card-ok" role="status">'
        f'<div class="fv-check"></div>'
        f'<div><div class="fv-card-title">{html.escape(title)}</div>{more}</div>'
        f'</div>',
        unsafe_allow_html=True,
    )


def card_error(title: str, detail: str = "", tip: str = "") -> None:
    parts = []
    if detail:
        parts.append(f'<div class="fv-card-detail">{html.escape(detail)}</div>')
    if tip:
        parts.append(f'<div class="fv-card-detail"><b>Try this:</b> {html.escape(tip)}</div>')
    st.markdown(
        f'<div class="fv-card-msg fv-card-err" role="alert">'
        f'<div class="fv-icon-circle" style="background:var(--fv-err-bg);color:var(--fv-err);border:1px solid var(--fv-err-border);">'
        f'{icons.svg("alert", 20)}</div>'
        f'<div><div class="fv-card-title">{html.escape(title)}</div>{"".join(parts)}</div>'
        f'</div>',
        unsafe_allow_html=True,
    )


def card_info(title: str, detail: str = "", tone: str = "info") -> None:
    cls = "fv-card-warn" if tone == "warn" else "fv-card-info"
    color = "var(--fv-warn)" if tone == "warn" else "var(--fv-ice)"
    ico = "alert" if tone == "warn" else "shield"
    more = f'<div class="fv-card-detail">{html.escape(detail)}</div>' if detail else ""
    st.markdown(
        f'<div class="fv-card-msg {cls}">'
        f'<div class="fv-icon-circle" style="color:{color};">{icons.svg(ico, 20)}</div>'
        f'<div><div class="fv-card-title">{html.escape(title)}</div>{more}</div>'
        f'</div>',
        unsafe_allow_html=True,
    )


def render_steps(steps: Iterable[tuple[str, str]]) -> str:
    """Render step pills from (label, state) where state in {'pending','active','done','err'}."""
    items = []
    for label, state in steps:
        cls = {
            "active": "is-active",
            "done": "is-done",
            "err": "is-err",
        }.get(state, "")
        prefix = "✓ " if state == "done" else ("✕ " if state == "err" else "")
        items.append(
            f'<span class="fv-step {cls}"><span class="fv-step-dot"></span>{prefix}{html.escape(label)}</span>'
        )
    return f'<div class="fv-steps">{"".join(items)}</div>'


def status_chips(active_stage: str, failed: bool = False) -> str:
    """4-step authentication pipeline: Looking for face -> Liveness check -> Verifying -> Result."""
    stages = [
        ("looking", "1. Looking for face"),
        ("liveness", "2. Liveness check"),
        ("verifying", "3. Verifying"),
        ("result", "4. Failed" if failed else "4. Success"),
    ]
    order = ["looking", "liveness", "verifying", "result"]
    cur = order.index(active_stage) if active_stage in order else 0
    pills = []
    for idx, (key, label) in enumerate(stages):
        if idx < cur:
            state = "done"
        elif idx == cur:
            state = "err" if (key == "result" and failed) else ("done" if key == "result" else "active")
        else:
            state = "pending"
        pills.append((label, state))
    return render_steps(pills)


def metric_row(metrics: list[tuple[str, str, str]]) -> None:
    cards = []
    for label, val, sub in metrics:
        sub_html = f'<div class="fv-metric-sub">{html.escape(sub)}</div>' if sub else ""
        cards.append(
            f'<div class="fv-metric">'
            f'<div class="fv-metric-label">{html.escape(label)}</div>'
            f'<div class="fv-metric-val">{html.escape(val)}</div>'
            f'{sub_html}'
            f'</div>'
        )
    st.markdown(f'<div class="fv-metrics">{"".join(cards)}</div>', unsafe_allow_html=True)
