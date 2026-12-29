#!/usr/bin/env python3
"""Dependency-free statistics used by the analysis pipeline.

Implements descriptive statistics, normality/variance diagnostics, Welch and
Student t-tests, one-way ANOVA, Welch ANOVA, Kruskal-Wallis, Mann-Whitney U,
chi-square independence, Pearson/Spearman correlation, Holm correction, OLS
regression with diagnostics, and a small deterministic k-NN classifier.
Only the Python standard library is used; numerical routines follow standard
textbook formulas (Abramowitz & Stegun / Numerical Recipes style incomplete
beta and gamma functions).
"""
from __future__ import annotations

import math
import random
from collections import Counter

from sda_utils import rank_average, rnd


# ---------------------------------------------------------------------------
# Distribution functions
# ---------------------------------------------------------------------------
def _betacf(a, b, x):
    MAXIT = 200
    EPS = 3e-14
    FPMIN = 1e-300
    qab = a + b
    qap = a + 1.0
    qam = a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < FPMIN:
        d = FPMIN
    d = 1.0 / d
    h = d
    for m in range(1, MAXIT + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < FPMIN:
            d = FPMIN
        c = 1.0 + aa / c
        if abs(c) < FPMIN:
            c = FPMIN
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < FPMIN:
            d = FPMIN
        c = 1.0 + aa / c
        if abs(c) < FPMIN:
            c = FPMIN
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < EPS:
            break
    return h


def betai(a, b, x):
    """Regularized incomplete beta function I_x(a, b)."""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    if a <= 0 or b <= 0:
        return None
    lbeta = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
    front = math.exp(lbeta + a * math.log(x) + b * math.log(1.0 - x))
    if x < (a + 1.0) / (a + b + 2.0):
        return front * _betacf(a, b, x) / a
    return 1.0 - front * _betacf(b, a, 1.0 - x) / b


def norm_cdf(z):
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))


def norm_sf(z):
    return 0.5 * math.erfc(z / math.sqrt(2.0))


