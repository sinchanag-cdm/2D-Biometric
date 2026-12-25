"""FaceVault design system: Light & Dark tokens, typography, cards, status chips, and banners."""
import base64
import html
from pathlib import Path
from typing import Iterable, Optional

import streamlit as st

from ui import icons

ASSETS = Path(__file__).resolve().parent.parent / "assets"

_THEMES = {
    "light": {
        "bg": "#f4f7fb",
        "sidebar": "#e9eef7",
        "card": "#ffffff",
        "card_alt": "#f1f5fc",
        "border": "rgba(15, 23, 42, 0.12)",
        "border_strong": "rgba(15, 23, 42, 0.24)",
        "text": "#0f172a",
        "muted": "#475569",
        "accent": "#1d4ed8",
        "accent_hover": "#1e40af",
        "accent_ink": "#ffffff",
        "ice": "#2563eb",
        "ok": "#047857",
        "ok_bg": "rgba(16, 185, 129, 0.12)",
        "ok_border": "rgba(5, 150, 105, 0.35)",
        "err": "#b91c1c",
        "err_bg": "rgba(239, 68, 68, 0.10)",
        "err_border": "rgba(220, 38, 38, 0.35)",
        "warn": "#b45309",
        "warn_bg": "rgba(245, 158, 11, 0.12)",
        "warn_border": "rgba(217, 119, 6, 0.38)",
        "info_bg": "rgba(37, 99, 235, 0.08)",
        "info_border": "rgba(37, 99, 235, 0.28)",
        "input_bg": "#ffffff",
        "shadow": "0 4px 16px rgba(15, 23, 42, 0.07)",
    },
}

_BASE_CSS = """
@import url('https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700&family=JetBrains+Mono:wght@400;600&display=swap');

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
}}

html, body, [data-testid="stAppViewContainer"], .stMarkdown, p, li, label, input, button, select {{
  font-family: 'Plus Jakarta Sans', 'Segoe UI', -apple-system, BlinkMacSystemFont, sans-serif;
}}
code, pre, [data-testid="stCode"] {{
  font-family: 'JetBrains Mono', 'Consolas', monospace !important;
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
  color: var(--fv-text);
}}
.block-container {{
  padding-top: 2rem;
  padding-bottom: 3rem;
  max-width: 960px;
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

/* Sidebar brand */
.fv-brand {{
  display: flex;
  align-items: center;
  gap: 0.7rem;
  padding: 0.25rem 0 0.75rem;
  border-bottom: 1px solid var(--fv-border);
  margin-bottom: 0.75rem;
}}
.fv-brand-icon {{
  width: 38px;
  height: 38px;
  border-radius: 10px;
  display: grid;
  place-items: center;
  background: var(--fv-info-bg);
  border: 1px solid var(--fv-info-border);
  color: var(--fv-accent);
}}
.fv-brand-name {{
  font-size: 1.15rem;
  font-weight: 700;
  line-height: 1.1;
  color: var(--fv-text);
}}
.fv-brand-tag {{
  font-size: 0.76rem;
  color: var(--fv-muted);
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
  height: 42px !important;
  min-height: 42px !important;
  padding: 0 12px !important;
  margin: 0 !important;
  box-sizing: border-box !important;
  background: transparent !important;
  border: 0 !important;
  box-shadow: none !important;
  border-radius: 8px !important;
  color: var(--fv-text) !important;
  font-weight: 400 !important;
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
  color: var(--fv-muted) !important;
}}
[data-testid="stSidebar"] .st-key-fv_sidebar_nav button [data-testid="stMarkdownContainer"],
[data-testid="stSidebar"] .st-key-fv_sidebar_nav button p {{
  margin: 0 !important;
  text-align: left !important;
  color: var(--fv-text) !important;
  font-weight: 400 !important;
  line-height: 1.25 !important;
}}
[data-testid="stSidebar"] .st-key-fv_sidebar_nav button:hover {{
  background: rgba(15, 23, 42, 0.05) !important;
}}
[data-testid="stSidebar"] .st-key-fv_sidebar_nav [class*="st-key-fv_nav_active_"] button {{
  background: rgba(37, 99, 235, 0.12) !important;
  color: var(--fv-accent) !important;
  font-weight: 600 !important;
}}
[data-testid="stSidebar"] .st-key-fv_sidebar_nav [class*="st-key-fv_nav_active_"] button [data-testid="stIconMaterial"],
[data-testid="stSidebar"] .st-key-fv_sidebar_nav [class*="st-key-fv_nav_active_"] button p {{
  color: var(--fv-accent) !important;
  font-weight: 600 !important;
}}
[data-testid="stSidebar"] .st-key-fv_sidebar_nav [class*="st-key-fv_nav_active_"] button:hover {{
  background: rgba(37, 99, 235, 0.15) !important;
}}

/* Hero */
.fv-hero {{
  display: flex;
  align-items: center;
  gap: 1.5rem;
  padding: 1.25rem 1.4rem;
  margin: 0 0 1.25rem;
  border-radius: 18px;
  background: var(--fv-card);
  border: 1px solid var(--fv-border);
  box-shadow: var(--fv-shadow);
  flex-wrap: wrap;
}}
.fv-hero img {{
  width: 132px;
  height: 132px;
  flex: none;
  border-radius: 14px;
  background: #0e1530;
  padding: 6px;
}}
.fv-title {{
  font-size: 2rem;
  font-weight: 700;
  line-height: 1.1;
}}
.fv-hero p {{
  margin: 0.45rem 0 0;
  color: var(--fv-muted);
  max-width: 48ch;
  font-size: 0.98rem;
  line-height: 1.5;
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
  font-size: 1.75rem;
  margin: 0;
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
  text-transform: uppercase;
  letter-spacing: 0.04em;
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
  font-family: 'JetBrains Mono', monospace;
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

/* File rows */
.fv-file {{
  display: flex;
  flex-direction: column;
  gap: 0.18rem;
}}
.fv-file-title {{
  font-weight: 600;
  font-size: 1rem;
  color: var(--fv-text);
}}
.fv-file-meta {{
  color: var(--fv-muted);
  font-size: 0.84rem;
  word-break: break-all;
}}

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
  background: var(--fv-ok);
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
  border: solid #06251a;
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

/* Privacy footer card */
.fv-privacy {{
  display: flex;
  align-items: center;
  gap: 0.75rem;
  padding: 0.75rem 1rem;
  border-radius: 12px;
  background: var(--fv-card-alt);
  border: 1px solid var(--fv-border);
  color: var(--fv-muted);
  font-size: 0.86rem;
  line-height: 1.45;
  margin: 0.5rem 0 1rem;
}}
.fv-privacy-ico {{
  color: var(--fv-ice);
  flex: none;
}}

/* Log table badges */
.fv-table-wrap {{
  overflow-x: auto;
  border-radius: 14px;
  border: 1px solid var(--fv-border);
  background: var(--fv-card);
  box-shadow: var(--fv-shadow);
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
  text-transform: uppercase;
  letter-spacing: 0.05em;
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
  width: min(820px, 94vw) !important;
  max-width: 94vw !important;
  margin: auto !important;
}}
[data-testid="stDialog"] [role="dialog"],
[data-testid="stDialog"] > div > div,
div[role="dialog"] {{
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
div[role="dialog"] [data-testid="stImage"] img {{
  max-height: 310px !important;
  width: 100% !important;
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
.fv-modal-step {{
  display: inline-block;
  font-size: 0.78rem;
  font-weight: 600;
  color: var(--fv-ice);
  background: var(--fv-info-bg);
  border: 1px solid var(--fv-info-border);
  padding: 0.18rem 0.6rem;
  border-radius: 999px;
  margin-bottom: 0.4rem;
}}
"""


