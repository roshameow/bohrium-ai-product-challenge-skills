"""Core XRD figure audit & repair logic."""
from __future__ import annotations

import math
import re
import statistics
from collections import OrderedDict

from . import textmetrics as tm
from . import geometry as geo
from .svgdom import (
    local, fmt_num, parse_path_points, points_to_path
)

try:
    import numpy as np
except Exception:  # pragma: no cover
    np = None

AUDIT_ID_RE = re.compile(
    r"^(curve-[ab]\d+|sticks-\d+|card-\d+|name-\d+|plabel-\d+-\d+|"
    r"legend-\d+|leghandle-\d+|xtick-[ab]\d+|xlabel-[ab]|ylabel-[ab]|panel-[ab])$"
)
TEXT_ID_RE = re.compile(
    r"^(card-\d+|name-\d+|plabel-\d+-\d+|legend-\d+|xtick-[ab]\d+|"
    r"xlabel-[ab]|ylabel-[ab]|panel-[ab])$"
)
NICE_STEPS = [0.01, 0.02, 0.05, 0.1, 0.2, 0.25, 0.5, 1.0, 2.0, 2.5, 5.0, 10.0, 20.0, 25.0, 50.0, 100.0]


def _norm_ws(s):
    return re.sub(r"\s+", " ", (s or "").strip())


def _majority(values, tie_order=None):
    if not values:
        return None
    counts = {}
    first = {}
    for idx, v in enumerate(values):
        counts[v] = counts.get(v, 0) + 1
        first.setdefault(v, idx)
    order = tie_order or {}

    def key(v):
        return (-counts[v], order.get(v, 999), first[v])

    return sorted(counts.keys(), key=key)[0]