def norm_ppf(p):
    """Rational approximation (Acklam), accurate to ~1e-9."""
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
    plow = 0.02425
    phigh = 1 - plow
    if p < plow:
        q = math.sqrt(-2 * math.log(p))
        return (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / \
               ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1)
    if p > phigh:
        q = math.sqrt(-2 * math.log(1 - p))
        return -(((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / \
               ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1)
    q = p - 0.5
    r = q * q
    return (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q / \
           (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1)


def _gammainc_series(a, x):
    ap = a
    s = 1.0 / a
    term = s
    for _ in range(300):
        ap += 1.0
        term *= x / ap
        s += term
        if abs(term) < abs(s) * 1e-15:
            break
    return s * math.exp(-x + a * math.log(x) - math.lgamma(a))


def _gammainc_cf(a, x):
    FPMIN = 1e-300
    b = x + 1.0 - a
    c = 1.0 / FPMIN
    d = 1.0 / b if abs(b) > 1e-300 else 1.0 / FPMIN
    h = d
    for i in range(1, 300):
        an = -i * (i - a)
        b += 2.0
        d = an * d + b
        if abs(d) < FPMIN:
            d = FPMIN
        c = b + an / c
        if abs(c) < FPMIN:
            c = FPMIN
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 1e-14:
            break
    return math.exp(-x + a * math.log(x) - math.lgamma(a)) * h


def gammainc_lower(a, x):
    if x <= 0:
        return 0.0
    if x < a + 1.0:
        return _gammainc_series(a, x)
    return 1.0 - _gammainc_cf(a, x)


def chi2_sf(x, df):
    if df <= 0 or x < 0:
        return None
    if x == 0:
        return 1.0
    return max(0.0, min(1.0, 1.0 - gammainc_lower(df / 2.0, x / 2.0)))


def t_cdf(t, df):
    if df <= 0:
        return None
    x = df / (df + t * t)
    ib = betai(df / 2.0, 0.5, x)
    if ib is None:
        return None
    if t >= 0:
        return 1.0 - 0.5 * ib
    return 0.5 * ib


def t_sf_two(t, df):
    if df <= 0:
        return None
    x = df / (df + t * t)
    p = betai(df / 2.0, 0.5, x)
    return None if p is None else max(0.0, min(1.0, p))


def t_ppf(p, df):
    if df <= 0 or p <= 0 or p >= 1:
        return None
    lo, hi = -1e3, 1e3
    for _ in range(100):
        mid = (lo + hi) / 2.0
        c = t_cdf(mid, df)
        if c is None:
            return None
        if c < p:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2.0


def f_sf(f, df1, df2):
    if df1 <= 0 or df2 <= 0 or f < 0:
        return None
    if f == 0:
        return 1.0
    x = df2 / (df2 + df1 * f)
    p = betai(df2 / 2.0, df1 / 2.0, x)
    return None if p is None else max(0.0, min(1.0, p))


# ---------------------------------------------------------------------------
# Descriptive statistics
# ---------------------------------------------------------------------------
def mean(xs):
    return sum(xs) / len(xs) if xs else None


def variance(xs):
    n = len(xs)
    if n < 2:
        return None
    m = sum(xs) / n
    return sum((x - m) ** 2 for x in xs) / (n - 1)


def std(xs):
    v = variance(xs)
    return math.sqrt(v) if v is not None else None


def quantile(sorted_xs, q):
    n = len(sorted_xs)
    if n == 0:
        return None
    if n == 1:
        return sorted_xs[0]
    pos = (n - 1) * q
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return sorted_xs[lo]
    frac = pos - lo
    return sorted_xs[lo] * (1 - frac) + sorted_xs[hi] * frac


def median(xs):
    if not xs:
        return None
    return quantile(sorted(xs), 0.5)


def skewness(xs):
    n = len(xs)
    if n < 3:
        return None
    m = mean(xs)
    m2 = sum((x - m) ** 2 for x in xs) / n
    if m2 <= 0:
        return None
    m3 = sum((x - m) ** 3 for x in xs) / n
    return m3 / (m2 ** 1.5)


def kurtosis_excess(xs):
    n = len(xs)
    if n < 4:
        return None
    m = mean(xs)
    m2 = sum((x - m) ** 2 for x in xs) / n
    if m2 <= 0:
        return None
    m4 = sum((x - m) ** 4 for x in xs) / n
    return m4 / (m2 ** 2) - 3.0


def describe(xs):
    xs = [x for x in xs if x is not None and math.isfinite(x)]
    n = len(xs)
    out = {"n": n}
    if n == 0:
        out.update({k: None for k in [
            "mean", "sd", "se", "median", "q1", "q3", "iqr", "min", "max",
            "cv", "skewness", "kurtosis_excess", "ci95_low", "ci95_high",
            "outliers_iqr", "outliers_mad"]})
        return out
    s = sorted(xs)
    m = mean(xs)
    sd = std(xs)
    q1 = quantile(s, 0.25)
    q3 = quantile(s, 0.75)
    iqr = q3 - q1 if (q1 is not None and q3 is not None) else None
    lo = q1 - 1.5 * iqr if iqr is not None else None
    hi = q3 + 1.5 * iqr if iqr is not None else None
    out_iqr = sum(1 for x in xs if lo is not None and (x < lo or x > hi))
    med = median(xs)
    mad = median([abs(x - med) for x in xs]) if med is not None else None
    if mad and mad > 0:
        out_mad = sum(1 for x in xs if 0.6745 * abs(x - med) / mad > 3.5)
    else:
        out_mad = 0
    se = sd / math.sqrt(n) if sd is not None and n > 0 else None
    ci_lo = ci_hi = None
    if se is not None and n >= 2:
        tcrit = t_ppf(0.975, n - 1)
        if tcrit is not None:
            ci_lo = m - tcrit * se
            ci_hi = m + tcrit * se
    out.update({
        "mean": rnd(m), "sd": rnd(sd), "se": rnd(se), "median": rnd(med),
        "q1": rnd(q1), "q3": rnd(q3), "iqr": rnd(iqr), "min": rnd(s[0]),
        "max": rnd(s[-1]),
        "cv": rnd(sd / m) if (sd is not None and m not in (None, 0)) else None,
        "skewness": rnd(skewness(xs)), "kurtosis_excess": rnd(kurtosis_excess(xs)),
        "ci95_low": rnd(ci_lo), "ci95_high": rnd(ci_hi),
        "outliers_iqr": out_iqr, "outliers_mad": out_mad,
        "fence_low": rnd(lo), "fence_high": rnd(hi),
    })
    return out


def jarque_bera(xs):
    n = len(xs)
    if n < 8:
        return {"statistic": None, "p_value": None, "n": n,
                "note": "n < 8; normality test not computed"}
    s = skewness(xs)
    k = kurtosis_excess(xs)
    if s is None or k is None:
        return {"statistic": None, "p_value": None, "n": n,
                "note": "constant data; normality test undefined"}
    jb = n / 6.0 * (s * s + (k * k) / 4.0)
    return {"statistic": rnd(jb), "p_value": rnd(chi2_sf(jb, 2)), "n": n,
            "skewness": rnd(s), "kurtosis_excess": rnd(k),
            "note": "Jarque-Bera omnibus test (chi-square df=2)"}


# ---------------------------------------------------------------------------
# Group tests
# ---------------------------------------------------------------------------
def levene_brown_forsythe(groups):
    """Median-centred Levene test (Brown-Forsythe). groups: list[list]."""
    usable = [g for g in groups if len(g) >= 2]
    k = len(usable)
    if k < 2:
        return {"statistic": None, "p_value": None, "df1": None, "df2": None,
                "note": "need >=2 groups with n>=2"}
    n_total = sum(len(g) for g in usable)
    if n_total - k <= 0:
        return {"statistic": None, "p_value": None, "df1": k - 1, "df2": n_total - k,
                "note": "insufficient residual df"}
    meds = [median(g) for g in usable]
    z = [[abs(x - med) for x in g] for g, med in zip(usable, meds)]
    grand = sum(sum(zg) for zg in z) / n_total
    ss_between = sum(len(zg) * (mean(zg) - grand) ** 2 for zg in z)
    ss_within = sum(sum((v - mean(zg)) ** 2 for v in zg) for zg in z)
    df1 = k - 1
    df2 = n_total - k
    if ss_within == 0:
        return {"statistic": None, "p_value": None, "df1": df1, "df2": df2,
                "note": "zero within-group dispersion"}
    f = (ss_between / df1) / (ss_within / df2)
    return {"statistic": rnd(f), "p_value": rnd(f_sf(f, df1, df2)),
            "df1": df1, "df2": df2, "method": "Brown-Forsythe (median-centred Levene)"}


def one_way_anova(groups):
    usable = [g for g in groups if len(g) >= 1]
    k = len(usable)
    n_total = sum(len(g) for g in usable)
    if k < 2 or n_total - k <= 0:
        return {"statistic": None, "p_value": None, "df1": None, "df2": None,
                "note": "need >=2 groups and residual df"}
    grand = sum(sum(g) for g in usable) / n_total
    ss_between = sum(len(g) * (mean(g) - grand) ** 2 for g in usable)
    ss_within = sum(sum((x - mean(g)) ** 2 for x in g) for g in usable)
    ss_total = ss_between + ss_within
    df1 = k - 1
    df2 = n_total - k
    if ss_within == 0:
        return {"statistic": None, "p_value": None, "df1": df1, "df2": df2,
                "ss_between": rnd(ss_between), "ss_within": rnd(ss_within),
                "ss_total": rnd(ss_total), "eta_squared": rnd(1.0 if ss_total else None),
                "note": "zero within-group variance; F undefined"}
    f = (ss_between / df1) / (ss_within / df2)
    eta2 = ss_between / ss_total if ss_total else None
    omega2 = (ss_between - df1 * (ss_within / df2)) / (ss_total + ss_within / df2) if ss_total else None
    return {
        "statistic": rnd(f), "p_value": rnd(f_sf(f, df1, df2)),
        "df1": df1, "df2": df2, "ss_between": rnd(ss_between),
        "ss_within": rnd(ss_within), "ss_total": rnd(ss_total),
        "eta_squared": rnd(eta2), "omega_squared": rnd(omega2),
        "mean_square_between": rnd(ss_between / df1),
        "mean_square_within": rnd(ss_within / df2),
        "method": "one-way ANOVA",
    }


def welch_anova(groups):
    usable = [g for g in groups if len(g) >= 2]
    k = len(usable)
    if k < 2:
        return {"statistic": None, "p_value": None, "note": "need >=2 groups with n>=2"}
    ns = [len(g) for g in usable]
    means = [mean(g) for g in usable]
    vars_ = [variance(g) for g in usable]
    if any(v is None for v in vars_):
        return {"statistic": None, "p_value": None, "note": "variance undefined"}
    w = [n / v for n, v in zip(ns, vars_) if v > 0]
    if len(w) < k:
        return {"statistic": None, "p_value": None, "note": "zero variance group"}
    # Recompute with positive variance groups only
    keep = [(n, m, v) for n, m, v in zip(ns, means, vars_) if v > 0]
    ns2 = [x[0] for x in keep]
    ms2 = [x[1] for x in keep]
    vs2 = [x[2] for x in keep]
    w2 = [n / v for n, v in zip(ns2, vs2)]
    wsum = sum(w2)
    weighted_mean = sum(wi * mi for wi, mi in zip(w2, ms2)) / wsum
    num = sum(wi * (mi - weighted_mean) ** 2 for wi, mi in zip(w2, ms2)) / (len(keep) - 1)
    lam = sum((1 - wi / wsum) ** 2 / (ni - 1) for wi, ni in zip(w2, ns2))
    denom = 1 + 2 * (len(keep) - 2) / (len(keep) ** 2 - 1) * lam
    f = num / denom
    df1 = len(keep) - 1
    df2 = (len(keep) ** 2 - 1) / (3 * lam) if lam > 0 else None
    return {"statistic": rnd(f), "p_value": rnd(f_sf(f, df1, df2)) if df2 else None,
            "df1": df1, "df2": rnd(df2),
            "method": "Welch ANOVA (unequal variances)"}


def kruskal_wallis(groups):
    usable = [g for g in groups if len(g) >= 1]
    k = len(usable)
    all_vals = [x for g in usable for x in g]
    n = len(all_vals)
    if k < 2 or n <= k:
        return {"statistic": None, "p_value": None, "note": "insufficient groups/data"}
    ranks = rank_average(all_vals)
    # tie correction
    counts = Counter(all_vals)
    tie_sum = sum(c ** 3 - c for c in counts.values() if c > 1)
    H = 12.0 / (n * (n + 1)) * sum(
        (sum(ranks[sum(len(g2) for g2 in usable[:i]):sum(len(g2) for g2 in usable[:i + 1])]) ** 2) / len(g)
        for i, g in enumerate(usable)
    ) - 3 * (n + 1)
    if len(counts)==1:
        return {'statistic':None,'p_value':None,'df':k-1,'epsilon_squared':None,
                'note':'All observations tied; no rank variation to test.'}
    if tie_sum:
        H /= (1 - tie_sum / (n ** 3 - n))
    df = k - 1
    return {"statistic": rnd(H), "p_value": rnd(chi2_sf(H, df)), "df": df,
            "method": "Kruskal-Wallis rank test",
            "epsilon_squared": rnd(max(0.0, (H - k + 1) / (n - k)))}


def mann_whitney_u(x, y):
    n1, n2 = len(x), len(y)
    if n1 == 0 or n2 == 0:
        return {"statistic": None, "p_value": None, "note": "empty group"}
    combined = list(x) + list(y)
    ranks = rank_average(combined)
    r1 = sum(ranks[:n1])
    u1 = r1 - n1 * (n1 + 1) / 2.0
    u2 = n1 * n2 - u1
    u = min(u1, u2)
    counts = Counter(combined)
    tie_term = sum(c ** 3 - c for c in counts.values() if c > 1)
    has_ties = tie_term > 0
    method = "normal approximation with tie and continuity correction"
    p = None
    if n1 * n2 <= 400 and not has_ties:
        # Exact null distribution of U by dynamic programming:
        # f(i,j,u) = f(i-1,j,u-j) + f(i,j-1,u)
        max_u = n1 * n2
        f = [[[0] * (max_u + 1) for _ in range(n2 + 1)] for _ in range(n1 + 1)]
        f[0][0][0] = 1
        for i in range(n1 + 1):
            for j in range(n2 + 1):
                if i == 0 and j == 0:
                    continue
                for uu in range(max_u + 1):
                    val = 0
                    if i > 0 and uu - j >= 0:
                        val += f[i - 1][j][uu - j]
                    if j > 0:
                        val += f[i][j - 1][uu]
                    f[i][j][uu] = val
        total = sum(f[n1][n2])
        u_int = int(round(u))
        if u_int * 2 == max_u:
            p = 1.0
        else:
            left = sum(f[n1][n2][:u_int + 1])
            right = sum(f[n1][n2][max_u - u_int:])
            p = min(1.0, 2.0 * min(left, right) / total)
        method = "exact Mann-Whitney U (no ties, n1*n2 <= 400)"
    else:
        mu = n1 * n2 / 2.0
        n = n1 + n2
        tie_corr = tie_term / (n * (n - 1)) if n > 1 else 0
        var = n1 * n2 / 12.0 * ((n + 1) - tie_corr)
        if var <= 0:
            return {
                "u1": rnd(u1), "u2": rnd(u2), "statistic": rnd(u),
                "p_value": None, "note": "zero variance under ties",
                "method": "normal approximation"}
        z = max(0.0, mu - u - 0.5) / math.sqrt(var)
        p = min(1.0, 2.0 * norm_sf(abs(z)))
    return {
        "u1": rnd(u1), "u2": rnd(u2), "statistic": rnd(u),
        "p_value": rnd(p), "method": method,
        "rank_biserial": rnd(2 * u1 / (n1 * n2) - 1) if n1 * n2 else None,
        "n1": n1, "n2": n2,
    }


def pooled_student_t(x, y):
    n1, n2 = len(x), len(y)
    if n1 < 2 or n2 < 2:
        return {"statistic": None, "p_value": None, "note": "need n>=2 per group"}
    m1, m2 = mean(x), mean(y)
    v1, v2 = variance(x), variance(y)
    df = n1 + n2 - 2
    sp2 = ((n1 - 1) * v1 + (n2 - 1) * v2) / df
    if sp2 <= 0:
        return {"statistic": None, "p_value": None, "df": df, "mean_diff": rnd(m1 - m2),
                "note": "zero pooled variance"}
    se = math.sqrt(sp2 * (1 / n1 + 1 / n2))
    t = (m1 - m2) / se
    tcrit = t_ppf(0.975, df)
    return {
        "statistic": rnd(t), "p_value": rnd(t_sf_two(t, df)), "df": df,
        "se": rnd(se), "mean_diff": rnd(m1 - m2),
        "ci95_low": rnd((m1 - m2) - tcrit * se) if tcrit is not None else None,
        "ci95_high": rnd((m1 - m2) + tcrit * se) if tcrit is not None else None,
        "method": "Student two-sample t-test (pooled variance)",
    }


def welch_t(x, y):
    n1, n2 = len(x), len(y)
    if n1 < 2 or n2 < 2:
        return {"statistic": None, "p_value": None, "note": "need n>=2 per group"}
    m1, m2 = mean(x), mean(y)
    v1, v2 = variance(x), variance(y)
    a, b = v1 / n1, v2 / n2
    se2 = a + b
    if se2 <= 0:
        return {"statistic": None, "p_value": None, "mean_diff": rnd(m1 - m2),
                "note": "zero standard error"}
    se = math.sqrt(se2)
    t = (m1 - m2) / se
    df = se2 ** 2 / ((a ** 2) / (n1 - 1) + (b ** 2) / (n2 - 1))
    tcrit = t_ppf(0.975, df)
    return {
        "statistic": rnd(t), "p_value": rnd(t_sf_two(t, df)), "df": rnd(df),
        "se": rnd(se), "mean_diff": rnd(m1 - m2),
        "ci95_low": rnd((m1 - m2) - tcrit * se) if tcrit is not None else None,
        "ci95_high": rnd((m1 - m2) + tcrit * se) if tcrit is not None else None,
        "method": "Welch two-sample t-test (unequal variances)",
    }


def effect_sizes(x, y):
    n1, n2 = len(x), len(y)
    if n1 < 2 or n2 < 2:
        return {"cohens_d": None, "hedges_g": None}
    v1, v2 = variance(x), variance(y)
    df = n1 + n2 - 2
    sp = math.sqrt(((n1 - 1) * v1 + (n2 - 1) * v2) / df) if df > 0 else None
    if not sp:
        return {"cohens_d": None, "hedges_g": None}
    d = (mean(x) - mean(y)) / sp
    j = 1 - 3 / (4 * df - 1) if df > 1 else 1
    return {"cohens_d": rnd(d), "hedges_g": rnd(d * j),
            "effect_interpretation": interpret_d(d)}


def interpret_d(d):
    if d is None:
        return None
    a = abs(d)
    if a < 0.2:
        return "negligible"
    if a < 0.5:
        return "small"
    if a < 0.8:
        return "medium"
    return "large"


def chi_square_independence(table, row_labels=None, col_labels=None):
    """table: list of rows (counts). Returns chi2, p, df, Cramer's V."""
    rows = [r for r in table if sum(r) > 0]
    if len(rows) < 2:
        return {"statistic": None, "p_value": None, "note": "need >=2 rows"}
    k = len(rows)
    m = len(rows[0])
    if m < 2 or any(len(r) != m for r in rows):
        return {"statistic": None, "p_value": None, "note": "need >=2 columns and rectangular table"}
    total = sum(sum(r) for r in rows)
    row_sums = [sum(r) for r in rows]
    col_sums = [sum(rows[i][j] for i in range(k)) for j in range(m)]
    chi2 = 0.0
    expected = []
    min_expected = None
    for i in range(k):
        erow = []
        for j in range(m):
            e = row_sums[i] * col_sums[j] / total if total else 0
            erow.append(e)
            if e > 0:
                chi2 += (rows[i][j] - e) ** 2 / e
            if min_expected is None or e < min_expected:
                min_expected = e
        expected.append(erow)
    df = (k - 1) * (m - 1)
    v = math.sqrt(chi2 / (total * min(k - 1, m - 1))) if total and min(k - 1, m - 1) > 0 else None
    return {
        "statistic": rnd(chi2), "p_value": rnd(chi2_sf(chi2, df)), "df": df,
        "n": total, "cramers_v": rnd(v), "min_expected": rnd(min_expected),
        "expected": [[rnd(e) for e in row] for row in expected],
        "row_labels": row_labels, "col_labels": col_labels,
        "warning": "some expected counts < 5; chi-square approximation may be unreliable"
        if min_expected is not None and min_expected < 5 else None,
    }


# ---------------------------------------------------------------------------
# Correlation
# ---------------------------------------------------------------------------
def pearson(x, y):
    n = len(x)
    if n < 3:
        return {"n": n, "r": None, "p_value": None, "note": "n < 3"}
    mx, my = mean(x), mean(y)
    sx = sum((v - mx) ** 2 for v in x)
    sy = sum((v - my) ** 2 for v in y)
    if sx <= 0 or sy <= 0:
        return {"n": n, "r": None, "p_value": None, "note": "constant variable"}
    cov = sum((a - mx) * (b - my) for a, b in zip(x, y))
    r = cov / math.sqrt(sx * sy)
    r = max(-1.0, min(1.0, r))
    if abs(r) >= 1.0:
        return {"n": n, "r": rnd(r), "p_value": 0.0, "df": n - 2,
                "method": "Pearson r", "note": "perfect linear relation"}
    t = r * math.sqrt((n - 2) / (1 - r * r))
    return {"n": n, "r": rnd(r), "p_value": rnd(t_sf_two(t, n - 2)),
            "df": n - 2, "t": rnd(t), "method": "Pearson r"}


def spearman(x, y):
    n = len(x)
    if n < 3:
        return {"n": n, "rho": None, "p_value": None, "note": "n < 3"}
    if len(set(round(v, 12) for v in x)) == 1 or len(set(round(v, 12) for v in y)) == 1:
        return {"n": n, "rho": None, "p_value": None, "note": "constant variable"}
    rx = rank_average(x)
    ry = rank_average(y)
    res = pearson(rx, ry)
    out = {"n": n, "rho": res.get("r"), "p_value": res.get("p_value"),
           "method": "Spearman rho (average ranks, t approximation)"}
    if out.get("note"):
        out["note"] = res["note"]
    return out


def correlation_matrix(columns, numeric_data, alpha=0.05):
    """numeric_data: dict name -> list of values (same length, None allowed)."""
    names = list(columns)
    n_pairs = len(names) * (len(names) - 1) // 2
    pairs = []
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            a, b = names[i], names[j]
            xs, ys = [], []
            for va, vb in zip(numeric_data[a], numeric_data[b]):
                if va is not None and vb is not None:
                    xs.append(va)
                    ys.append(vb)
            pr = pearson(xs, ys)
            sp = spearman(xs, ys)
            pairs.append({
                "x": a, "y": b, "n": len(xs), "pearson_r": pr.get("r"),
                "pearson_p": pr.get("p_value"), "spearman_rho": sp.get("rho"),
                "spearman_p": sp.get("p_value"), "note": pr.get("note"),
            })
    # Holm correction across all pairwise Pearson p-values
    valid_idx = [i for i, p in enumerate(pairs) if p["pearson_p"] is not None]
    ordered = sorted(valid_idx, key=lambda i: pairs[i]["pearson_p"])
    m = len(ordered)
    prev = 0.0
    for rank_i, idx in enumerate(ordered):
        adj = min(1.0, pairs[idx]["pearson_p"] * (m - rank_i))
        prev = max(prev, adj)
        pairs[idx]["pearson_p_holm"] = rnd(prev)
    available={name:sum(x is not None for x in numeric_data[name]) for name in names}
    return {"pairs": pairs, "n_variables": len(names), "n_pairs": len(pairs),
            "multiple_testing": "Holm-Bonferroni across all Pearson pair p-values",
            "matrix_r": [[_lookup_r(pairs, names[i], names[j], "pearson_r")
                          for j in range(len(names))] for i in range(len(names))],
            "matrix_n": [[_pair_n(pairs, names[i], names[j], available[names[i]])
                          for j in range(len(names))] for i in range(len(names))]}


def _lookup_r(pairs, a, b, key):
    if a == b:
        return 1.0
    for p in pairs:
        if (p["x"] == a and p["y"] == b) or (p["x"] == b and p["y"] == a):
            return p.get(key)
    return None


def _pair_n(pairs, a, b, default):
    if a == b:
        return default
    for p in pairs:
        if (p["x"] == a and p["y"] == b) or (p["x"] == b and p["y"] == a):
            return p["n"]
    return None


def holm_bonferroni(pvals):
    """Return adjusted p-values in original order; None stays None."""
    valid = [i for i, p in enumerate(pvals) if p is not None]
    out = [None] * len(pvals)
    ordered = sorted(valid, key=lambda i: pvals[i])
    m = len(ordered)
    prev = 0.0
    for k, idx in enumerate(ordered):
        adj = min(1.0, pvals[idx] * (m - k))
        prev = max(prev, adj)
        out[idx] = rnd(prev)
    return out


# ---------------------------------------------------------------------------
# Linear algebra / OLS regression
# ---------------------------------------------------------------------------
def _solve_linear(A, b):
    """Gaussian elimination with partial pivoting; returns None if singular."""
    n = len(A)
    M = [list(map(float, A[i])) + [float(b[i])] for i in range(n)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(M[r][col]))
        if abs(M[piv][col]) < 1e-12:
            return None
        M[col], M[piv] = M[piv], M[col]
        pv = M[col][col]
        for j in range(col, n + 1):
            M[col][j] /= pv
        for r in range(n):
            if r != col and abs(M[r][col]) > 1e-18:
                factor = M[r][col]
                for j in range(col, n + 1):
                    M[r][j] -= factor * M[col][j]
    return [M[i][n] for i in range(n)]


def _invert_matrix(A):
    n = len(A)
    aug = [list(map(float, A[i])) + [1.0 if i == j else 0.0 for j in range(n)]
           for i in range(n)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(aug[r][col]))
        if abs(aug[piv][col]) < 1e-12:
            return None
        aug[col], aug[piv] = aug[piv], aug[col]
        pv = aug[col][col]
        for j in range(2 * n):
            aug[col][j] /= pv
        for r in range(n):
            if r != col and abs(aug[r][col]) > 1e-18:
                f = aug[r][col]
                for j in range(2 * n):
                    aug[r][j] -= f * aug[col][j]
    return [row[n:] for row in aug]


def ols_regression(predictor_names, X, y):
    """Fit y = b0 + sum bj*xj with standard errors and diagnostics.

    X is a list of rows (length p) aligned with y. Returns a JSON-ready dict.
    """
    n = len(y)
    p = len(predictor_names)
    if n < 3 or p < 1:
        return {"status": "skipped", "reason": "need >=3 observations and >=1 predictor",
                "n": n, "predictors": predictor_names}
    if n <= p + 1:
        return {"status": "skipped", "reason": "n <= predictors + 1; residual df <= 0",
                "n": n, "predictors": predictor_names}

    # Center and scale predictors for numerical stability, then transform back.
    xmeans = [sum(X[i][j] for i in range(n)) / n for j in range(p)]
    xsd = []
    usable = []
    for j in range(p):
        v = sum((X[i][j] - xmeans[j]) ** 2 for i in range(n)) / (n - 1)
        s = math.sqrt(v) if v > 0 else 0.0
        if s > 0:
            xsd.append(s)
            usable.append(j)
    if not usable:
        return {"status": "skipped", "reason": "all predictors are constant", "n": n}
    names_u = [predictor_names[j] for j in usable]
    k = len(usable)
    if n <= k + 1:
        return {"status": "skipped", "reason": "not enough residual df after dropping constant predictors",
                "n": n, "predictors": names_u}
    ybar = sum(y) / n
    Z = [[(X[i][j] - xmeans[j]) / xsd[j] for j in range(p)] for i in range(n)]
    # Keep only usable columns in Z order
    Zu = [[row[j] for j in usable] for row in Z]
    ZtZ = [[sum(Zu[i][a] * Zu[i][b] for i in range(n)) for b in range(k)] for a in range(k)]
    Zty = [sum(Zu[i][a] * (y[i] - ybar) for i in range(n)) for a in range(k)]
    inv = _invert_matrix(ZtZ)
    if inv is None:
        return {"status": "skipped", "reason": "singular design matrix (collinear predictors)",
                "n": n, "predictors": names_u}
    bz = [sum(inv[a][b] * Zty[b] for b in range(k)) for a in range(k)]
    yhat = [ybar + sum(Zu[i][a] * bz[a] for a in range(k)) for i in range(n)]
    resid = [y[i] - yhat[i] for i in range(n)]
    sse = sum(r * r for r in resid)
    sst = sum((v - ybar) ** 2 for v in y)
    df_resid = n - k - 1
    mse = sse / df_resid
    r2 = 1 - sse / sst if sst > 0 else None
    adj_r2 = 1 - (1 - r2) * (n - 1) / df_resid if r2 is not None else None
    rmse = math.sqrt(sse / n)
    mae = sum(abs(r) for r in resid) / n
    # Transform standardized coefficients back to original units
    coefs = []
    intercept = ybar - sum(bz[a] * xmeans[usable[a]] / xsd[usable[a]] for a in range(k))
    for a in range(k):
        j = usable[a]
        beta = bz[a] / xsd[j]
        se_std = math.sqrt(max(mse * inv[a][a], 0.0))
        se = se_std / xsd[j]
        t_stat = beta / se if se > 0 else None
        pval = t_sf_two(t_stat, df_resid) if t_stat is not None else None
        tcrit = t_ppf(0.975, df_resid)
        coefs.append({
            "predictor": names_u[a], "coefficient": rnd(beta), "std_error": rnd(se),
            "t_statistic": rnd(t_stat), "p_value": rnd(pval),
            "ci95_low": rnd(beta - tcrit * se) if tcrit is not None else None,
            "ci95_high": rnd(beta + tcrit * se) if tcrit is not None else None,
            "standardized_coefficient": rnd(bz[a]),
        })
    # Intercept standard error: ybar is independent of centred slopes, so
    # Var(b0) = mse * (1/n + xbar' D^-1 inv D^-1 xbar).
    im = [xmeans[usable[a]] / xsd[usable[a]] for a in range(k)]
    quad = 0.0
    for a in range(k):
        for b in range(k):
            quad += im[a] * inv[a][b] * im[b]
    v_one = 1.0 / n + quad
    se_int = math.sqrt(max(mse * v_one, 0.0)) if mse >= 0 else None
    t_int = intercept / se_int if se_int and se_int > 0 else None
    intercept_row = {
        "predictor": "(intercept)", "coefficient": rnd(intercept),
        "std_error": rnd(se_int), "t_statistic": rnd(t_int),
        "p_value": rnd(t_sf_two(t_int, df_resid)) if t_int is not None else None,
    }
    # VIF via inverse of standardized predictor correlation matrix
    corr = [[sum(Zu[i][a] * Zu[i][b] for i in range(n)) / (n - 1) for b in range(k)] for a in range(k)]
    inv_corr = _invert_matrix(corr)
    vif = {}
    if inv_corr is not None:
        vif = {names_u[a]: rnd(inv_corr[a][a]) for a in range(k)}
        for c in coefs:
            c["vif"] = vif.get(c["predictor"])
    # Model-level F test
    if k > 0 and sse > 0:
        f_stat = ((sst - sse) / k) / (sse / df_resid)
        f_p = f_sf(f_stat, k, df_resid)
    else:
        f_stat = f_p = None
    resid_s = sorted(resid)
    q1 = quantile(resid_s, 0.25)
    q3 = quantile(resid_s, 0.75)
    iqr = (q3 - q1) if (q1 is not None and q3 is not None) else None
    resid_outliers = 0
    if iqr is not None and iqr > 0:
        lo, hi = q1 - 1.5 * iqr, q3 + 1.5 * iqr
        resid_outliers = sum(1 for r in resid if r < lo or r > hi)
    jb = jarque_bera(resid)
    # Deterministic holdout (80/20) if enough data
    holdout = None
    if n >= 30:
        rng = random.Random(20261202)
        idx = list(range(n))
        rng.shuffle(idx)
        n_test = max(2, int(round(n * 0.2)))
        test_idx = set(idx[:n_test])
        train = [i for i in range(n) if i not in test_idx]
        test = sorted(test_idx)
        # Fit using the same standardized solver on train
        Xtr = [X[i] for i in train]
        ytr = [y[i] for i in train]
        Xte = [X[i] for i in test]
        yte = [y[i] for i in test]
        nt = len(ytr)
        xm = [sum(Xtr[i][j] for i in range(nt)) / nt for j in usable]
        xs = []
        ok = True
        for jj, j in enumerate(usable):
            v = sum((Xtr[i][j] - xm[jj]) ** 2 for i in range(nt)) / (nt - 1)
            s = math.sqrt(v) if v > 0 else 0.0
            if s <= 0:
                ok = False
            xs.append(s)
        if ok and nt > k + 1:
            ybar_t = sum(ytr) / nt
            Ztr = [[(Xtr[i][j] - xm[jj]) / xs[jj] for jj, j in enumerate(usable)] for i in range(nt)]
            ZtZt = [[sum(Ztr[i][a] * Ztr[i][b] for i in range(nt)) for b in range(k)] for a in range(k)]
            Ztyt = [sum(Ztr[i][a] * (ytr[i] - ybar_t) for i in range(nt)) for a in range(k)]
            invt = _invert_matrix(ZtZt)
            if invt is not None:
                bzt = [sum(invt[a][b] * Ztyt[b] for b in range(k)) for a in range(k)]
                pred = [ybar_t + sum(((Xte[i][j] - xm[jj]) / xs[jj]) * bzt[jj]
                                     for jj, j in enumerate(usable)) for i in range(len(test))]
                sse_t = sum((yte[i] - pred[i]) ** 2 for i in range(len(test)))
                mse_test = sse_t / len(test)
                mean_te = sum(yte) / len(yte)
                sst_t = sum((v - mean_te) ** 2 for v in yte)
                holdout = {
                    "split": "deterministic 80/20 shuffle (seed 20261202)",
                    "n_train": nt, "n_test": len(test),
                    "test_r2": rnd(1 - sse_t / sst_t) if sst_t > 0 else None,
                    "test_rmse": rnd(math.sqrt(mse_test)),
                    "test_mae": rnd(sum(abs(yte[i] - pred[i]) for i in range(len(test))) / len(test)),
                    "caveat": "single small holdout; illustrative, not a benchmark score",
                }
    return {
        "status": "ok", "method": "ordinary least squares (centered/scaled solve)",
        "n": n, "n_predictors": k, "predictors": names_u,
        "response_mean": rnd(ybar), "df_residual": df_resid,
        "intercept": intercept_row, "coefficients": coefs,
        "r_squared": rnd(r2), "adjusted_r_squared": rnd(adj_r2),
        "f_statistic": rnd(f_stat), "f_p_value": rnd(f_p),
        "rmse": rnd(rmse), "mae": rnd(mae), "sse": rnd(sse), "sst": rnd(sst),
        "residual_diagnostics": {
            "mean": rnd(mean(resid)), "sd": rnd(std(resid)),
            "skewness": rnd(skewness(resid)), "kurtosis_excess": rnd(kurtosis_excess(resid)),
            "jarque_bera": jb, "iqr_outliers": resid_outliers,
        },
        "vif": vif,
        "holdout": holdout,
        "predictions": [rnd(v) for v in yhat],
        "residuals": [rnd(v) for v in resid],
        "dropped_constant_predictors": [predictor_names[j] for j in range(p) if j not in usable],
    }


# ---------------------------------------------------------------------------
# k-NN classifier (deterministic, optional)
# ---------------------------------------------------------------------------
def knn_classify(feature_names, X, labels, k=5, seed=20261202):
    n = len(labels)
    classes = sorted(set(labels))
    if n < 10 or len(classes) < 2 or not feature_names:
        return {"status": "skipped",
                "reason": "need >=10 rows, >=2 classes and >=1 numeric feature",
                "n": n, "classes": len(classes)}
    d = len(feature_names)
    # Standardize using training split only
    rng = random.Random(seed)
    idx = list(range(n))
    rng.shuffle(idx)
    n_test = max(2, int(round(n * 0.2)))
    test_idx = sorted(idx[:n_test])
    train_idx = sorted(idx[n_test:])
    if len(train_idx) < k + 1:
        return {"status": "skipped", "reason": "too few training rows", "n": n}
    me = [sum(X[i][j] for i in train_idx) / len(train_idx) for j in range(d)]
    sd = []
    for j in range(d):
        v = sum((X[i][j] - me[j]) ** 2 for i in train_idx) / max(1, len(train_idx) - 1)
        s = math.sqrt(v) if v > 0 else 0.0
        sd.append(s if s > 0 else 1.0)
    Z = [[(X[i][j] - me[j]) / sd[j] for j in range(d)] for i in range(n)]
    k_eff = min(k, len(train_idx))
    if k_eff % 2 == 0 and k_eff > 1:
        k_eff -= 1
    correct = 0
    confusion = {c: {c2: 0 for c2 in classes} for c in classes}
    y_true = []
    y_pred = []
    for i in test_idx:
        dists = []
        for j in train_idx:
            dist = math.sqrt(sum((Z[i][a] - Z[j][a]) ** 2 for a in range(d)))
            dists.append((dist, j))
        dists.sort(key=lambda t: (t[0], t[1]))
        top = [labels[j] for _, j in dists[:k_eff]]
        counts = Counter(top)
        best = sorted(counts.items(), key=lambda kv: (-kv[1], str(kv[0])))[0][0]
        true = labels[i]
        confusion[true][best] += 1
        y_true.append(true)
        y_pred.append(best)
        if best == true:
            correct += 1
    per_class = {}
    for c in classes:
        tp = confusion[c][c]
        fp = sum(confusion[o][c] for o in classes if o != c)
        fn = sum(confusion[c][o] for o in classes if o != c)
        prec = tp / (tp + fp) if (tp + fp) else 0.0
        rec = tp / (tp + fn) if (tp + fn) else 0.0
        f1 = 2 * prec * rec / (prec + rec) if (prec + rec) else 0.0
        per_class[str(c)] = {"precision": rnd(prec), "recall": rnd(rec), "f1": rnd(f1),
                             "support": sum(confusion[c].values())}
    macro_f1 = sum(v["f1"] for v in per_class.values()) / len(per_class)
    return {
        "status": "ok", "method": "k-nearest neighbours (z-score features, Euclidean)",
        "k": k_eff, "n": n, "n_train": len(train_idx), "n_test": len(test_idx),
        "classes": [str(c) for c in classes],
        "accuracy": rnd(correct / len(test_idx)),
        "macro_f1": rnd(macro_f1),
        "per_class": per_class,
        "confusion_matrix": {
            "labels": [str(c) for c in classes],
            "matrix": [[confusion[r][c] for c in classes] for r in classes],
        },
        "split": "deterministic 80/20 shuffle (seed 20261202)",
        "caveat": "illustrative baseline on one small split; not a benchmark score",
        "features": feature_names,
    }
