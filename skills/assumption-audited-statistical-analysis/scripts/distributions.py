#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""distributions -- standard-library-only probability distributions.

Everything the statistical engine needs to produce p values and confidence
intervals without SciPy: the normal, Student-t, F, chi-square families and their
non-central versions (used for effect-size intervals), plus the Wilson score
interval and the Fisher z transform.

Accuracy target: |error| < 1e-9 against a reference implementation for the
central distributions, and < 1e-6 for the non-central ones, over the ranges the
engine actually uses.  See ``tests/run_tests.py`` for the pinned values.

No third-party import is used anywhere in this file.
"""

from __future__ import annotations

import math

EULER = 0.577215664901532860606512090082402431

# ---------------------------------------------------------------------------
# Normal distribution
# ---------------------------------------------------------------------------


def norm_pdf(z):
    return math.exp(-0.5 * z * z) / math.sqrt(2.0 * math.pi)


def norm_cdf(z):
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))


def norm_sf(z):
    return 0.5 * math.erfc(z / math.sqrt(2.0))


def norm_ppf(p):
    """Inverse standard-normal CDF (Acklam rational approximation + refine)."""
    if p <= 0.0:
        return -math.inf
    if p >= 1.0:
        return math.inf
    a = [-3.969683028665376e+01, 2.209460984245205e+02, -2.759285104469687e+02,
         1.383577518672690e+02, -3.066479806614716e+01, 2.506628277459239e+00]
    b = [-5.447609879822406e+01, 1.615858368580409e+02, -1.556989798598866e+02,
         6.680131188771972e+01, -1.328068155288572e+01]
    c = [-7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e+00,
         -2.549732539343734e+00, 4.374664141464968e+00, 2.938163982698783e+00]
    d = [7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e+00,
         3.754408661907416e+00]
    plow, phigh = 0.02425, 1.0 - 0.02425
    if p < plow:
        q = math.sqrt(-2.0 * math.log(p))
        x = (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / \
            ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0)
    elif p <= phigh:
        q = p - 0.5
        r = q * q
        x = (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q / \
            (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1.0)
    else:
        q = math.sqrt(-2.0 * math.log(1.0 - p))
        x = -(((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / \
            ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0)
    # One Halley refinement step keeps |error| near machine precision.
    e = norm_cdf(x) - p
    u = e * math.sqrt(2.0 * math.pi) * math.exp(x * x / 2.0)
    x = x - u / (1.0 + x * u / 2.0)
    return x


# ---------------------------------------------------------------------------
# Incomplete beta / gamma
# ---------------------------------------------------------------------------


def _betacf(a, b, x):
    """Continued fraction for the incomplete beta function (Lentz)."""
    tiny = 1e-300
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < tiny:
        d = tiny
    d = 1.0 / d
    h = d
    for m in range(1, 400):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < tiny:
            d = tiny
        c = 1.0 + aa / c
        if abs(c) < tiny:
            c = tiny
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < tiny:
            d = tiny
        c = 1.0 + aa / c
        if abs(c) < tiny:
            c = tiny
        d = 1.0 / d
        de = d * c
        h *= de
        if abs(de - 1.0) < 3e-16:
            break
    return h


def betai(a, b, x):
    """Regularised incomplete beta I_x(a, b)."""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    ln_bt = (math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
             + a * math.log(x) + b * math.log(1.0 - x))
    bt = math.exp(ln_bt)
    if x < (a + 1.0) / (a + b + 2.0):
        return bt * _betacf(a, b, x) / a
    return 1.0 - bt * _betacf(b, a, 1.0 - x) / b


def _gser(a, x):
    """Regularised lower incomplete gamma P(a, x) by series."""
    if x <= 0.0:
        return 0.0
    gln = math.lgamma(a)
    ap = a
    total = 1.0 / a
    delta = total
    for _ in range(1000):
        ap += 1.0
        delta *= x / ap
        total += delta
        if abs(delta) < abs(total) * 3e-16:
            break
    return total * math.exp(-x + a * math.log(x) - gln)


def _gcf(a, x):
    """Regularised upper incomplete gamma Q(a, x) by continued fraction."""
    tiny = 1e-300
    gln = math.lgamma(a)
    b = x + 1.0 - a
    c = 1.0 / tiny
    d = 1.0 / b
    h = d
    for i in range(1, 1000):
        an = -i * (i - a)
        b += 2.0
        d = an * d + b
        if abs(d) < tiny:
            d = tiny
        c = b + an / c
        if abs(c) < tiny:
            c = tiny
        d = 1.0 / d
        de = d * c
        h *= de
        if abs(de - 1.0) < 3e-16:
            break
    return math.exp(-x + a * math.log(x) - gln) * h


def gammainc_p(a, x):
    """Regularised lower incomplete gamma function P(a, x)."""
    if x < 0.0 or a <= 0.0:
        raise ValueError("gammainc_p domain")
    if x == 0.0:
        return 0.0
    if x < a + 1.0:
        return _gser(a, x)
    return 1.0 - _gcf(a, x)


def gammainc_q(a, x):
    """Regularised upper incomplete gamma function Q(a, x)."""
    if x < 0.0 or a <= 0.0:
        raise ValueError("gammainc_q domain")
    if x == 0.0:
        return 1.0
    if x < a + 1.0:
        return 1.0 - _gser(a, x)
    return _gcf(a, x)


# ---------------------------------------------------------------------------
# Student t
# ---------------------------------------------------------------------------


def student_t_cdf(t, df):
    if df <= 0:
        raise ValueError("df must be positive")
    x = df / (df + t * t)
    tail = 0.5 * betai(df / 2.0, 0.5, x)
    return 1.0 - tail if t > 0 else tail


def student_t_sf(t, df):
    return 1.0 - student_t_cdf(t, df)


def student_t_pdf(t, df):
    lg = math.lgamma((df + 1.0) / 2.0) - math.lgamma(df / 2.0)
    return (math.exp(lg) / math.sqrt(df * math.pi)) * \
        (1.0 + t * t / df) ** (-(df + 1.0) / 2.0)


def student_t_ppf(p, df):
    if not 0.0 < p < 1.0:
        return -math.inf if p <= 0 else math.inf
    if p == 0.5:
        return 0.0
    # Cornish-Fisher initial guess from the standard normal quantile.
    z = norm_ppf(p)
    g1 = (z ** 3 + z) / 4.0
    g2 = (5.0 * z ** 5 + 16.0 * z ** 3 + 3.0 * z) / 96.0
    g3 = (3.0 * z ** 7 + 19.0 * z ** 5 + 17.0 * z ** 3 - 15.0 * z) / 384.0
    g4 = (79.0 * z ** 9 + 776.0 * z ** 7 + 1482.0 * z ** 5
          - 1920.0 * z ** 3 - 945.0 * z) / 92160.0
    x = z + g1 / df + g2 / df ** 2 + g3 / df ** 3 + g4 / df ** 4
    for _ in range(60):
        diff = student_t_cdf(x, df) - p
        if diff == 0.0:
            break
        step = diff / max(student_t_pdf(x, df), 1e-300)
        x -= step
        if abs(step) < 1e-13:
            break
    return x


def student_t_pvalue(t, df, tail="two-sided"):
    if tail == "two-sided":
        return 2.0 * student_t_sf(abs(t), df)
    if tail == "greater":
        return student_t_sf(t, df)
    return student_t_cdf(t, df)


# ---------------------------------------------------------------------------
# F
# ---------------------------------------------------------------------------


def f_cdf(f, d1, d2):
    if f <= 0.0:
        return 0.0
    x = d1 * f / (d1 * f + d2)
    return betai(d1 / 2.0, d2 / 2.0, x)


def f_sf(f, d1, d2):
    return 1.0 - f_cdf(f, d1, d2)


def f_ppf(p, d1, d2):
    if not 0.0 < p < 1.0:
        return math.inf if p >= 1 else 0.0
    lo, hi = 0.0, 1.0
    while f_cdf(hi, d1, d2) < p and hi < 1e12:
        hi *= 2.0
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if f_cdf(mid, d1, d2) < p:
            lo = mid
        else:
            hi = mid
        if hi - lo < 1e-13 * max(1.0, hi):
            break
    return 0.5 * (lo + hi)


def f_pvalue(f, d1, d2, tail="greater"):
    if tail == "greater":
        return f_sf(f, d1, d2)
    return f_cdf(f, d1, d2)


# ---------------------------------------------------------------------------
# Chi-square
# ---------------------------------------------------------------------------


def chi2_cdf(x, k):
    if x <= 0.0:
        return 0.0
    return gammainc_p(k / 2.0, x / 2.0)


def chi2_sf(x, k):
    return 1.0 - chi2_cdf(x, k)


def chi2_ppf(p, k):
    if not 0.0 < p < 1.0:
        return math.inf if p >= 1 else 0.0
    lo, hi = 0.0, 1.0
    while chi2_cdf(hi, k) < p and hi < 1e12:
        hi *= 2.0
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if chi2_cdf(mid, k) < p:
            lo = mid
        else:
            hi = mid
        if hi - lo < 1e-13 * max(1.0, hi):
            break
    return 0.5 * (lo + hi)


def chi2_pvalue(x, k):
    return chi2_sf(x, k)


# ---------------------------------------------------------------------------
# Non-central distributions (for effect-size intervals)
# ---------------------------------------------------------------------------

_GL_CACHE = {}


def _gauss_legendre(n, a, b):
    """Nodes and weights for Gauss-Legendre quadrature on [a, b]."""
    key = (n, a, b)
    if key in _GL_CACHE:
        return _GL_CACHE[key]
    nodes = [0.0] * n
    weights = [0.0] * n
    for i in range(1, (n + 1) // 2 + 1):
        z = math.cos(math.pi * (i - 0.25) / (n + 0.5))
        for _ in range(100):
            p1, p2 = 1.0, 0.0
            for j in range(1, n + 1):
                p3 = p2
                p2 = p1
                p1 = ((2.0 * j - 1.0) * z * p2 - (j - 1.0) * p3) / j
            pp = n * (z * p1 - p2) / (z * z - 1.0)
            dz = p1 / pp
            z -= dz
            if abs(dz) < 1e-15:
                break
        nodes[i - 1] = -z
        nodes[n - i] = z
        w = 2.0 / ((1.0 - z * z) * pp * pp)
        weights[i - 1] = w
        weights[n - i] = w
    scale = (b - a) / 2.0
    shift = (b + a) / 2.0
    out = ([shift + scale * z for z in nodes], [scale * w for w in weights])
    _GL_CACHE[key] = out
    return out


def noncentral_t_cdf(t, df, ncp):
    """CDF of the non-central Student t with non-centrality ``ncp``.

    ``T = (Z + ncp) / sqrt(V/df)`` with ``Z~N(0,1)`` and ``V~chi2(df)``.  The
    integral is evaluated in log space over the region that carries the chi-square
    mass; for very large df the t statistic is numerically normal, so the normal
    approximation is used (documented as such).
    """
    if df <= 0:
        raise ValueError("df must be positive")
    if df >= 5000:
        return norm_cdf(t - ncp)
    # v = df * z^2; keep the integration range where chi2(df) still has mass.
    vmax = df + 12.0 * math.sqrt(2.0 * df) + 30.0
    zmax = math.sqrt(vmax / df)
    nodes, weights = _gauss_legendre(240, 0.0, zmax)
    log_const = (math.log(2.0) + 0.5 * df * math.log(df)
                 - 0.5 * df * math.log(2.0) - math.lgamma(df / 2.0))
    exponent = df - 1.0
    half_df = -0.5 * df
    total = 0.0
    for z, w in zip(nodes, weights):
        if z <= 0.0:
            continue
        log_i = exponent * math.log(z) + half_df * z * z + log_const
        if log_i < -745.0:
            continue
        total += w * norm_cdf(t * z - ncp) * math.exp(log_i)
    if total < 0.0:
        return 0.0
    if total > 1.0:
        return 1.0
    return total


def noncentral_t_sf(t, df, ncp):
    return 1.0 - noncentral_t_cdf(t, df, ncp)


def _poisson_weights(lam, limit=400, tol=1e-14):
    """Weights e^-lam lam^j / j! with a safe tail cut-off."""
    weights = [math.exp(-lam)]
    for j in range(1, limit):
        weights.append(weights[-1] * lam / j)
        if weights[-1] < tol and j > lam:
            break
    return weights


def noncentral_chi2_cdf(x, k, ncp):
    if x <= 0.0:
        return 0.0
    lam = ncp / 2.0
    total = 0.0
    for j, w in enumerate(_poisson_weights(lam)):
        if w == 0.0:
            continue
        total += w * gammainc_p(k / 2.0 + j, x / 2.0)
    return min(1.0, max(0.0, total))


def noncentral_f_cdf(f, d1, d2, ncp):
    if f <= 0.0:
        return 0.0
    x = d1 * f / (d1 * f + d2)
    lam = ncp / 2.0
    total = 0.0
    for j, w in enumerate(_poisson_weights(lam)):
        if w == 0.0:
            continue
        total += w * betai(d1 / 2.0 + j, d2 / 2.0, x)
    return min(1.0, max(0.0, total))


# ---------------------------------------------------------------------------
# Monotone inversion helpers (used for effect-size intervals)
# ---------------------------------------------------------------------------


def _bisect(func, target, lo, hi, tol=1e-9, max_iter=200):
    flo = func(lo) - target
    fhi = func(hi) - target
    if flo == 0.0:
        return lo
    if fhi == 0.0:
        return hi
    if flo * fhi > 0.0:
        return None
    for _ in range(max_iter):
        mid = 0.5 * (lo + hi)
        fmid = func(mid) - target
        if fmid == 0.0 or (hi - lo) < tol:
            return 0.5 * (lo + hi)
        if flo * fmid < 0.0:
            hi, fhi = mid, fmid
        else:
            lo, flo = mid, fmid
    return 0.5 * (lo + hi)


def _invert(func, target, lo, hi, tol=1e-9):
    """Bisect on ``func`` (decreasing), expanding ``hi`` until it brackets."""
    flo = func(lo) - target
    if flo == 0.0:
        return lo
    fhi = func(hi) - target
    tries = 0
    while flo * fhi > 0.0 and tries < 80:
        hi = hi * 2.0 + 1.0
        fhi = func(hi) - target
        tries += 1
    if flo * fhi > 0.0:
        return None
    return _bisect(func, target, lo, hi, tol)


def noncentral_t_interval(t_obs, df, conf=0.95):
    """CI for the non-centrality parameter of an observed t statistic."""
    alpha = 1.0 - conf
    span = 50.0 + 8.0 * math.sqrt(max(df, 1))
    lo = _invert(lambda n: noncentral_t_cdf(t_obs, df, n), 1.0 - alpha / 2.0,
                 -span, span)
    hi = _invert(lambda n: noncentral_t_cdf(t_obs, df, n), alpha / 2.0,
                 -span, span)
    return lo, hi


def noncentral_chi2_interval(x_obs, k, conf=0.95):
    alpha = 1.0 - conf
    span = max(1.0, x_obs) + 40.0 * math.sqrt(2.0 * max(k, 1)) + 60.0
    lo = _invert(lambda n: noncentral_chi2_cdf(x_obs, k, n), 1.0 - alpha / 2.0,
                 0.0, span)
    hi = _invert(lambda n: noncentral_chi2_cdf(x_obs, k, n), alpha / 2.0,
                 0.0, span)
    # the non-centrality parameter cannot be negative: the lower limit is 0.
    if lo is None:
        lo = 0.0
    return lo, hi


def noncentral_f_interval(f_obs, d1, d2, conf=0.95):
    alpha = 1.0 - conf
    span = 60.0 + 40.0 * max(d1, 1) + 20.0 * math.sqrt(2.0 * max(d2, 1))
    lo = _invert(lambda n: noncentral_f_cdf(f_obs, d1, d2, n), 1.0 - alpha / 2.0,
                 0.0, span)
    hi = _invert(lambda n: noncentral_f_cdf(f_obs, d1, d2, n), alpha / 2.0,
                 0.0, span)
    if lo is None:
        lo = 0.0
    return lo, hi


# ---------------------------------------------------------------------------
# Interval helpers that do not need a full distribution
# ---------------------------------------------------------------------------


def fisher_z_interval(r, n, conf=0.95):
    """CI for a correlation via the Fisher z transform."""
    z = math.atanh(max(-0.999999999, min(0.999999999, r)))
    se = 1.0 / math.sqrt(max(n - 3, 1))
    crit = norm_ppf(1.0 - (1.0 - conf) / 2.0)
    lo = math.tanh(z - crit * se)
    hi = math.tanh(z + crit * se)
    return lo, hi


def wilson_interval(successes, trials, conf=0.95):
    """Wilson score interval for a binomial proportion."""
    if trials <= 0:
        return None, None
    z = norm_ppf(1.0 - (1.0 - conf) / 2.0)
    phat = successes / trials
    denom = 1.0 + z * z / trials
    centre = (phat + z * z / (2.0 * trials)) / denom
    half = (z * math.sqrt(phat * (1.0 - phat) / trials + z * z / (4.0 * trials * trials))) / denom
    return centre - half, centre + half


def log_or_interval(a, b, c, d, conf=0.95):
    """CI for an odds ratio from a 2x2 table with a Haldane-Anscombe correction."""
    if min(a, b, c, d) == 0:
        a, b, c, d = a + 0.5, b + 0.5, c + 0.5, d + 0.5
    log_or = math.log((a * d) / (b * c))
    se = math.sqrt(1.0 / a + 1.0 / b + 1.0 / c + 1.0 / d)
    crit = norm_ppf(1.0 - (1.0 - conf) / 2.0)
    return math.exp(log_or - crit * se), math.exp(log_or + crit * se)