class Auditor:
    def __init__(self, doc, data):
        self.doc = doc
        self.data = data or {}
        self.samples = self.data.get("samples", []) or []
        self.width_cm = float(self.data.get("width_cm") or doc.width_cm)
        self.root_per_pt = doc.root_per_pt
        self.issues = OrderedDict()  # eid -> {"problem": [...], "fix": [...]}
        self.orig_sigs = {}
        self.audit_ids = []
        for eid in doc.by_id:
            if AUDIT_ID_RE.match(eid):
                self.audit_ids.append(eid)
                self.orig_sigs[eid] = doc.id_signature(eid)
        self.panels = {}
        self.curve_polys = {}
        self.axis_segs = []
        self._curve_handled = set()

    # -- bookkeeping --------------------------------------------------------
    def report(self, eid, problem, fix):
        rec = self.issues.get(eid)
        if rec is None:
            rec = {"problem": [], "fix": []}
            self.issues[eid] = rec
        if problem and problem not in rec["problem"]:
            rec["problem"].append(problem)
        if fix and fix not in rec["fix"]:
            rec["fix"].append(fix)

    def issue_list(self):
        out = []
        for eid, rec in self.issues.items():
            out.append({
                "element": eid,
                "problem": "；".join(rec["problem"]) if rec["problem"] else "不符合规范",
                "fix": "；".join(rec["fix"]) if rec["fix"] else "按 data.json 与排版规范修正",
            })
        return out

    def pt(self, v):
        """points -> root user units"""
        return v * self.root_per_pt

    # -- geometry -----------------------------------------------------------
    def refresh_geometry(self):
        self.panels, self.axis_segs = geo.recover_panels(self.doc, self.data)
        self.refresh_curves()

    def refresh_curves(self):
        out = {}
        for p in ("a", "b"):
            for i in range(1, len(self.samples) + 1):
                eid = f"curve-{p}{i}"
                _, polys = self.doc.lines_of_id(eid)
                poly = geo.longest_polyline(polys)
                if poly is not None:
                    out[(p, i)] = poly
        self.curve_polys = out

    def _curve_xy(self, poly):
        xs = [p[0] for p in poly]
        ys = [p[1] for p in poly]
        return xs, ys

    def _fit_curve_to_data(self, poly, panel, two_theta, intensity):
        """Fit y = a*I + b after mapping x via panel; return (a,b,rel_rms,corr).

        Only points whose mapped 2theta lies inside the panel range are used
        (curve paths may extend beyond the visible panel when clipped).
        """
        if np is None or poly is None or len(poly) < 4:
            return None
        t0, t1 = float(two_theta[0]), float(two_theta[-1])
        tmin, tmax = min(t0, t1), max(t0, t1)
        xs = np.array([p[0] for p in poly], dtype=float)
        ys = np.array([p[1] for p in poly], dtype=float)
        ts = (xs - panel.x_left) / panel.scale + panel.xmin
        lo = max(tmin, panel.xmin) - 1e-6
        hi = min(tmax, panel.xmax) + 1e-6
        mask = (ts >= lo) & (ts <= hi)
        if mask.sum() < 4:
            return None
        tt = np.array(sorted(zip(ts[mask], ys[mask])))
        order = np.argsort(np.asarray(two_theta, dtype=float))
        td = np.asarray(two_theta, dtype=float)[order]
        Id = np.asarray(intensity, dtype=float)[order]
        Iv = np.interp(tt[:, 0], td, Id)
        if np.std(Iv) < 1e-12:
            return None
        A = np.vstack([Iv, np.ones_like(Iv)]).T
        coef, *_ = np.linalg.lstsq(A, tt[:, 1], rcond=None)
        pred = A @ coef
        resid = float(np.sqrt(np.mean((pred - tt[:, 1]) ** 2)))
        span = float(max(abs(tt[:, 1].max() - tt[:, 1].min()), 1e-9))
        corr = float(np.corrcoef(Iv, tt[:, 1])[0, 1])
        return float(coef[0]), float(coef[1]), resid / span, corr

    def _sample_arrays(self, i):
        s = self.samples[i - 1]
        tt = s.get("two_theta") or []
        ii = s.get("intensity") or []
        n = min(len(tt), len(ii))
        return tt[:n], ii[:n]

    # -- curve checks -------------------------------------------------------
    def _curve_candidates(self, panel, tt):
        t0, t1 = sorted([float(tt[0]), float(tt[-1])])
        t_lo = max(panel.xmin, t0)
        t_hi = min(panel.xmax, t1)
        cands = []
        if t_hi > t_lo:
            cands.append(("sliced", panel.to_x(t_lo), panel.to_x(t_hi)))
        if abs((t1 - t0) - (t_hi - t_lo)) > 1e-9 and t1 > t0:
            cands.append(("full", panel.to_x(t0), panel.to_x(t1)))
        return cands

    def check_curves(self):
        n = len(self.samples)
        for p in ("a", "b"):
            panel = self.panels.get(p)
            if panel is None:
                continue
            for i in range(1, n + 1):
                eid = f"curve-{p}{i}"
                if eid not in self.doc.by_id:
                    continue
                poly = self.curve_polys.get((p, i))
                if poly is None or len(poly) < 4:
                    continue
                tt, ii = self._sample_arrays(i)
                if len(tt) < 4:
                    continue
                original = self._fit_curve_to_data(poly, panel, tt, ii)
                xs, ys = self._curve_xy(poly)
                act_l, act_r = min(xs), max(xs)
                if abs(act_r - act_l) < 1e-9:
                    continue
                cands = self._curve_candidates(panel, tt)
                fits = []
                for mode, exp_l, exp_r in cands:
                    sx = (exp_r - exp_l) / (act_r - act_l)
                    tx = exp_l - sx * act_l
                    new_poly = [(sx * x + tx, y) for x, y in poly]
                    fit = self._fit_curve_to_data(new_poly, panel, tt, ii)
                    if fit is None:
                        continue
                    slope, intercept, rel, corr = fit
                    if rel < 0.09 and corr < -0.85 and slope < 0:
                        fits.append((rel, mode, sx, tx, exp_l, exp_r))
                if fits:
                    fits.sort(key=lambda f: f[0])
                    rel, mode, sx, tx, exp_l, exp_r = fits[0]
                    width = max(exp_r - exp_l, 1e-6)
                    tol = max(self.pt(1.2), 0.008 * width)
                    # Do not redraw intensities or substitute a different sample.
                    # Only apply demonstrable affine x-axis registration errors,
                    # confirmed by the supplied observations, not endpoint jitter.
                    if (max(abs(act_l-exp_l), abs(act_r-exp_r)) > tol
                            and original is not None and original[2] > max(0.015, 3*rel)
                            and rel < 0.035 and .65 < sx < 1.5):
                        self._apply_curve_affine(eid, panel, sx, tx, act_l, act_r, exp_l, exp_r)

    def _apply_curve_affine(self, eid, panel, sx, tx, act_l, act_r, exp_l, exp_r):
        root_m = (sx, 0.0, 0.0, 1.0, tx, 0.0)
        shapes = self.doc.shapes_in(eid)
        touched = False
        for sh in shapes:
            if local(sh.tag) in ("path", "line", "polyline", "polygon"):
                self.doc.rewrite_shape_with_root_matrix(sh, root_m)
                touched = True
        if not touched:
            return False
        self.refresh_geometry_after_curve()
        max_dev_pt = max(abs(act_l - exp_l), abs(act_r - exp_r)) / self.root_per_pt
        self.report(
            eid,
            f"曲线横向位置/比例与坐标轴刻度不一致（相对 data.json 的 2θ 范围偏离 {max_dev_pt:.1f} pt）",
            "按横轴刻度映射恢复曲线 x 坐标（平移/缩放），保持曲线形状、强度与颜色不变",
        )
        return True

    def refresh_geometry_after_curve(self):
        self.panels, self.axis_segs = geo.recover_panels(self.doc, self.data)
        self.refresh_curves()

    def _stick_subpaths(self, eid):
        """List of dicts describing each stick line: shape, sub-index, xc."""
        entries = []
        for sh in self.doc.shapes_in(eid):
            if not self.doc.shape_visible_stroke(sh) and local(sh.tag) != "line":
                continue
            tag = local(sh.tag)
            ctm = self.doc.ctm(sh)
            from .svgdom import mat_point, NUM_RE
            if tag == "line":
                x1 = float(sh.get("x1", 0) or 0)
                x2 = float(sh.get("x2", 0) or 0)
                p1 = mat_point(ctm, x1, 0.0)
                p2 = mat_point(ctm, x2, 0.0)
                entries.append({"shape": sh, "kind": "line", "sub": None,
                                "xc": (p1[0] + p2[0]) / 2.0})
            elif tag == "path":
                sps = parse_path_points(sh.get("d", ""))
                for si, sp in enumerate(sps):
                    if not sp:
                        continue
                    rp = [mat_point(ctm, x, y) for x, y in sp]
                    xs = [q[0] for q in rp]
                    entries.append({"shape": sh, "kind": "path", "sub": si,
                                    "xc": (min(xs) + max(xs)) / 2.0})
            elif tag == "polyline":
                nums = [float(v) for v in re.findall(NUM_RE, sh.get("points", ""))]
                rp = [mat_point(ctm, nums[k], nums[k + 1]) for k in range(0, len(nums) - 1, 2)]
                if rp:
                    xs = [q[0] for q in rp]
                    entries.append({"shape": sh, "kind": "polyline", "sub": None,
                                    "xc": (min(xs) + max(xs)) / 2.0})
        return entries

    def check_sticks(self):
        for i, sample in enumerate(self.samples, 1):
            card = sample.get("card")
            if not card:
                continue
            eid = f"sticks-{i}"
            if eid not in self.doc.by_id:
                continue
            card_tt = [float(t) for t in (card.get("two_theta") or [])]
            if not card_tt:
                continue
            entries = self._stick_subpaths(eid)
            if not entries:
                continue
            entries.sort(key=lambda e: e["xc"])
            actual = [e["xc"] for e in entries]

            variants = []
            for p in ("a", "b"):
                panel = self.panels.get(p)
                if panel is None:
                    continue
                for mode in ("filtered", "all"):
                    if mode == "filtered":
                        exp_t = [t for t in card_tt if panel.xmin - 1e-6 <= t <= panel.xmax + 1e-6]
                    else:
                        exp_t = list(card_tt)
                    if not exp_t:
                        continue
                    exp_x = sorted(panel.to_x(t) for t in exp_t)
                    if len(exp_x) != len(actual):
                        continue
                    mean_dev = sum(abs(a - b) for a, b in zip(actual, exp_x)) / len(exp_x)
                    # penalise sticks far outside the panel plot range
                    w = panel.x_right - panel.x_left
                    outside = sum(1 for x in actual if x < panel.x_left - 0.25 * w or x > panel.x_right + 0.25 * w)
                    variants.append((mean_dev + outside * w, p, exp_x))
            if not variants:
                continue
            variants.sort(key=lambda v: v[0])
            _, p, exp_x = variants[0]
            panel = self.panels[p]
            tol = self.pt(0.6)
            devs = [b - a for a, b in zip(actual, exp_x)]
            bad = [k for k, d in enumerate(devs) if abs(d) > tol]
            if not bad:
                continue
            # Require an identifiable card and agreement on at least half
            # its positions. Avoid interpolating missing or reordered sticks.
            if len(bad) * 2 > len(actual) or len(actual) < 3:
                continue
            devs = [v if abs(v)>tol else 0.0 for v in devs]
            # apply per-stick x shifts
            by_shape = {}
            for k, ent in enumerate(entries):
                by_shape.setdefault(id(ent["shape"]), []).append((k, ent))
            for sid, items in by_shape.items():
                sh = items[0][1]["shape"]
                kind = items[0][1]["kind"]
                if kind == "line":
                    k, ent = items[0]
                    dx = devs[k]
                    self.doc.rewrite_shape_with_root_matrix(sh, (1.0, 0.0, 0.0, 1.0, dx, 0.0))
                elif kind == "path":
                    sps = parse_path_points(sh.get("d", ""))
                    from .svgdom import mat_point, mat_inv
                    ctm = self.doc.ctm(sh)
                    inv = mat_inv(ctm)
                    new_sps = []
                    for si, sp in enumerate(sps):
                        match = None
                        for k, ent in items:
                            if ent["sub"] == si:
                                match = k
                                break
                        if match is None or abs(devs[match]) <= 1e-9:
                            new_sps.append(sp)
                            continue
                        dx = devs[match]
                        # root translate dx -> local: shift in root then back to local
                        pts_root = [mat_point(ctm, x, y) for x, y in sp]
                        new_sps.append([mat_point(inv, x + dx, y) for x, y in pts_root])
                    sh.set("d", points_to_path(new_sps))
                elif kind == "polyline":
                    from .svgdom import mat_point, mat_inv
                    k, ent = items[0]
                    self.doc.rewrite_shape_with_root_matrix(sh, (1.0, 0.0, 0.0, 1.0, devs[k], 0.0))
            max_dev_pt = max(abs(devs[k]) for k in bad) / self.root_per_pt
            self.report(
                eid,
                f"卡片竖线坐标与 data.json 中 card.two_theta 不一致（最大横向偏差 {max_dev_pt:.1f} pt）",
                "按横轴映射恢复竖线 x 坐标，保留原 y 范围、线宽、颜色与竖线数量",
            )
            self.refresh_curves()
            # text bboxes unaffected by sticks

    # -- text content -------------------------------------------------------
    def _fix_text_if_needed(self, eid, expected_display, kind, sample_idx=None):
        rec = self.doc.text_rec(eid, fresh=True)
        if rec is None:
            return
        visual = _norm_ws(rec.visual)
        expected = _norm_ws(expected_display)
        if visual == expected:
            return
        vis_ascii = _norm_ws(tm.sub_to_ascii(visual))
        exp_ascii = _norm_ws(tm.sub_to_ascii(expected))
        # split formula part / PDF suffix to describe subscript problems accurately
        def split_pdf(s):
            m = re.search(r"\s*PDF\s*#", s, re.I)
            return (s[:m.start()], s[m.start():]) if m else (s, "")
        vis_f, vis_t = split_pdf(visual)
        exp_f, exp_t = split_pdf(expected)
        exp_has_subs = any(ch in tm.SUB_REV for ch in exp_f)
        formula_bad = exp_has_subs and bool(re.search(r"[A-Za-z)\]]\s*\d", vis_f))
        pdf_bad = any(ch in tm.SUB_REV for ch in vis_t)
        if vis_ascii == exp_ascii:
            # underlying characters match; only subscript formatting differs
            if kind == "card":
                if pdf_bad and not formula_bad:
                    problem = "PDF 卡片号被错误设为下标（卡片号应保持正常数字）"
                elif formula_bad and not pdf_bad:
                    problem = "化学式计量数未设为下标"
                else:
                    problem = "卡片名称下标格式错误（化学式计量数须为下标，PDF 卡片号不可设为下标）"
            else:
                problem = "化学式计量数未设为下标"
            fix = f"将文字修正为“{expected_display}”（化学式计量数用下标，PDF 编号保持正常数字）"
        else:
            if kind == "name":
                problem = f"样品名与 data.json 不一致（图中为“{visual}”，应为“{expected}”）"
            elif kind == "legend":
                problem = f"图例文字与 data.json 中样品名不一致（图中为“{visual}”，应为“{expected}”）"
            else:
                problem = f"卡片名称/PDF 编号与 data.json 不一致（图中为“{visual}”，应为“{expected}”）"
            extra = []
            if formula_bad:
                extra.append("化学式计量数须为下标")
            if pdf_bad:
                extra.append("PDF 卡片号不可设为下标")
            if extra:
                problem += "；" + "；".join(extra)
            fix = f"将文字修正为 data.json 对应的“{expected_display}”（化学式计量数用下标，PDF 编号保持正常数字）"
        self.doc.set_text_string(rec.el, expected_display)
        self.doc.invalidate_text(eid)
        self.report(eid, problem, fix)

    def _find_rec_by_prefix(self, prefix):
        eids = [e for e in self.doc.by_id if e.startswith(prefix) and AUDIT_ID_RE.match(e)]
        eids.sort()
        return eids

    def check_text_content(self):
        for i, sample in enumerate(self.samples, 1):
            sname = sample.get("name")
            if sname:
                for kind, eid in (("name", f"name-{i}"), ("legend", f"legend-{i}")):
                    if eid in self.doc.by_id:
                        self._fix_text_if_needed(eid, tm.canonical_display(str(sname)), kind, i)
            card = sample.get("card") or {}
            cname = card.get("name")
            eid = f"card-{i}"
            if cname and eid in self.doc.by_id:
                self._fix_text_if_needed(eid, tm.canonical_display(str(cname)), "card", i)
            peaks = sample.get("peaks") or []
            for j, pk in enumerate(peaks, 1):
                eid = f"plabel-{i}-{j}"
                if eid not in self.doc.by_id:
                    continue
                rec = self.doc.text_rec(eid, fresh=True)
                if rec is None:
                    continue
                expected = f"{float(pk):.1f}"
                visual = _norm_ws(rec.visual)
                if visual == expected:
                    continue
                num = tm.parse_number_text(visual)
                if num is not None and abs(num - float(pk)) < 1e-9:
                    problem = f"峰位标注未保留一位小数（图中为“{visual}”，应为“{expected}”）"
                else:
                    problem = f"峰位标注值与 data.json 中 peaks 不一致（图中为“{visual}”，应为“{expected}”）"
                self.doc.set_text_string(rec.el, expected)
                self.doc.invalidate_text(eid)
                self.report(eid, problem, f"将峰位标注修正为“{expected}”（对应 data.json 中 peaks[{j - 1}]={float(pk)}，保留一位小数）")
        # panel labels
        for p in ("a", "b"):
            eid = f"panel-{p}"
            if eid not in self.doc.by_id:
                continue
            rec = self.doc.text_rec(eid, fresh=True)
            if rec is None:
                continue
            expected = f"({p})"
            if _norm_ws(rec.visual) != expected:
                old = _norm_ws(rec.visual)
                self.doc.set_text_string(rec.el, expected)
                self.doc.invalidate_text(eid)
                self.report(eid, f"分图编号与模板不符（图中为“{old}”，应为“{expected}”）", f"将分图编号修正为“{expected}”")
        # axis labels
        self._check_axis_label("xlabel-a", "xlabel-b", self._valid_xlabel, "2θ (°)", "横轴标题")
        self._check_axis_label("xlabel-b", "xlabel-a", self._valid_xlabel, "2θ (°)", "横轴标题")
        self._check_axis_label("ylabel-a", "ylabel-b", self._valid_ylabel, "Intensity (a.u.)", "纵轴标题")
        self._check_axis_label("ylabel-b", "ylabel-a", self._valid_ylabel, "Intensity (a.u.)", "纵轴标题")

    @staticmethod
    def _valid_xlabel(text):
        t = text or ""
        if re.search(r"intens|强度", t, re.I):
            return False
        return bool(re.search(r"2\s*[θΘ]|2\s*theta|2-theta", t, re.I)) or "2θ" in t

    @staticmethod
    def _valid_ylabel(text):
        t = text or ""
        if re.search(r"2\s*[θΘ]", t):
            return False
        return bool(re.search(r"intens|强度|counts|a\.?u\.?", t, re.I))

    def _check_axis_label(self, eid, sibling, valid_fn, fallback, role):
        if eid not in self.doc.by_id:
            return
        rec = self.doc.text_rec(eid, fresh=True)
        if rec is None:
            return
        visual = _norm_ws(rec.visual)
        if valid_fn(visual):
            return
        target = None
        if sibling in self.doc.by_id:
            sib = self.doc.text_rec(sibling, fresh=True)
            if sib is not None and valid_fn(_norm_ws(sib.visual)):
                target = sib.visual
        if not target:
            target = fallback
        old = visual or "（空）"
        self.doc.set_text_string(rec.el, target)
        self.doc.invalidate_text(eid)
        self.report(
            eid,
            f"{role}内容错误（图中为“{old}”，应为“{target}”）",
            f"将{role}修正为“{target}”",
        )

    # -- font size ----------------------------------------------------------
    def check_font_sizes(self):
        for eid in sorted(self._text_ids()):
            rec = self.doc.text_rec(eid, fresh=True)
            if rec is None:
                continue
            sz = rec.size_pt
            if sz < 5.95 or sz > 8.05:
                old = sz
                ok = self.doc.set_font_size_pt(eid, 7.0)
                if ok:
                    self.report(
                        eid,
                        f"字号 {old:.2f} pt 超出 6–8 pt 排版要求",
                        f"将字号从 {old:.2f} pt 修正为 7 pt（保持在 6–8 pt 范围内）",
                    )

    def _text_ids(self):
        return [eid for eid in self.doc.by_id if TEXT_ID_RE.match(eid) and self.doc.text_el_of(eid) is not None]

    # -- colours ------------------------------------------------------------
    def _element_color(self, eid, mode):
        if eid not in self.doc.by_id:
            return None
        if mode == "stroke":
            cols = self.doc.stroke_colors_of_id(eid)
        else:
            cols = self.doc.fill_colors_of_id(eid)
        if not cols:
            if mode == "stroke":
                c = self.doc.stroke_color(self.doc.by_id[eid])
            else:
                te = self.doc.text_el_of(eid)
                c = self.doc.fill_color(te) if te is not None else None
            return c
        return _majority(cols)

    def check_colors(self):
        n = len(self.samples)
        if n == 0:
            return
        types = [
            ("curve_a", "curve-a{}", "stroke", 3.0, "curve"),
            ("curve_b", "curve-b{}", "stroke", 3.0, "curve"),
            ("sticks", "sticks-{}", "stroke", 1.5, "sticks"),
            ("leghandle", "leghandle-{}", "stroke", 2.0, "leghandle"),
            ("name", "name-{}", "fill", 1.5, "text"),
            ("card", "card-{}", "fill", 1.5, "text"),
            ("legend", "legend-{}", "fill", 1.5, "text"),
        ]
        obs = {}  # (type, i) -> color
        for tname, pat, mode, weight, kind in types:
            for i in range(1, n + 1):
                eid = pat.format(i)
                if eid in self.doc.by_id:
                    c = self._element_color(eid, mode)
                    if c:
                        obs[(tname, i)] = c
        truth = {}
        for i in range(1, n + 1):
            votes = {}
            first_rank = {}
            for rank, (tname, pat, mode, weight, kind) in enumerate(types):
                c = obs.get((tname, i))
                if not c:
                    continue
                votes[c] = votes.get(c, 0.0) + weight
                first_rank.setdefault(c, rank)
            if votes:
                truth[i] = sorted(votes.keys(), key=lambda c: (-votes[c], first_rank[c]))[0]
        by_type = {}
        for (tname, i), c in obs.items():
            by_type.setdefault(tname, {})[i] = c
        for tname, pat, mode, weight, kind in types:
            tcolors = by_type.get(tname, {})
            if not tcolors:
                continue
            pairs = [(i, c) for i, c in tcolors.items() if i in truth]
            if not pairs:
                continue
            n_match = sum(1 for i, c in pairs if c == truth[i])
            if tname == 'legend' and sum(c == '#000000' for c in tcolors.values()) > len(tcolors) / 2:
                # A monochrome legend may use the handle, not the text, as its key.
                uniform = _majority(list(tcolors.values()))
                targets = {i: uniform for i in tcolors}
                convention = "uniform"
            else:
                targets = {i: truth.get(i, c) for i, c in tcolors.items()}
                convention = "per_sample"
            for i, c in sorted(tcolors.items()):
                tgt = targets.get(i)
                eid = pat.format(i)
                colors = self.doc.stroke_colors_of_id(eid) if mode == 'stroke' else []
                if not tgt or (c == tgt and all(x == tgt for x in colors)):
                    continue
                if kind == "text":
                    self.doc.set_text_fill(eid, tgt)
                else:
                    self.doc.set_stroke_of_id(eid, tgt)
                role = {
                    "curve": "曲线颜色", "sticks": "卡片竖线颜色",
                    "leghandle": "图例线段颜色", "text": "文字颜色",
                }[kind]
                if tname == "name":
                    role = "样品名颜色"
                elif tname == "card":
                    role = "卡片名称颜色"
                elif tname == "legend":
                    role = "图例文字颜色"
                if convention == "per_sample":
                    problem = f"{role}与样品 {i} 的曲线颜色不一致（图中为 {c}，应为 {tgt}）"
                    fix = f"将 {eid} 的颜色修正为与曲线一致的 {tgt}"
                else:
                    problem = f"{role}与同类型元素/模板约定不一致（图中为 {c}，应为 {tgt}）"
                    fix = f"将 {eid} 的颜色修正为 {tgt}"
                self.report(eid, problem, fix)
        self.doc.invalidate_text()

    # -- structured positions ----------------------------------------------
    def check_structured_positions(self):
        self._check_plabel_positions()
        self._check_name_positions()
        self._check_ticks()

    def _check_plabel_positions(self):
        panel = self.panels.get("a")
        if panel is None:
            return
        for i, sample in enumerate(self.samples, 1):
            peaks = sample.get("peaks") or []
            poly = self.curve_polys.get(("a", i))
            if not peaks or poly is None:
                continue
            for j, pk in enumerate(peaks, 1):
                eid = f"plabel-{i}-{j}"
                if eid not in self.doc.by_id:
                    continue
                rec = self.doc.text_rec(eid, canvas=True, fresh=True)
                if rec is None:
                    continue
                x_peak = panel.to_x(float(pk))
                win_data = min(0.25, 0.01 * abs(panel.xmax - panel.xmin))
                win_root = win_data * abs(panel.scale)
                apex_y = geo.min_y_in_window(poly, x_peak - win_root, x_peak + win_root)
                if apex_y is None:
                    continue
                tol = self.pt(1.0)
                gap = self.pt(2.5)
                cx = rec.center[0]
                dx = x_peak - cx
                want_bottom = apex_y - gap
                dy = want_bottom - rec.bbox[3]
                hbad = abs(dx) > tol
                vbad = self._anchor_point(rec)[1] >= apex_y - self.pt(0.5)
                if not (hbad or vbad):
                    continue
                shift_x = dx if hbad else 0.0
                shift_y = dy if vbad else 0.0
                self.doc.shift_text_root(eid, shift_x, shift_y)
                self.doc.invalidate_text(eid)
                if hbad and vbad:
                    problem = f"峰位标注未位于 2θ={float(pk):.1f}° 峰顶正上方（横向偏离 {abs(dx) / self.root_per_pt:.1f} pt 且压到峰/曲线）"
                elif hbad:
                    problem = f"峰位标注横向偏离峰顶（偏离 {abs(dx) / self.root_per_pt:.1f} pt，未位于 2θ={float(pk):.1f}° 正上方）"
                else:
                    problem = f"峰位标注未位于峰顶上方（与曲线/峰顶压线或位置过低，2θ={float(pk):.1f}°）"
                fix = f"按曲线峰顶位置恢复标注到 2θ={float(pk):.1f}° 峰顶正上方（与峰顶留出间距）"
                self.report(eid, problem, fix)

    def _check_name_positions(self):
        for i in range(1, len(self.samples) + 1):
            eid = f"name-{i}"
            if eid not in self.doc.by_id:
                continue
            rec = self.doc.text_rec(eid, canvas=True, fresh=True)
            if rec is None:
                continue
            poly = self.curve_polys.get(("a", i))
            if poly is None:
                continue
            end = geo.right_end(poly)
            if end is None:
                continue
            xr, yr = end
            anchor_changed = False
            problems = []
            if rec.anchor != "end":
                self.doc.set_anchor(eid, "end")
                rec = self.doc.text_rec(eid, canvas=True, fresh=True)
                anchor_changed = True
                problems.append("样品名未右对齐（text-anchor 不是 end）")
            tol = max(self.pt(1.0), .018 * (self.panels['a'].to_x(self.panels['a'].xmax)-self.panels['a'].to_x(self.panels['a'].xmin)))
            gap = self.pt(2.5)
            dx = xr - self._anchor_point(rec)[0]
            dy = (yr - gap) - rec.bbox[3]
            hbad = abs(dx) > tol
            vbad = rec.bbox[3] > yr - self.pt(0.2)
            if hbad:
                problems.append(f"样品名位置未对齐曲线右端（横向偏离 {abs(dx) / self.root_per_pt:.1f} pt）")
            if vbad:
                problems.append("样品名不在曲线右端上方（压线或位于曲线下方）")
            if anchor_changed:
                # make sure it is actually right-aligned at the curve end
                if rec.anchor == "end" and abs(dx) > 0.05 * self.root_per_pt:
                    hbad = True
            if not (problems or hbad or vbad):
                continue
            shift_x = dx if (hbad or anchor_changed) else 0.0
            shift_y = dy if vbad else 0.0
            if abs(shift_x) > 1e-9 or abs(shift_y) > 1e-9:
                self.doc.shift_text_root(eid, shift_x, shift_y)
                self.doc.invalidate_text(eid)
            self.report(
                eid,
                "；".join(problems) if problems else "样品名位置不符合右对齐/曲线右端上方要求",
                "保持样品名文字与颜色不变，设为右对齐（text-anchor=end）并定位到样品曲线右端上方",
            )

    # -- ticks --------------------------------------------------------------
    def _fmt_tick(self, v, step, matching_texts):
        def decimals_needed(st):
            for d in (0, 1, 2, 3):
                if abs(round(st, d) - st) < 1e-7 * max(1.0, abs(st)):
                    return d
            return 3
        d_step = decimals_needed(step)
        has_dot = any("." in t for t in matching_texts)
        int_no_dot = False
        for t in matching_texts:
            tv = tm.parse_number_text(t)
            if tv is not None and "." not in t and abs(tv - round(tv)) < 1e-9:
                int_no_dot = True
        if abs(v - round(v)) < 1e-7:
            if has_dot and not int_no_dot:
                d = max(d_step, 1)
                return f"{v:.{d}f}"
            return str(int(round(v)))
        d = d_step
        frac_dec = [
            len(t.split(".")[1]) for t in matching_texts
            if "." in t and t.split(".")[1].strip("0") != ""
        ]
        if frac_dec:
            d = max(d, max(frac_dec))
        return f"{v:.{d}f}"

    def _snap_tick(self, t_pos, step, xmin, xmax):
        if step <= 0:
            return t_pos
        if abs(t_pos - xmin) < 0.25 * step:
            return xmin
        if abs(t_pos - xmax) < 0.25 * step:
            return xmax
        return round(t_pos / step) * step

    def _check_ticks(self):
        for p in ("a", "b"):
            panel = self.panels.get(p)
            if panel is None:
                continue
            ticks = []
            for k in range(1, 200):
                eid = f"xtick-{p}{k}"
                if eid not in self.doc.by_id:
                    break
                rec = self.doc.text_rec(eid, canvas=True, fresh=True)
                if rec is None:
                    continue
                ticks.append((k, eid, rec))
            if not ticks:
                continue
            ticks.sort(key=lambda t: t[2].center[0])
            # anchor-based position (exact for middle-anchored labels)
            positions = []
            for k, eid, rec in ticks:
                xa = self.doc.text_el_of(eid).get("x")
                from .svgdom import _float_prefix, mat_point
                if rec.anchor == "middle" and xa is not None:
                    ax = _float_prefix(xa) or 0.0
                    ay = _float_prefix(self.doc.text_el_of(eid).get("y")) or 0.0
                    pt = mat_point(rec.ctm, ax, ay)
                    positions.append(pt[0])
                else:
                    positions.append(rec.center[0])
            t_positions = [panel.to_t(x) for x in positions]
            diffs = [b - a for a, b in zip(t_positions[:-1], t_positions[1:])]
            pos_diffs = [d for d in diffs if d > 1e-6]
            if pos_diffs:
                step_guess = statistics.median(pos_diffs)
                step = min(NICE_STEPS, key=lambda s: abs(math.log((s / step_guess) if step_guess > 0 else 1.0)))
            else:
                step = NICE_STEPS[7] if (panel.xmax - panel.xmin) > 5 else NICE_STEPS[4]
            tol_val = max(0.03, 0.02 * step)
            disp_vals = []
            for k, eid, rec in ticks:
                disp_vals.append(tm.parse_number_text(rec.visual))

            def expected_val(tp):
                return self._snap_tick(tp, step, panel.xmin, panel.xmax)

            exp_vals = [expected_val(tp) for tp in t_positions]
            mismatch = []
            for idx, (k, eid, rec) in enumerate(ticks):
                dv = disp_vals[idx]
                # compare the label with the value implied directly by its position
                if dv is None or abs(dv - t_positions[idx]) > tol_val:
                    mismatch.append(idx)
            if not mismatch:
                continue
            matching_texts = [
                _norm_ws(ticks[idx][2].visual) for idx in range(len(ticks)) if idx not in mismatch
            ]
            # decide whether all mismatches are position errors
            numeric = [v for v in disp_vals if v is not None]
            disp_nice = len(numeric) == len(ticks) and len(set(round(v, 6) for v in numeric)) == len(numeric)
            if disp_nice:
                sd = sorted(numeric)
                dd = [b - a for a, b in zip(sd[:-1], sd[1:])]
                mean_d = statistics.mean(dd) if dd else 0.0
                if mean_d <= 0 or any(abs(d - mean_d) > 0.15 * mean_d + 1e-6 for d in dd):
                    disp_nice = False
            if disp_nice:
                W = panel.x_right - panel.x_left
                for v in numeric:
                    xv = panel.to_x(v)
                    if xv < panel.x_left - 0.04 * W or xv > panel.x_right + 0.04 * W:
                        disp_nice = False
                        break
            for idx in mismatch:
                k, eid, rec = ticks[idx]
                dv = disp_vals[idx]
                ev = exp_vals[idx]
                if disp_nice:
                    # positions are shifted; restore position to match label value
                    target_x = panel.to_x(dv)
                    cur_x = rec.center[0]
                    dx = target_x - cur_x
                    if abs(dx) > self.pt(0.3):
                        self.doc.shift_text_root(eid, dx, 0.0)
                        self.doc.invalidate_text(eid)
                        self.report(
                            eid,
                            f"刻度位置与曲线/坐标轴映射不一致（刻度“{_norm_ws(rec.visual)}”偏离对应位置 {abs(dx) / self.root_per_pt:.1f} pt）",
                            f"按曲线横轴映射恢复刻度位置到 2θ={dv:g} 处",
                        )
                    else:
                        # fall back to text fix
                        exp_text = self._fmt_tick(ev, step, [t for t in matching_texts if t != _norm_ws(rec.visual)])
                        self.doc.set_text_string(rec.el, exp_text)
                        self.doc.invalidate_text(eid)
                        self.report(
                            eid,
                            f"刻度标注值与曲线位置不一致（图中为“{_norm_ws(rec.visual)}”，按曲线映射应为“{exp_text}”）",
                            f"按曲线与 data.json 横轴范围将刻度文字修正为“{exp_text}”",
                        )
                else:
                    exp_text = self._fmt_tick(ev, step, matching_texts)
                    old = _norm_ws(rec.visual)
                    if old != exp_text:
                        self.doc.set_text_string(rec.el, exp_text)
                        self.doc.invalidate_text(eid)
                        self.report(
                            eid,
                            f"刻度标注值与曲线位置不一致（图中为“{old}”，按曲线映射应为“{exp_text}”）",
                            f"按曲线与 data.json 横轴范围将刻度文字修正为“{exp_text}”",
                        )

    # -- overlap / canvas ---------------------------------------------------
    def _all_line_segments(self):
        segs = []
        for el in self.doc._iter_shapes():
            eid = self.doc.nearest_id(el)
            if not self.doc.shape_visible_stroke(el):
                continue
            s, _ = self.doc.shape_geometry(el)
            rect = None
            if eid and (eid.startswith("curve-a") or eid.startswith("curve-b")):
                panel = self.panels.get(eid[6])
                if panel is not None:
                    rect = [panel.x_left, -1e9, panel.x_right, 1e9]
            clipr = self.doc.resolve_clip_rect(el)
            if clipr is not None:
                if rect is None:
                    rect = list(clipr)
                else:
                    rect = [max(rect[0], clipr[0]), max(rect[1], clipr[1]),
                            min(rect[2], clipr[2]), min(rect[3], clipr[3])]
            if rect is not None:
                rr = tuple(rect)
                if rr[2] <= rr[0] or rr[3] <= rr[1]:
                    continue
                for seg in s:
                    cs = geo.clip_segment(seg[0], seg[1], seg[2], seg[3], rr)
                    if cs is not None:
                        segs.append((eid, cs))
            else:
                for seg in s:
                    segs.append((eid, seg))
        return segs

    def _anchor_point(self, rec):
        from .svgdom import _float_prefix, mat_point
        el = rec.el
        ax = _float_prefix(el.get("x")) or 0.0
        ay = _float_prefix(el.get("y")) or 0.0
        ax += _float_prefix(el.get("dx")) or 0.0
        ay += _float_prefix(el.get("dy")) or 0.0
        return mat_point(rec.ctm, ax, ay)

    def _alignment_deviation(self, eid, rec, recs):
        if eid.startswith("legend-"):
            prefix = "legend-"
        elif eid.startswith("card-"):
            prefix = "card-"
        elif eid.startswith("xtick-"):
            prefix = "xtick-"
        else:
            return 0.0
        sibs = []
        for other, orec in recs.items():
            if other == eid or not other.startswith(prefix):
                continue
            # for ticks only same panel
            if prefix == "xtick-" and other[:7] != eid[:7]:
                continue
            sibs.append((other, orec))
        if not sibs:
            return 0.0
        ax, ay = self._anchor_point(rec)
        dev = 0.0
        if prefix == "xtick-":
            ys = [self._anchor_point(r)[1] for _, r in sibs]
            med = statistics.median(ys)
            dev += abs(ay - med)
        elif prefix in ("legend-", "card-"):
            xs = [self._anchor_point(r)[0] for _, r in sibs]
            medx = statistics.median(xs)
            dev += abs(ax - medx)
            # vertical trend by sample index when at least 2 siblings
            if len(sibs) >= 2:
                try:
                    idxs = [int(o.rsplit("-", 1)[1]) for o, _ in sibs]
                    ys = [self._anchor_point(r)[1] for _, r in sibs]
                    n = len(idxs)
                    mi = sum(idxs) / n
                    my = sum(ys) / n
                    den = sum((q - mi) ** 2 for q in idxs)
                    if den > 0:
                        slope = sum((q - mi) * (y - my) for q, y in zip(idxs, ys)) / den
                        my_idx = int(eid.rsplit("-", 1)[1])
                        pred_y = my + slope * (my_idx - mi)
                        dev += abs(ay - pred_y)
                except Exception:
                    pass
        return dev / self.root_per_pt

    def _violations(self, recs, segs):
        viol = {}
        for eid, rec in recs.items():
            v = {"canvas": False, "lines": set(), "texts": set()}
            if not geo.box_inside_canvas(rec.bbox, self.doc.canvas, tol=self.pt(0.25)):
                v["canvas"] = True
            fs = rec.size_user
            sbox = geo.shrink_box(rec.bbox, 0.10 * fs)
            for owner, seg in segs:
                if owner == eid:
                    continue
                # quick reject
                x1, y1, x2, y2 = seg
                if (max(x1, x2) < sbox[0] or min(x1, x2) > sbox[2]
                        or max(y1, y2) < sbox[1] or min(y1, y2) > sbox[3]):
                    continue
                if geo.seg_hits_box(seg, sbox):
                    v["lines"].add(owner if owner and AUDIT_ID_RE.match(owner) else "坐标轴/线条")
            viol[eid] = v
        ids = sorted(recs.keys())
        for a in range(len(ids)):
            ea = ids[a]
            ra = recs[ea]
            sa = geo.shrink_box(ra.bbox, 0.10 * ra.size_user)
            for b in range(a + 1, len(ids)):
                eb = ids[b]
                rb = recs[eb]
                sb = geo.shrink_box(rb.bbox, 0.10 * rb.size_user)
                ok, ox, oy = geo.boxes_overlap(sa, sb)
                if ok and ox * oy > 0.06 * min(ra.size_user, rb.size_user) ** 2:
                    viol[ea]["texts"].add(eb)
                    viol[eb]["texts"].add(ea)
        return viol

    def _is_violating(self, v):
        return bool(v["canvas"] or v["lines"] or v["texts"])

    def _free_box_check(self, box, fs, recs, segs, ignore_eid):
        if not geo.box_inside_canvas(box, self.doc.canvas, tol=0.0):
            return False
        sbox = geo.shrink_box(box, 0.10 * fs)
        for owner, seg in segs:
            if owner == ignore_eid:
                continue
            x1, y1, x2, y2 = seg
            if (max(x1, x2) < sbox[0] or min(x1, x2) > sbox[2]
                    or max(y1, y2) < sbox[1] or min(y1, y2) > sbox[3]):
                continue
            if geo.seg_hits_box(seg, sbox):
                return False
        for oeid, orec in recs.items():
            if oeid == ignore_eid:
                continue
            sa = geo.shrink_box(orec.bbox, 0.10 * orec.size_user)
            ok, ox, oy = geo.boxes_overlap(sbox, sa)
            if ok and ox * oy > 0.06 * min(fs, orec.size_user) ** 2:
                return False
        return True

    def _candidate_shift(self, eid, rec, recs, segs, viol):
        """Find a collision-free translation (dx, dy) in root units for rec."""
        fs = rec.size_user
        box = rec.bbox
        canvas = self.doc.canvas
        # structured direction preferences
        if eid.startswith("plabel-"):
            dirs = [(0, -1), (-1, -1), (1, -1), (-1, 0), (1, 0), (0, 1)]
        elif eid.startswith("name-"):
            dirs = [(0, -1), (-1, -1), (1, -1), (-1, 0), (1, 0), (0, 1)]
        elif eid.startswith("xtick-"):
            dirs = [(0, 1), (0, -1), (-1, 0), (1, 0), (-1, 1), (1, 1), (-1, -1), (1, -1)]
        else:
            dirs = [(0, -1), (0, 1), (1, 0), (-1, 0), (1, -1), (-1, -1), (1, 1), (-1, 1)]

        # alignment restoration for legends/cards when enough siblings exist
        if eid.startswith(("legend-", "card-")):
            prefix = "legend-" if eid.startswith("legend-") else "card-"
            sibs = [(o, r) for o, r in recs.items() if o != eid and o.startswith(prefix)]
            if len(sibs) >= 2:
                xs = [self._anchor_point(r)[0] for _, r in sibs]
                medx = statistics.median(xs)
                ax, ay = self._anchor_point(rec)
                try:
                    idxs = [int(o.rsplit("-", 1)[1]) for o, _ in sibs]
                    ys = [self._anchor_point(r)[1] for _, r in sibs]
                    n = len(idxs)
                    mi = sum(idxs) / n
                    my = sum(ys) / n
                    den = sum((q - mi) ** 2 for q in idxs)
                    slope = (sum((q - mi) * (y - my) for q, y in zip(idxs, ys)) / den) if den > 0 else 0.0
                    my_idx = int(eid.rsplit("-", 1)[1])
                    pred_y = my + slope * (my_idx - mi)
                    cands = [(medx - ax, pred_y - ay), (medx - ax, 0.0)]
                except Exception:
                    cands = [(medx - ax, 0.0)]
            else:
                cands = []
        else:
            cands = []
        step = 1.2 * fs + self.pt(0.6)
        for k in range(1, 15):
            for dx, dy in dirs:
                cands.append((dx * step * k, dy * step * k))
        # also a coarse scan of open space
        cw, ch = canvas[2], canvas[3]
        for fy in (0.05, 0.15, 0.3, 0.5, 0.7, 0.85, 0.95):
            for fx in (0.05, 0.15, 0.3, 0.5, 0.7, 0.85, 0.95):
                tx = canvas[0] + fx * cw
                ty = canvas[1] + fy * ch
                cx = (box[0] + box[2]) / 2.0
                cy = (box[1] + box[3]) / 2.0
                cands.append((tx - cx, ty - cy))
        # de-dup & sort by shift length for coarse ones? keep order, but filter huge
        for dx, dy in cands:
            if abs(dx) > 2.0 * cw and abs(dy) > 2.0 * ch:
                continue
            nb = (box[0] + dx, box[1] + dy, box[2] + dx, box[3] + dy)
            if self._free_box_check(nb, fs, recs, segs, eid):
                return dx, dy
        # last resort: clamp inside canvas
        cx0, cy0, cw_, ch_ = canvas
        dx = dy = 0.0
        if box[0] < cx0:
            dx = cx0 - box[0] + self.pt(0.5)
        elif box[2] > cx0 + cw_:
            dx = cx0 + cw_ - box[2] - self.pt(0.5)
        if box[1] < cy0:
            dy = cy0 - box[1] + self.pt(0.5)
        elif box[3] > cy0 + ch_:
            dy = cy0 + ch_ - box[3] - self.pt(0.5)
        return dx, dy

    def check_overlap_canvas(self):
        segs = self._all_line_segments()
        moved_count = {}
        for _pass in range(40):
            recs = {}
            for eid in self._text_ids():
                rec = self.doc.text_rec(eid, canvas=True, fresh=True)
                if rec is not None:
                    recs[eid] = rec
            viol = self._violations(recs, segs)
            bad = {e: v for e, v in viol.items() if self._is_violating(v)}
            if not bad:
                break
            # connected components over text-text overlap among bad texts
            seen = set()
            comps = []
            bad_ids = sorted(bad.keys())
            for start in bad_ids:
                if start in seen:
                    continue
                stack = [start]
                seen.add(start)
                comp = []
                while stack:
                    cur = stack.pop()
                    comp.append(cur)
                    for nxt in bad[cur]["texts"]:
                        if nxt in bad and nxt not in seen:
                            seen.add(nxt)
                            stack.append(nxt)
                comps.append(comp)
            progressed = False
            for comp in comps:
                # choose culprit: line/canvas violations weigh most, then alignment deviation
                scored = []
                for eid in comp:
                    rec = recs[eid]
                    v = bad[eid]
                    score = 0.0
                    if v["lines"]:
                        score += 4.0
                    if v["canvas"]:
                        score += 4.0
                    score += self._alignment_deviation(eid, rec, recs)
                    if v["texts"]:
                        score += 1.0
                    scored.append((score, eid))
                scored.sort(key=lambda t: (-t[0], t[1]))
                culprit = scored[0][1]
                if moved_count.get(culprit, 0) >= 3:
                    # try another candidate in component
                    alt = [e for s, e in scored if moved_count.get(e, 0) < 3]
                    if not alt:
                        continue
                    culprit = alt[0]
                rec = recs[culprit]
                v = bad[culprit]
                dx, dy = self._candidate_shift(culprit, rec, recs, segs, v)
                if abs(dx) < 1e-6 and abs(dy) < 1e-6:
                    moved_count[culprit] = moved_count.get(culprit, 0) + 1
                    continue
                self.doc.shift_text_root(culprit, dx, dy)
                self.doc.invalidate_text(culprit)
                moved_count[culprit] = moved_count.get(culprit, 0) + 1
                progressed = True
                probs = []
                if v["canvas"]:
                    probs.append("文字超出画布边界")
                if v["lines"]:
                    line_names = "、".join(sorted(str(x) for x in v["lines"]))
                    probs.append(f"文字压线（与 {line_names} 重叠）")
                if v["texts"]:
                    other = "、".join(sorted(v["texts"]))
                    probs.append(f"文字与 {other} 重叠")
                shift_pt = math.hypot(dx, dy) / self.root_per_pt
                self.report(
                    culprit,
                    "；".join(probs),
                    f"在保持文字内容、字号和颜色不变的前提下移动约 {shift_pt:.1f} pt，"
                    "使其位于画布内、不压线且不与其他文字重叠",
                )
                break  # recompute everything after one move
            if not progressed:
                break

    # -- consistency --------------------------------------------------------
    def consistency(self):
        changed = set()
        for eid in self.audit_ids:
            cur = self.doc.id_signature(eid)
            if cur != self.orig_sigs.get(eid):
                changed.add(eid)
        reported = set(self.issues.keys())
        return changed - reported, reported - changed

    def run(self):
        self.refresh_geometry()
        self.check_curves()
        self.refresh_geometry()
        self.check_sticks()
        self.check_text_content()
        self.check_font_sizes()
        self.check_colors()
        self.check_structured_positions()
        self.check_overlap_canvas()
        return self.issue_list()
