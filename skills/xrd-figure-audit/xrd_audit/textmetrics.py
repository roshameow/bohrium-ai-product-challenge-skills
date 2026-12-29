"""Text measurement helpers for XRD figure audit.

Uses PIL + the DejaVu Sans font shipped with matplotlib when available and
falls back to a deterministic heuristic. All units handled here are *root
SVG user units* unless a name says otherwise.
"""
from __future__ import annotations

import math
import re

_FONT = None
_FONT_READY = False

# vertical ink extents as fractions of the em size (baseline relative)
ASCENT_EM = 0.76
DESCENT_EM = 0.22
# a little more generous extents used for canvas containment
ASCENT_EM_CANVAS = 0.82
DESCENT_EM_CANVAS = 0.24


def _load_font():
    global _FONT, _FONT_READY
    if _FONT_READY:
        return _FONT
    _FONT_READY = True
    try:
        from PIL import ImageFont
        path = None
        try:
            from matplotlib import font_manager
            path = font_manager.findfont("DejaVu Sans", fallback_to_default=True)
        except Exception:
            path = None
        if path is None:
            candidates = [
                "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                "/usr/share/fonts/dejavu/DejaVuSans.ttf",
                "/Library/Fonts/Arial.ttf",
                "/System/Library/Fonts/Supplemental/Arial.ttf",
            ]
            import os
            for c in candidates:
                if os.path.exists(c):
                    path = c
                    break
        if path:
            _FONT = ImageFont.truetype(path, 100)
    except Exception:
        _FONT = None
    return _FONT


def _char_width_em(ch: str, font) -> float:
    code = ord(ch)
    if code >= 0x2E80:  # CJK / full-width glyphs
        return 1.0
    if ch in "\u2080\u2081\u2082\u2083\u2084\u2085\u2086\u2087\u2088\u2089":
        # Unicode subscript digits: narrow; DejaVu has them, PIL measures well
        pass
    if font is not None:
        try:
            w = font.getlength(ch) / 100.0
            if w and w > 0:
                return w
        except Exception:
            pass
    if ch == " ":
        return 0.28
    if ch in "ilI.,:;'|!":
        return 0.28
    if ch in "mwMW":
        return 0.85
    if ch in "\u03b8\u0398\u00b0":
        return 0.6
    return 0.58


def measure_width_em(s: str) -> float:
    if not s:
        return 0.0
    font = _load_font()
    if font is not None:
        # measure whole string first for good kerning, but fix CJK widths
        if all(ord(c) < 0x2E80 for c in s):
            try:
                return font.getlength(s) / 100.0
            except Exception:
                pass
    return sum(_char_width_em(c, font) for c in s)


# ---------------------------------------------------------------------------
# unicode subscript helpers
# ---------------------------------------------------------------------------
SUB_CHARS = "₀₁₂₃₄₅₆₇₈₉"
SUB_MAP = {str(i): SUB_CHARS[i] for i in range(10)}
SUB_EXTRA = {"-": "₋", "+": "₊", "(": "₍", ")": "₎", ".": "․"}
SUB_REV = {v: k for k, v in SUB_MAP.items()}
SUB_REV.update({v: k for k, v in SUB_EXTRA.items()})


def to_subscript(s: str) -> str:
    out = []
    for ch in s:
        if ch in SUB_MAP:
            out.append(SUB_MAP[ch])
        elif ch in SUB_EXTRA:
            out.append(SUB_EXTRA[ch])
        else:
            out.append(ch)
    return "".join(out)


def sub_to_ascii(s: str) -> str:
    out = []
    for ch in s:
        out.append(SUB_REV.get(ch, ch))
    return "".join(out)


_PDF_RE = re.compile(r"\s*PDF\s*#", re.IGNORECASE)


def canonical_display(raw: str) -> str:
    """Canonical visual text for a sample/card name.

    - chemical formula stoichiometric counts (digits directly following a
      letter or closing bracket) become unicode subscripts;
    - everything from ``PDF#`` on (card number) remains normal digits.
    """
    s = (raw or "").strip()
    # normalise whitespace
    s = re.sub(r"\s+", " ", s)
    s = sub_to_ascii(s)
    m = _PDF_RE.search(s)
    if m:
        head, tail = s[: m.start()], s[m.start() :]
    else:
        head, tail = s, ""
    # Replace complete stoichiometric runs, not just the leading digit.
    # Preserve ordinary identifiers such as Sample12, and retain decimal dots.
    def replace_count(match):
        return match[1] + match[2].translate(str.maketrans('0123456789', SUB_CHARS))
    out = [re.sub(r'([A-Z][a-z]?|[)\]}])(\d+(?:\.\d+)?)', replace_count, head)]
    tail = sub_to_ascii(tail)
    # normalise hyphen variants in card numbers to plain ASCII hyphen
    tail = tail.replace("\u2013", "-").replace("\u2212", "-")
    return ("".join(out) + tail).strip()


def parse_number_text(s: str):
    """Parse a numeric tick/peak label, tolerating unicode minus and spaces."""
    if s is None:
        return None
    t = s.strip().replace("\u2212", "-").replace("\u2013", "-")
    t = t.replace("\u00a0", " ").strip()
    if not t:
        return None
    try:
        return float(t)
    except Exception:
        return None
