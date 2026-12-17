#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""metrics.py -- robust summaries, least-squares fit, and number formatting.

Everything is deterministic and standard-library only.  Formatting follows the
published rule in references/thresholds.md: at most
``digits.significant_figures`` significant figures and never more decimals than
the source data actually carry (``max_decimals`` binds the display, the measured
resolution of a column binds it further).
"""

from __future__ import annotations

import math


# --------------------------------------------------------------------------- #
# summaries
# --------------------------------------------------------------------------- #

def finite(vals):
    return [v for v in vals if v is not None and isinstance(v, (int, float))
            and math.isfinite(v)]


def mean(vals):
    v = finite(vals)
    return sum(v) / len(v) if v else None


def sd(vals, ddof=1):
    v = finite(vals)
    if len(v) - ddof <= 0:
        return None
    m = sum(v) / len(v)
    return math.sqrt(sum((x - m) ** 2 for x in v) / (len(v) - ddof))


def quantile(vals, q):
    v = sorted(finite(vals))
    if not v:
        return None
    if len(v) == 1:
        return v[0]
    pos = (len(v) - 1) * q
    lo = int(math.floor(pos))
    hi = min(lo + 1, len(v) - 1)
    frac = pos - lo
    return v[lo] * (1 - frac) + v[hi] * frac


def median(vals):
    return quantile(vals, 0.5)


def mad(vals):
    v = finite(vals)
    if not v:
        return None
    m = median(v)
    return median([abs(x - m) for x in v])


def robust_sigma(vals):
    """1.4826 * MAD; falls back to the sample SD when MAD is exactly zero."""
    v = finite(vals)
    if not v:
        return None
    m = mad(v)
    if m is None:
        return None
    if m > 0:
        return 1.4826 * m
    s = sd(v)
    return s if s and s > 0 else 0.0


def robust_z(value, reference):
    sigma = robust_sigma(reference)
    if value is None or sigma is None:
        return None
    med = median(reference)
    if med is None:
        return None
    if sigma == 0:
        return 0.0 if abs(value - med) < 1e-12 else float("inf")
    return (value - med) / sigma


def iqr(vals):
    q1, q3 = quantile(vals, 0.25), quantile(vals, 0.75)
    if q1 is None or q3 is None:
        return None
    return q3 - q1


def ols(xs, ys):
    """Ordinary least squares with R^2. Returns dict or None."""
    pairs = [(x, y) for x, y in zip(xs, ys) if x is not None and y is not None
             and math.isfinite(x) and math.isfinite(y)]
    n = len(pairs)
    if n < 3:
        return None
    mx = sum(p[0] for p in pairs) / n
    my = sum(p[1] for p in pairs) / n
    sxx = sum((p[0] - mx) ** 2 for p in pairs)
    if sxx == 0:
        return None
    sxy = sum((p[0] - mx) * (p[1] - my) for p in pairs)
    slope = sxy / sxx
    intercept = my - slope * mx
    ss_tot = sum((p[1] - my) ** 2 for p in pairs)
    ss_res = sum((p[1] - (intercept + slope * p[0])) ** 2 for p in pairs)
    r2 = 1.0 - ss_res / ss_tot if ss_tot > 0 else 0.0
    x_range = max(p[0] for p in pairs) - min(p[0] for p in pairs)
    slope_se = None
    if n > 2 and ss_tot > 0:
        s2 = ss_res / (n - 2)
        slope_se = math.sqrt(s2 / sxx) if sxx > 0 else None
    return {"n": n, "slope": slope, "intercept": intercept, "r2": r2,
            "x_range": x_range, "residual_sd": math.sqrt(ss_res / max(1, n - 2)),
            "slope_se": slope_se}


# --------------------------------------------------------------------------- #
# formatting
# --------------------------------------------------------------------------- #

def sig(x, digits=4):
    """Round to `digits` significant figures, returning a JSON-safe float."""
    if x is None:
        return None
    if isinstance(x, bool):
        return x
    if not isinstance(x, (int, float)) or not math.isfinite(x):
        return None
    if x == 0:
        return 0.0
    mag = math.floor(math.log10(abs(x)))
    factor = 10.0 ** (digits - 1 - mag)
    return float(round(x * factor) / factor)


def fmt_num(x, digits=4, max_decimals=6):
    """Human-readable number: significant figures, never padded, never e-notation
    for ordinary magnitudes."""
    v = sig(x, digits)
    if v is None:
        return "n/a"
    if v == 0:
        return "0"
    mag = math.floor(math.log10(abs(v)))
    if mag < -4 or (digits - 1 - mag) > max_decimals:
        # below 1e-4 fixed notation would either lose the significant figures or
        # need an absurd number of decimals, so the same digits are printed in
        # scientific notation (published in references/thresholds.md)
        mantissa = v / (10.0 ** mag)
        mantissa = float(round(mantissa, max(1, digits - 1)))
        return "%se%d" % (("%.*f" % (max(1, digits - 1), mantissa)).rstrip("0").rstrip("."), mag)
    decimals = max(0, min(max_decimals, digits - 1 - mag))
    out = "%.*f" % (decimals, v)
    if "." in out:
        out = out.rstrip("0").rstrip(".")
    return out or "0"


def fmt_value(x, digits=4, unit=None, max_decimals=6):
    s = fmt_num(x, digits, max_decimals)
    if unit:
        return "%s %s" % (s, unit)
    return s


def fmt_pct(x, digits=3):
    if x is None:
        return "n/a"
    return "%s%%" % fmt_num(100.0 * x, digits)


def rel_change(base, end):
    if base is None or end is None or base == 0:
        return None
    return (end - base) / abs(base)


def decimals_for_column(decimals):
    """Display decimals implied by the measured resolution of a column."""
    if decimals is None:
        return 6
    return min(6, max(0, int(decimals)))


def significant_figures_of(text):
    """Count significant figures in a raw token (for 'the data carry 3 digits')."""
    s = str(text).strip().replace("\u2212", "-")
    if not s:
        return None
    if "e" in s.lower():
        mantissa = s.lower().split("e")[0]
    else:
        mantissa = s
    digits = [c for c in mantissa if c.isdigit()]
    if not digits:
        return None
    stripped = "".join(digits).lstrip("0")
    return len(stripped) if stripped else 1
