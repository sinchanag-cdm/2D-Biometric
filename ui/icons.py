"""Lightweight inline SVG icons for FaceVault (zero external requests, CPU-friendly)."""

_ICONS = {
    "folder": (
        '<svg viewBox="0 0 24 24" width="{size}" height="{size}" fill="none" '
        'xmlns="http://www.w3.org/2000/svg" aria-hidden="true">'
        '<path d="M3 7a2 2 0 0 1 2-2h4l2 2.5h8a2 2 0 0 1 2 2V17a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7Z" '
        'stroke="currentColor" stroke-width="2" stroke-linejoin="round"/>'
        '</svg>'
    ),
    "brand": (
        '<svg viewBox="0 0 40 40" width="{size}" height="{size}" fill="none" '
        'xmlns="http://www.w3.org/2000/svg" aria-hidden="true">'
        '<path d="M8 14V9a3 3 0 0 1 3-3h5M24 6h5a3 3 0 0 1 3 3v5M8 26v5a3 3 0 0 0 3 3h5M24 34h5a3 3 0 0 0 3-3v-5" '
        'stroke="currentColor" stroke-width="2.6" stroke-linecap="round"/>'
        '<ellipse cx="20" cy="19.5" rx="6.5" ry="8.2" stroke="currentColor" stroke-width="2.1" opacity=".88"/>'
        '<circle cx="17.5" cy="18" r="1.1" fill="currentColor"/>'
        '<circle cx="22.5" cy="18" r="1.1" fill="currentColor"/>'
        '<path d="M17.5 23c1.5 1.2 3.5 1.2 5 0" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/>'
        '</svg>'
    ),
    "shield": (
        '<svg viewBox="0 0 24 24" width="{size}" height="{size}" fill="none" '
        'xmlns="http://www.w3.org/2000/svg" aria-hidden="true">'
        '<path d="M12 3l7 3v5.5c0 4.6-3 8.5-7 9.5-4-1-7-4.9-7-9.5V6l7-3z" '
        'stroke="currentColor" stroke-width="2" stroke-linejoin="round"/>'
        '<path d="M9.5 12l1.8 1.8 3.5-3.6" stroke="currentColor" stroke-width="2" '
        'stroke-linecap="round" stroke-linejoin="round"/>'
        '</svg>'
    ),
    "camera": (
        '<svg viewBox="0 0 24 24" width="{size}" height="{size}" fill="none" '
        'xmlns="http://www.w3.org/2000/svg" aria-hidden="true">'
        '<path d="M4 8a2 2 0 0 1 2-2h2l1.4-2h5.2L16 6h2a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V8z" '
        'stroke="currentColor" stroke-width="2" stroke-linejoin="round"/>'
        '<circle cx="12" cy="12.5" r="3.2" stroke="currentColor" stroke-width="2"/>'
        '</svg>'
    ),
    "lock": (
        '<svg viewBox="0 0 24 24" width="{size}" height="{size}" fill="none" '
        'xmlns="http://www.w3.org/2000/svg" aria-hidden="true">'
        '<rect x="5" y="10" width="14" height="10" rx="2.5" stroke="currentColor" stroke-width="2"/>'
        '<path d="M8 10V7a4 4 0 0 1 8 0v3" stroke="currentColor" stroke-width="2" stroke-linecap="round"/>'
        '<circle cx="12" cy="15" r="1.2" fill="currentColor"/>'
        '</svg>'
    ),
    "unlock": (
        '<svg viewBox="0 0 24 24" width="{size}" height="{size}" fill="none" '
        'xmlns="http://www.w3.org/2000/svg" aria-hidden="true">'
        '<rect x="5" y="10" width="14" height="10" rx="2.5" stroke="currentColor" stroke-width="2"/>'
        '<path d="M8 10V7a4 4 0 0 1 7.6-1.7" stroke="currentColor" stroke-width="2" stroke-linecap="round"/>'
        '<circle cx="12" cy="15" r="1.2" fill="currentColor"/>'
        '</svg>'
    ),
    "key": (
        '<svg viewBox="0 0 24 24" width="{size}" height="{size}" fill="none" '
        'xmlns="http://www.w3.org/2000/svg" aria-hidden="true">'
        '<circle cx="8" cy="12" r="4" stroke="currentColor" stroke-width="2"/>'
        '<path d="M12 12h9M18 12v3M21 12v2" stroke="currentColor" stroke-width="2" stroke-linecap="round"/>'
        '</svg>'
    ),
    "user": (
        '<svg viewBox="0 0 24 24" width="{size}" height="{size}" fill="none" '
        'xmlns="http://www.w3.org/2000/svg" aria-hidden="true">'
        '<circle cx="12" cy="8" r="3.5" stroke="currentColor" stroke-width="2"/>'
        '<path d="M5 19.5c1.5-3.2 4.2-4.5 7-4.5s5.5 1.3 7 4.5" stroke="currentColor" stroke-width="2" stroke-linecap="round"/>'
        '</svg>'
    ),
    "check": (
        '<svg viewBox="0 0 24 24" width="{size}" height="{size}" fill="none" '
        'xmlns="http://www.w3.org/2000/svg" aria-hidden="true">'
        '<circle cx="12" cy="12" r="9" stroke="currentColor" stroke-width="2"/>'
        '<path d="M8.5 12.2l2.3 2.3 4.7-4.8" stroke="currentColor" stroke-width="2.2" '
        'stroke-linecap="round" stroke-linejoin="round"/>'
        '</svg>'
    ),
    "alert": (
        '<svg viewBox="0 0 24 24" width="{size}" height="{size}" fill="none" '
        'xmlns="http://www.w3.org/2000/svg" aria-hidden="true">'
        '<circle cx="12" cy="12" r="9" stroke="currentColor" stroke-width="2"/>'
        '<path d="M12 8v5" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"/>'
        '<circle cx="12" cy="16" r="1.2" fill="currentColor"/>'
        '</svg>'
    ),
    # Liveness challenge icons
    "blink": (
        '<svg viewBox="0 0 36 36" width="{size}" height="{size}" fill="none" '
        'xmlns="http://www.w3.org/2000/svg" aria-hidden="true">'
        '<path d="M4 18c3.6-5.5 8.5-8.5 14-8.5S28.4 12.5 32 18c-3.6 5.5-8.5 8.5-14 8.5S7.6 23.5 4 18z" '
        'stroke="currentColor" stroke-width="2.2" stroke-linejoin="round"/>'
        '<circle cx="18" cy="18" r="4" stroke="currentColor" stroke-width="2.2"/>'
        '<path d="M18 5v3M9 8l2 2.2M27 8l-2 2.2" stroke="currentColor" stroke-width="2" stroke-linecap="round"/>'
        '</svg>'
    ),
    "turn_left": (
        '<svg viewBox="0 0 36 36" width="{size}" height="{size}" fill="none" '
        'xmlns="http://www.w3.org/2000/svg" aria-hidden="true">'
        '<path d="M27 18H9M15 11l-7 7 7 7" stroke="currentColor" stroke-width="2.6" '
        'stroke-linecap="round" stroke-linejoin="round"/>'
        '</svg>'
    ),
    "turn_right": (
        '<svg viewBox="0 0 36 36" width="{size}" height="{size}" fill="none" '
        'xmlns="http://www.w3.org/2000/svg" aria-hidden="true">'
        '<path d="M9 18h18M21 11l7 7-7 7" stroke="currentColor" stroke-width="2.6" '
        'stroke-linecap="round" stroke-linejoin="round"/>'
        '</svg>'
    ),
    "look_up": (
        '<svg viewBox="0 0 36 36" width="{size}" height="{size}" fill="none" '
        'xmlns="http://www.w3.org/2000/svg" aria-hidden="true">'
        '<path d="M18 27V9M11 15l7-7 7 7" stroke="currentColor" stroke-width="2.6" '
        'stroke-linecap="round" stroke-linejoin="round"/>'
        '</svg>'
    ),
    "look_down": (
        '<svg viewBox="0 0 36 36" width="{size}" height="{size}" fill="none" '
        'xmlns="http://www.w3.org/2000/svg" aria-hidden="true">'
        '<path d="M18 9v18M11 21l7 7 7-7" stroke="currentColor" stroke-width="2.6" '
        'stroke-linecap="round" stroke-linejoin="round"/>'
        '</svg>'
    ),
    "nod": (
        '<svg viewBox="0 0 36 36" width="{size}" height="{size}" fill="none" '
        'xmlns="http://www.w3.org/2000/svg" aria-hidden="true">'
        '<path d="M18 7v22M12 12l6-6 6 6M12 24l6 6 6-6" stroke="currentColor" stroke-width="2.4" '
        'stroke-linecap="round" stroke-linejoin="round"/>'
        '</svg>'
    ),
    "open_mouth": (
        '<svg viewBox="0 0 36 36" width="{size}" height="{size}" fill="none" '
        'xmlns="http://www.w3.org/2000/svg" aria-hidden="true">'
        '<circle cx="18" cy="18" r="12" stroke="currentColor" stroke-width="2.2"/>'
        '<circle cx="14" cy="14.5" r="1.5" fill="currentColor"/>'
        '<circle cx="22" cy="14.5" r="1.5" fill="currentColor"/>'
        '<ellipse cx="18" cy="22.5" rx="3.4" ry="4" stroke="currentColor" stroke-width="2"/>'
        '</svg>'
    ),
    "smile": (
        '<svg viewBox="0 0 36 36" width="{size}" height="{size}" fill="none" '
        'xmlns="http://www.w3.org/2000/svg" aria-hidden="true">'
        '<circle cx="18" cy="18" r="12" stroke="currentColor" stroke-width="2.2"/>'
        '<circle cx="14" cy="14.5" r="1.5" fill="currentColor"/>'
        '<circle cx="22" cy="14.5" r="1.5" fill="currentColor"/>'
        '<path d="M12.5 21c1.4 2.4 3.4 3.5 5.5 3.5s4.1-1.1 5.5-3.5" stroke="currentColor" '
        'stroke-width="2.2" stroke-linecap="round"/>'
        '</svg>'
    ),
}


def svg(name: str, size: int = 20) -> str:
    """Return an inline SVG string for the given icon name."""
    tmpl = _ICONS.get(name, _ICONS["shield"])
    return tmpl.format(size=size)