def apply(theme_name: str = "light") -> None:
    """Inject design tokens and CSS for the Light theme."""
    tokens = _THEMES["light"]
    st.markdown("<style>" + _BASE_CSS.format(**tokens) + "</style>", unsafe_allow_html=True)


def sidebar_brand() -> None:
    st.sidebar.markdown(
        f'<div class="fv-brand">'
        f'<div class="fv-brand-icon">{icons.svg("brand", 24)}</div>'
        f'<div><div class="fv-brand-name">FaceVault</div>'
        f'<div class="fv-brand-tag">Passwordless Biometric Access</div></div>'
        f'</div>',
        unsafe_allow_html=True,
    )


def hero(
    title: str = "FaceVault",
    subtitle: str = "Your face is your key. Enroll once with a quick webcam scan, then authenticate and unlock protected files without typing.",
) -> None:
    try:
        data = base64.b64encode((ASSETS / "hero.svg").read_bytes()).decode()
        img = f'<img src="data:image/svg+xml;base64,{data}" alt="FaceVault biometric scan illustration">'
    except OSError:
        img = ""
    st.markdown(
        f'<div class="fv-hero">{img}'
        f'<div><div class="fv-title">{html.escape(title)}</div>'
        f'<p>{html.escape(subtitle)}</p></div></div>',
        unsafe_allow_html=True,
    )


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


def privacy_banner(
    text: str = "Privacy: The camera activates only when you start enrollment or authentication. Raw face photos are never saved to disk.",
) -> None:
    st.markdown(
        f'<div class="fv-privacy">'
        f'<span class="fv-privacy-ico">{icons.svg("shield", 18)}</span>'
        f'<span>{html.escape(text)}</span>'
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
