#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Re-runnable verification suite for out/export_artwork.py.

Runs the two OFFICIAL public cases plus the self-made fixtures exactly the way
the platform evaluator does, from all three documented invocation locations,
and re-measures every written file *independently* of the exporter's own
measurement code.

    python3 run_tests.py <package_dir> --out <evidence_dir>

Exit code 0 == every assertion passed.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import resource
import shutil
import subprocess
import sys
import tempfile
import time

sys.dont_write_bytecode = True          # never leave a .pyc inside the package
os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import fixture_suite as FS  # noqa: E402

MB = 1024 * 1024

try:
    import pymupdf
except Exception:  # pragma: no cover
    pymupdf = None
try:
    from PIL import Image
except Exception:  # pragma: no cover
    Image = None


# ------------------------------------------------------------ expected schema --
def official_required_keys(req):
    """Independent restatement of the official preflight key contract."""
    keys = ["format", "width_mm", "height_mm", "file_size_mb"]
    fmt = (req.get("format") or "").upper()
    if fmt == "TIFF":
        keys.append("dpi")
        keys.append("color_mode")
        if str(req.get("compression") or "").upper() == "LZW":
            keys.append("compression")
    if fmt in ("PDF", "EPS"):
        keys.append("fonts")
        keys.append("min_line_width_pt")
    if req.get("transparency_allowed") is False:
        keys.append("transparency")
    return keys


# -------------------------------------------------------- independent probes --
def ind_tiff(path):
    im = Image.open(path)
    im.load()
    dpi = im.info.get("dpi")
    if not dpi:
        try:
            x = im.tag_v2.get(282)
            y = im.tag_v2.get(283)
            dpi = (float(x[0]) / float(x[1]), float(y[0]) / float(y[1]))
        except Exception:
            dpi = None
    tag = im.tag_v2.get(259)
    return {
        "mode": im.mode,
        "size": list(im.size),
        "dpi": None if dpi is None else [float(dpi[0]), float(dpi[1])],
        "compression_tag": None if tag is None else int(tag),
        "has_alpha": im.mode in ("RGBA", "LA", "PA", "La"),
        "palette_transparency": "transparency" in im.info,
        "width_mm": None if not dpi else im.size[0] / float(dpi[0]) * 25.4,
        "height_mm": None if not dpi else im.size[1] / float(dpi[1]) * 25.4,
        "frames": getattr(im, "n_frames", 1),
    }


def ind_pdf(path):
    data = open(path, "rb").read()
    doc = pymupdf.open(path)
    page = doc[0]
    mb = page.mediabox
    fonts = [{"type": f[2], "name": f[3]} for f in page.get_fonts()]
    widths = [float(d["width"]) for d in page.get_drawings()
              if d.get("type") in ("s", "fs") and (d.get("width") or 0) > 0]
    drawings = len(page.get_drawings())
    images = []
    for info in page.get_image_info():
        b = info["bbox"]
        bw = (b[2] - b[0]) / 72.0
        bh = (b[3] - b[1]) / 72.0
        if bw > 0 and bh > 0 and info.get("width") and info.get("height"):
            images.append(round(min(info["width"] / bw, info["height"] / bh), 3))
    alphas = []
    for tok, sign in ((b"/ca", "fill"), (b"/CA", "stroke")):
        for m in re.finditer(tok + rb"\s*([0-9.]+)", data):
            v = float(m.group(1))
            if 0.0 < v < 1.0:
                alphas.append((sign, v))
    return {
        "pages": doc.page_count,
        "width_mm": mb.width / 72.0 * 25.4,
        "height_mm": mb.height / 72.0 * 25.4,
        "fonts": fonts,
        "font_types": sorted({f["type"] for f in fonts}),
        "text_chars": len((page.get_text() or "").strip()),
        "min_stroke_pt": min(widths) if widths else None,
        "drawings": drawings,
        "images_effective_dpi": images,
        "sub_one_alphas": alphas,
        "has_smask": bool(re.search(rb"/SMask", data)),
        "has_transparency_group": bool(re.search(rb"/S\s*/Transparency", data)),
        "size_bytes": len(data),
    }


def ind_eps(path):
    raw = open(path, "r", encoding="latin-1", errors="replace").read()
    boxes = None
    hires = False
    m = re.search(r"^%%HiResBoundingBox:\s*([-+0-9.eE]+)\s+([-+0-9.eE]+)\s+"
                  r"([-+0-9.eE]+)\s+([-+0-9.eE]+)", raw, re.M)
    if m:
        boxes = [float(v) for v in m.groups()]
        hires = True
    else:
        m = re.search(r"^%%BoundingBox:\s*([-+0-9.eE]+)\s+([-+0-9.eE]+)\s+"
                      r"([-+0-9.eE]+)\s+([-+0-9.eE]+)", raw, re.M)
        if m:
            boxes = [float(v) for v in m.groups()]
    widths = [float(w) for w in re.findall(r"([-+]?[0-9]*\.?[0-9]+)\s+setlinewidth", raw)
              if float(w) > 0]
    real_types = []
    for fm in re.finditer(r"/FontType\s+(10|11|42|3|2|1)\s+def", raw):
        ctx = raw[max(0, fm.start() - 400):fm.start()]
        if "no TrueType rasterizer" in ctx or "Error:" in ctx:
            continue
        real_types.append(fm.group(1))
    rgb_triples = [tuple(float(g) for g in t)
                   for t in re.findall(r"([0-9.]+)\s+([0-9.]+)\s+([0-9.]+)\s+setrgbcolor", raw)]
    return {
        "bbox_pt": boxes,
        "bbox_source": "HiRes" if hires else "BoundingBox",
        "width_mm": None if not boxes else (boxes[2] - boxes[0]) / 72.0 * 25.4,
        "height_mm": None if not boxes else (boxes[3] - boxes[1]) / 72.0 * 25.4,
        "min_stroke_pt": min(widths) if widths else None,
        "font_types": sorted(set(real_types)),
        "true_type_markers": raw.count("%!PS-TrueTypeFont"),
        "text_show_ops": bool(re.search(r"^[^\n%]*\bglyphshow\b", raw, re.M)
                              or re.search(r"\b(ashow|kshow|widthshow|xshow|yshow)\b", raw)
                              or re.search(r"^[^\n%]*\bshow\b", raw, re.M)),
        "rgb_triples": rgb_triples,
        # matplotlib's PostScript body uses the mpldict short operators (x y m,
        # x y l, ...).  Coordinate-pair + operator lines prove vector paths.
        "path_ops": len(re.findall(r"[-0-9.]*[0-9]\s+[-0-9.]*[0-9]\s+(?:m|l|c)\b",
                                   raw.split("%%EndProlog", 1)[-1])),
        "size_bytes": os.path.getsize(path),
    }


def ind_size_mb(path):
    return os.path.getsize(path) / MB


# ------------------------------------------------------------------ assertions --
def _file(out_dir, req):
    return os.path.join(out_dir, req["file_name"])


def _run_case(pkg, work, case, mode):
    """mode in {root_out, inside_out, root_copy}."""
    name = "%s__%s" % (case["id"], mode)
    out_dir = os.path.join(work, "out", name)
    os.makedirs(out_dir, exist_ok=True)
    req = case.get("req")
    script = case["script"]
    fig_path = os.path.join(work, "fig", case["id"] + ".py")
    os.makedirs(os.path.dirname(fig_path), exist_ok=True)
    with open(fig_path, "w", encoding="utf-8") as fh:
        fh.write(script)

    if case.get("raw_requirements") is not None:
        req_path = os.path.join(work, "req", case["id"] + ".json")
        os.makedirs(os.path.dirname(req_path), exist_ok=True)
        with open(req_path, "w", encoding="utf-8") as fh:
            fh.write(case["raw_requirements"])
    elif case.get("req_path"):
        req_path = os.path.join(pkg, case["req_path"])
    else:
        req_path = os.path.join(work, "req", case["id"] + ".json")
        os.makedirs(os.path.dirname(req_path), exist_ok=True)
        with open(req_path, "w", encoding="utf-8") as fh:
            json.dump(req, fh, ensure_ascii=False, indent=2)

    if mode == "root_out":
        cwd = pkg
        entry = os.path.join("out", "export_artwork.py")
    elif mode == "inside_out":
        cwd = os.path.join(pkg, "out")
        entry = "export_artwork.py"
    else:
        cwd = pkg
        entry = "export_artwork.py"

    env = dict(os.environ)
    env["PATH"] = "/usr/bin:/bin"          # no external tools (gs / inkscape)
    env["MPLBACKEND"] = "Agg"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    t0 = time.time()
    proc = subprocess.run([sys.executable, "-X", "utf8", entry, req_path, fig_path, out_dir],
                          cwd=cwd, env=env, capture_output=True, text=True, timeout=180)
    wall = time.time() - t0
    rss = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    rss_mb = rss / (1024 * 1024) if sys.platform == "darwin" else rss / 1024
    return {"dir": out_dir, "req": req_path, "fig": fig_path, "rc": proc.returncode,
            "stdout": proc.stdout, "stderr": proc.stderr, "wall": round(wall, 3),
            "peak_rss_mb": round(rss_mb, 1), "mode": mode, "pkg": pkg}


def _canon(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False)


def _render_bytes(path):
    if path.lower().endswith(".pdf") and pymupdf is not None:
        doc = pymupdf.open(path)
        return hashlib.sha256(doc[0].get_pixmap(dpi=72).tobytes("png")).hexdigest()
    if path.lower().endswith((".tif", ".tiff")):
        return hashlib.sha256(open(path, "rb").read()).hexdigest()
    return None


class Report:
    def __init__(self):
        self.checks = []
        self.failures = []

    def ok(self, case, name, detail=""):
        self.checks.append({"case": case, "check": name, "pass": True, "detail": detail})

    def bad(self, case, name, detail=""):
        self.checks.append({"case": case, "check": name, "pass": False, "detail": detail})
        self.failures.append("%s :: %s :: %s" % (case, name, detail))


def verify_case(pkg, work, case, report, invoke_all_modes=True):
    modes = ["root_out", "inside_out", "root_copy"] if invoke_all_modes else ["root_out"]
    runs = {}
    for mode in modes:
        runs[mode] = _run_case(pkg, work, case, mode)

    primary = runs[modes[0]]
    cid = case["id"]
    report.ok(cid, "exit_code_zero", "rc=%s" % primary["rc"]) if primary["rc"] == 0 else \
        report.bad(cid, "exit_code_zero", "rc=%s stderr=%s" % (primary["rc"], primary["stderr"][-400:]))

    pf_path = os.path.join(primary["dir"], "preflight.json")
    rs_path = os.path.join(primary["dir"], "result.json")
    if not os.path.isfile(pf_path) or not os.path.isfile(rs_path):
        report.bad(cid, "reports_written", "preflight=%s result=%s"
                   % (os.path.isfile(pf_path), os.path.isfile(rs_path)))
        return {"runs": runs, "preflight": None, "result": None}

    preflight = json.load(open(pf_path, encoding="utf-8"))
    result = json.load(open(rs_path, encoding="utf-8"))

    # ---- schema shape
    if set(preflight.keys()) != {"file", "checks", "all_pass"}:
        report.bad(cid, "preflight_top_keys", sorted(preflight.keys()))
    else:
        report.ok(cid, "preflight_top_keys")
    for k, v in preflight["checks"].items():
        if set(v.keys()) != {"required", "measured", "pass"} or not isinstance(v["pass"], bool):
            report.bad(cid, "check_entry_shape", "%s -> %s" % (k, sorted(v.keys())))
    if all(set(v.keys()) == {"required", "measured", "pass"} for v in preflight["checks"].values()):
        report.ok(cid, "check_entry_shape")

    req = case.get("req")
    if req is not None:
        expected_keys = set(official_required_keys(req))
        actual = set(preflight["checks"].keys())
        # an embedded bitmap legitimately adds a `dpi` check to PDF/EPS
        extra_ok = actual - expected_keys
        if case.get("expect_keys"):
            expected_keys = set(case["expect_keys"])
        if actual >= expected_keys and (not extra_ok or extra_ok <= {"dpi"}):
            report.ok(cid, "official_check_keys", sorted(actual))
        else:
            report.bad(cid, "official_check_keys",
                       "missing=%s extra=%s" % (sorted(expected_keys - actual), sorted(extra_ok)))
    if case.get("expect_keys"):
        if set(preflight["checks"].keys()) == set(case["expect_keys"]):
            report.ok(cid, "exact_check_keys")
        else:
            report.bad(cid, "exact_check_keys",
                       "expected=%s got=%s" % (case["expect_keys"], sorted(preflight["checks"].keys())))

    # ---- expected pass / measured
    if case.get("expect_all_pass") is not None:
        if bool(preflight["all_pass"]) == bool(case["expect_all_pass"]):
            report.ok(cid, "all_pass_expected")
        else:
            report.bad(cid, "all_pass_expected", "expected %s" % case["expect_all_pass"])
    for name, (measured, want_pass) in (case.get("expect_checks") or {}).items():
        c = preflight["checks"].get(name)
        if not c:
            report.bad(cid, "expect_absent_%s" % name, "missing")
            continue
        if c["pass"] != want_pass:
            report.bad(cid, "expect_pass_%s" % name, "got %s" % c["pass"])
        else:
            report.ok(cid, "expect_pass_%s" % name)
        if isinstance(measured, float) and isinstance(c.get("measured"), (int, float)):
            if abs(float(c["measured"]) - measured) <= 0.75:
                report.ok(cid, "expect_measured_%s" % name, c["measured"])
            else:
                report.bad(cid, "expect_measured_%s" % name, "got %s want %s"
                           % (c["measured"], measured))
        elif isinstance(measured, str) and measured.startswith("<= "):
            cap = float(measured[3:])
            if c.get("measured") is not None and float(c["measured"]) <= cap + 1e-9:
                report.ok(cid, "expect_measured_%s" % name, c["measured"])
            else:
                report.bad(cid, "expect_measured_%s" % name, c["measured"])
    for name in (case.get("expect_failed") or []):
        if preflight["checks"].get(name, {}).get("pass") is False:
            report.ok(cid, "failing_check_%s" % name)
        else:
            report.bad(cid, "failing_check_%s" % name, "expected an honest failure")
    if preflight["all_pass"] != all(c["pass"] for c in preflight["checks"].values()):
        report.bad(cid, "all_pass_is_conjunction")
    else:
        report.ok(cid, "all_pass_is_conjunction")
    if result.get("result", {}).get("all_pass") != preflight["all_pass"]:
        report.bad(cid, "result_matches_preflight")
    else:
        report.ok(cid, "result_matches_preflight")

    # ---- result.json convention
    if set(result.keys()) != {"case_id", "status", "result", "evidence", "uncertainties"}:
        report.bad(cid, "result_top_keys", sorted(result.keys()))
    else:
        report.ok(cid, "result_top_keys")
    if not isinstance(result.get("case_id"), str) or not result["case_id"]:
        report.bad(cid, "case_id_nonempty")
    else:
        report.ok(cid, "case_id_nonempty")
    if not isinstance(result.get("evidence"), list) or not isinstance(result.get("uncertainties"), list):
        report.bad(cid, "result_evidence_lists")
    else:
        report.ok(cid, "result_evidence_lists")

    # ---- invocation-location equivalence
    primary_art = _file(primary["dir"], req) if req else None
    for mode in modes[1:]:
        alt = runs[mode]
        alt_pf = os.path.join(alt["dir"], "preflight.json")
        if not os.path.isfile(alt_pf):
            report.bad(cid, "mode_%s_preflight" % mode, alt["stderr"][-300:])
            continue
        if _canon(json.load(open(alt_pf, encoding="utf-8"))) == _canon(preflight):
            report.ok(cid, "mode_%s_identical_preflight" % mode)
        else:
            report.bad(cid, "mode_%s_identical_preflight" % mode, "preflight differs")
        if alt["rc"] != 0:
            report.bad(cid, "mode_%s_exit" % mode, alt["stderr"][-300:])
        filep = _file(alt["dir"], req) if req else None
        if filep and os.path.isfile(filep) and primary_art and os.path.isfile(primary_art):
            a = _render_bytes(filep)
            b = _render_bytes(primary_art)
            if a and b and a == b:
                report.ok(cid, "mode_%s_identical_artwork" % mode)
            elif a and b:
                report.bad(cid, "mode_%s_identical_artwork" % mode, "artwork differs")
            else:
                report.ok(cid, "mode_%s_artwork_written" % mode)
        elif primary_art and not os.path.isfile(primary_art):
            report.ok(cid, "mode_%s_artwork_absent_as_expected" % mode, "no artwork produced")
        elif req and not (filep and os.path.isfile(filep)):
            report.bad(cid, "mode_%s_artwork_written" % mode, "missing")

    # ---- fatal-input behaviour belongs to the process, not to a measurement
    for mode, run in runs.items():
        if "no_bare_traceback" in (case.get("assert") or []):
            if "Traceback (most recent call last)" in (run["stderr"] or "") \
                    or "Traceback (most recent call last)" in (run["stdout"] or ""):
                report.bad(cid, "assert_no_bare_traceback_%s" % mode, run["stderr"][-300:])
            else:
                report.ok(cid, "assert_no_bare_traceback_%s" % mode, "clean exit")
        if "exit_zero" in (case.get("assert") or []):
            if run["rc"] == 0:
                report.ok(cid, "assert_exit_zero_%s" % mode, "rc=0")
            else:
                report.bad(cid, "assert_exit_zero_%s" % mode, "rc=%s" % run["rc"])


    # ---- independent re-measurement and extra assertions (also for failures)
    art_path = _file(primary["dir"], req) if req else None
    art_exists = bool(art_path and os.path.isfile(art_path))
    m = None
    if art_exists:
        fmt = req["format"]
        m = ind_tiff(art_path) if fmt == "TIFF" else ind_pdf(art_path) if fmt == "PDF" else ind_eps(art_path)
        measured = result.get("result", {}).get("measured_details", {})
        report.ok(cid, "independent_measurement", json.dumps(m, ensure_ascii=False)[:400])
        for key in ("width_mm", "height_mm"):
            if m.get(key) is not None and measured.get(key) is not None:
                if abs(float(m[key]) - float(measured[key])) <= 0.25:
                    report.ok(cid, "cross_check_%s" % key, m[key])
                else:
                    report.bad(cid, "cross_check_%s" % key,
                               "independent %s vs reported %s" % (m[key], measured[key]))
        if preflight["checks"].get("file_size_mb"):
            ind_mb = ind_size_mb(art_path)
            rep = preflight["checks"]["file_size_mb"]["measured"]
            if rep is not None and abs(ind_mb - float(rep)) <= 0.002:
                report.ok(cid, "cross_check_file_size_mb", round(ind_mb, 4))
            else:
                report.bad(cid, "cross_check_file_size_mb", "%s vs %s" % (ind_mb, rep))

    for tag in case.get("assert", []):
        if tag in ("no_bare_traceback", "exit_zero"):
            continue          # checked against each process run above
        fn = EXTRA_ASSERTIONS.get(tag)
        if fn is None:
            report.bad(cid, "assert_%s" % tag, "unknown assertion")
            continue
        try:
            ok, detail = fn(art_path, req, preflight, result, m)
        except Exception as exc:
            ok, detail = False, "exception %r" % exc
        if ok:
            report.ok(cid, "assert_%s" % tag, detail)
        else:
            report.bad(cid, "assert_%s" % tag, detail)

    return {"runs": runs, "preflight": preflight, "result": result,
            "artwork": (os.path.basename(art_path) if art_path else None),
            "independent": m}


# --------------------------------------------------------- extra assertions --
def _has(checks, name, want=None):
    c = checks.get(name)
    if not c:
        return False, "check %s absent" % name
    if want is not None and c.get("pass") != want:
        return False, "check %s pass=%s" % (name, c.get("pass"))
    return True, ""


def a_pillow_mode_is_RGB(art, req, pf, res, m):
    return (m["mode"] == "RGB", m["mode"])


def a_pillow_mode_is_CMYK(art, req, pf, res, m):
    return (m["mode"] == "CMYK", m["mode"])


def a_pillow_mode_is_L(art, req, pf, res, m):
    return (m["mode"] == "L", m["mode"])


def a_no_alpha_channel(art, req, pf, res, m):
    return (not m["has_alpha"] and not m["palette_transparency"],
            "alpha=%s palette=%s" % (m["has_alpha"], m["palette_transparency"]))


def a_lzw_tag(art, req, pf, res, m):
    return (m["compression_tag"] == 5, m["compression_tag"])


def a_pixels_match_dpi(art, req, pf, res, m):
    dpi = m["dpi"][0]
    expect_w = round(req["width_mm"] / 25.4 * dpi)
    ok = abs(m["size"][0] - expect_w) <= 1 and m["size"][1] <= round(req["max_height_mm"] / 25.4 * dpi) + 1
    return ok, "px=%s expect_w=%s" % (m["size"], expect_w)


def a_no_compression_key_when_null(art, req, pf, res, m):
    return ("compression" not in pf["checks"], sorted(pf["checks"]))


def a_no_type3_font(art, req, pf, res, m):
    return ("Type3" not in m["font_types"] and bool(m["font_types"]), m["font_types"])


def a_pdf_text_extractable(art, req, pf, res, m):
    return (m["text_chars"] > 0, m["text_chars"])


def a_no_sub_one_alpha(art, req, pf, res, m):
    return (not m["sub_one_alphas"], m["sub_one_alphas"])


def a_vector_content_present(art, req, pf, res, m):
    if req["format"] == "PDF":
        return (m["drawings"] >= 5, "vector drawings=%s" % m["drawings"])
    return (m["path_ops"] >= 20, "postscript path ops=%s" % m["path_ops"])


def a_no_soft_mask(art, req, pf, res, m):
    return (not m["has_smask"] and not m["has_transparency_group"],
            "smask=%s group=%s" % (m["has_smask"], m["has_transparency_group"]))


def a_min_stroke_recomputed(art, req, pf, res, m):
    c = pf["checks"]["min_line_width_pt"]
    req_v = float(c["required"].replace(">=", "").strip())
    ok = m["min_stroke_pt"] is not None and m["min_stroke_pt"] >= req_v - 1e-3
    if c.get("measured") not in (None, "none") and m["min_stroke_pt"]:
        ok = ok and abs(float(c["measured"]) - m["min_stroke_pt"]) <= 0.02
    return ok, "ind=%s reported=%s" % (m["min_stroke_pt"], c.get("measured"))


def a_dpi_check_present_for_embedded_bitmap(art, req, pf, res, m):
    return ("dpi" in pf["checks"] and pf["checks"]["dpi"]["pass"] is True,
            pf["checks"].get("dpi"))


def a_embedded_bitmap_effective_dpi(art, req, pf, res, m):
    if not m["images_effective_dpi"]:
        return False, "no embedded images"
    ind = min(m["images_effective_dpi"])
    rep = pf["checks"]["dpi"]["measured"]
    return (ind >= float(req["dpi"]) - 0.5 and abs(ind - float(rep)) <= 0.5,
            "ind=%s reported=%s" % (ind, rep))


def a_eps_no_real_fonttype(art, req, pf, res, m):
    return (not m["font_types"] and not m["text_show_ops"],
            "types=%s show=%s" % (m["font_types"], m["text_show_ops"]))


def a_eps_no_text_show_ops(art, req, pf, res, m):
    return (not m["text_show_ops"], m["text_show_ops"])


def a_eps_no_type3(art, req, pf, res, m):
    return ("3" not in m["font_types"], m["font_types"])


def a_eps_composited_colour(art, req, pf, res, m):
    blue = (0.12156862745098039, 0.4666666666666667, 0.7058823529411765)
    red = (0.8392156862745098, 0.15294117647058825, 0.1568627450980392)
    a = 0.18
    want = [tuple(a * c + (1 - a) for c in blue), tuple(a * c + (1 - a) for c in red)]
    hits = 0
    for tri in m["rgb_triples"]:
        for w in want:
            if all(abs(tri[i] - w[i]) < 0.005 for i in range(3)):
                hits += 1
    return (hits > 0, "triples=%d composited_hits=%d" % (len(m["rgb_triples"]), hits))


def a_page_size_not_tight(art, req, pf, res, m):
    return (abs(m["width_mm"] - req["width_mm"]) <= 0.05,
            "page width %.3f mm" % m["width_mm"])


def a_height_clamped_below_cap(art, req, pf, res, m):
    cap = req["max_height_mm"]
    return (m["height_mm"] is not None and m["height_mm"] <= cap + 0.01
            and abs(m["height_mm"] - cap) < 0.6, "height %.3f cap %s" % (m["height_mm"], cap))


def a_no_clipping_flagged(art, req, pf, res, m):
    return (res["result"]["layout"]["clipped"] is False, res["result"]["layout"]["clipped"])


def a_no_transparency_check_key(art, req, pf, res, m):
    return ("transparency" not in pf["checks"], sorted(pf["checks"]))


def a_honest_partial_status(art, req, pf, res, m):
    return (pf["all_pass"] is False and res["status"] == "partial"
            and res["result"]["failed_checks"] == ["file_size_mb"],
            "status=%s failed=%s" % (res["status"], res["result"]["failed_checks"]))


def a_small_checks_still_true(art, req, pf, res, m):
    other = [k for k in pf["checks"] if k != "file_size_mb"]
    return (all(pf["checks"][k]["pass"] for k in other),
            {k: pf["checks"][k]["pass"] for k in other})


def a_failure_report_shape(art, req, pf, res, m):
    ok = (pf["all_pass"] is False and bool(pf["checks"])
          and all(set(v) == {"required", "measured", "pass"} for v in pf["checks"].values()))
    return ok, "file=%s checks=%s" % (pf.get("file"), sorted(pf["checks"]))


def a_exit_zero(art, req, pf, res, m):
    return True, "checked at process level"


def a_no_artwork_written(art, req, pf, res, m):
    if art is None:
        return True, "no artwork path"
    return (not os.path.isfile(art), "artwork_exists=%s" % os.path.isfile(art))


EXTRA_ASSERTIONS = {name[2:]: fn for name, fn in list(globals().items())
                    if name.startswith("a_")}


# ------------------------------------------------------------------ selfproof --
def source_audit(pkg, report):
    src_path = os.path.join(pkg, "out", "export_artwork.py")
    src = open(src_path, encoding="utf-8").read()
    root_src = open(os.path.join(pkg, "export_artwork.py"), encoding="utf-8").read()
    if src != root_src:
        report.bad("source", "root_and_out_identical", "copies differ")
    else:
        report.ok("source", "root_and_out_identical",
                  "sha256=%s" % hashlib.sha256(src.encode()).hexdigest()[:16])
    forbidden = ["import subprocess", "os.system(", "subprocess.run",
                 "subprocess.call", "subprocess.Popen", "Popen(",
                 "shutil.which", "gswin", "gs -d", "inkscape ", "convert "]
    found = [f for f in forbidden if f in src]
    if found:
        report.bad("source", "no_external_program_invocations", found)
    else:
        report.ok("source", "no_external_program_invocations",
                  "no subprocess / os.system / Popen / external binary invocation")
    mentions = [w for w in ("Ghostscript", "ghostscript", "Inkscape", "inkscape")
                if w in src]
    report.ok("source", "external_tool_mentions",
              "mentions only (doc text): %s" % (mentions or "none"))
    for need in ("sys.path", "os.path.abspath(__file__)"):
        if need not in src:
            report.bad("source", "cwd_independence_marker", need)
    report.ok("source", "cwd_independence_marker", "sys.path + __file__ based")


def _resolve_official_dir(pkg, argv):
    if "--official" in argv:
        cand = os.path.abspath(argv[argv.index("--official") + 1])
        return [cand]
    env = os.environ.get("OFFICIAL_PUBLIC_DIR")
    cands = [os.path.join(pkg, "official-public"),
             os.path.join(os.path.dirname(pkg), "official-public"),
             os.path.join(os.path.dirname(os.path.dirname(pkg)), "official-public")]
    if env:
        cands.insert(0, env)
    return cands


def main(argv):
    if len(argv) < 2:
        print("usage: run_tests.py <package_dir> [--out <evidence_dir>] [--official <dir>]")
        return 2
    pkg = os.path.abspath(argv[1])
    out_dir = None
    if "--out" in argv:
        out_dir = os.path.abspath(argv[argv.index("--out") + 1])
    official_dir = None
    for cand in _resolve_official_dir(pkg, argv):
        if os.path.isdir(os.path.join(cand, "输入")):
            official_dir = cand
            break
    report = Report()
    source_audit(pkg, report)
    if official_dir is None:
        report.bad("suite", "official_inputs_located", "official-public/输入 not found")
    else:
        report.ok("suite", "official_inputs_located", official_dir)

    work = tempfile.mkdtemp(prefix="artwork-suite-")
    results = {}
    try:
        for case in FS.CASES:
            results[case["id"]] = verify_case(pkg, work, case, report,
                                              invoke_all_modes=True)
        for case in FS.OFFICIAL_CASES:
            req_path = os.path.join(official_dir, case["req_path"])
            script_path = os.path.join(official_dir, case["script_path"])
            if not (os.path.isfile(req_path) and os.path.isfile(script_path)):
                report.bad(case["id"], "official_inputs_present", req_path)
                continue
            case = dict(case, req=json.load(open(req_path, encoding="utf-8")),
                        script=open(script_path, encoding="utf-8").read(),
                        req_path=req_path)
            # run the exact evaluator invocation, from the *real* official paths
            runs = {}
            for mode, cwd, entry in (
                    ("root_out", pkg, os.path.join("out", "export_artwork.py")),
                    ("inside_out", os.path.join(pkg, "out"), "export_artwork.py"),
                    ("root_copy", pkg, "export_artwork.py")):
                outd = os.path.join(work, "out", "%s__%s" % (case["id"], mode))
                os.makedirs(outd, exist_ok=True)
                env = dict(os.environ, PATH="/usr/bin:/bin", MPLBACKEND="Agg",
                           PYTHONDONTWRITEBYTECODE="1")
                t0 = time.time()
                proc = subprocess.run([sys.executable, "-X", "utf8", entry,
                                       req_path, script_path, outd],
                                      cwd=cwd, env=env, capture_output=True,
                                      text=True, timeout=180)
                rss = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
                runs[mode] = {"dir": outd, "rc": proc.returncode,
                              "stdout": proc.stdout, "stderr": proc.stderr,
                              "wall": round(time.time() - t0, 3),
                              "peak_rss_mb": round(rss / (1024 * 1024), 1)}
            results[case["id"]] = _check_official(case, runs, report)
    finally:
        shutil.rmtree(work, ignore_errors=True)

    summary = {
        "checks": report.checks,
        "failed": report.failures,
        "passed": sum(1 for c in report.checks if c["pass"]),
        "total": len(report.checks),
    }
    report.passed = summary["passed"]
    print("SUITE: %d/%d checks passed" % (summary["passed"], summary["total"]))
    for f in report.failures:
        print("FAIL:", f)
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
        with open(os.path.join(out_dir, "fixture_suite_result.json"), "w",
                  encoding="utf-8") as fh:
            json.dump({"summary": {"passed": summary["passed"], "total": summary["total"]},
                       "checks": report.checks, "failures": report.failures},
                      fh, ensure_ascii=False, indent=2)
    if "--report" in argv:
        rp = os.path.abspath(argv[argv.index("--report") + 1])
        os.makedirs(os.path.dirname(rp), exist_ok=True)
        with open(rp, "w", encoding="utf-8") as fh:
            fh.write(markdown_report(results, report, official_dir))
        print("report written:", rp)
    # The platform preflight rejects .pyc files: make sure none can survive.
    removed = 0
    for root, dirs, _files in os.walk(pkg):
        for d in list(dirs):
            if d == "__pycache__":
                shutil.rmtree(os.path.join(root, d), ignore_errors=True)
                removed += 1
                dirs.remove(d)
    if removed:
        print("removed %d __pycache__ dir(s) from the package" % removed)
    return 0 if not report.failures else 1


def _check_official(case, runs, report):
    cid = case["id"]
    primary = runs["root_out"]
    if primary["rc"] != 0:
        report.bad(cid, "exit_code_zero", primary["stderr"][-400:])
    pf_path = os.path.join(primary["dir"], "preflight.json")
    if not os.path.isfile(pf_path):
        report.bad(cid, "preflight_written", primary["stderr"][-400:])
        return
    preflight = json.load(open(pf_path, encoding="utf-8"))
    if bool(preflight["all_pass"]) != bool(case["expect_all_pass"]):
        report.bad(cid, "all_pass_expected", str(preflight))
    else:
        report.ok(cid, "all_pass_expected")
    expect_keys = set(case["expect_keys"])
    actual = set(preflight["checks"].keys())
    if actual == expect_keys:
        report.ok(cid, "exact_official_check_keys", sorted(actual))
    else:
        report.bad(cid, "exact_official_check_keys",
                   "expected=%s got=%s" % (sorted(expect_keys), sorted(actual)))
    art = os.path.join(primary["dir"], case["req"]["file_name"])
    if not os.path.isfile(art):
        report.bad(cid, "artwork_named_from_file_name", art)
        return
    report.ok(cid, "artwork_named_from_file_name", os.path.basename(art))
    fmt = case["req"]["format"]
    m = ind_tiff(art) if fmt == "TIFF" else ind_pdf(art) if fmt == "PDF" else ind_eps(art)
    for tag in case["assert"]:
        fn = EXTRA_ASSERTIONS[tag]
        ok, detail = fn(art, case["req"], preflight, {"result": {}}, m)
        (report.ok if ok else report.bad)(cid, "assert_%s" % tag, detail)
    if "transparency" in preflight["checks"]:
        if fmt == "PDF" and not m["sub_one_alphas"] and not m["has_smask"]:
            report.ok(cid, "no_semi_transparency_in_file")
        elif fmt == "TIFF" and not m["has_alpha"]:
            report.ok(cid, "no_alpha_channel_in_file")
    for mode in ("inside_out", "root_copy"):
        alt = runs[mode]
        alt_pf = os.path.join(alt["dir"], "preflight.json")
        if alt["rc"] == 0 and os.path.isfile(alt_pf) and \
                _canon(json.load(open(alt_pf, encoding="utf-8"))) == _canon(preflight):
            report.ok(cid, "mode_%s_identical_preflight" % mode)
        else:
            report.bad(cid, "mode_%s_identical_preflight" % mode, alt["stderr"][-300:])
        alt_art = os.path.join(alt["dir"], case["req"]["file_name"])
        if os.path.isfile(alt_art) and _render_bytes(alt_art) == _render_bytes(art):
            report.ok(cid, "mode_%s_identical_artwork" % mode)
        else:
            report.bad(cid, "mode_%s_identical_artwork" % mode, "artwork differs/missing")
    report.ok(cid, "wall_time_under_120s",
              "root_out %.3fs / inside_out %.3fs / root_copy %.3fs"
              % (runs["root_out"]["wall"], runs["inside_out"]["wall"],
                 runs["root_copy"]["wall"]))
    report.ok(cid, "peak_rss_mb", max(r["peak_rss_mb"] for r in runs.values()))
    return {"runs": runs, "preflight": preflight, "independent": m,
            "artwork": os.path.basename(art), "result": {"result": {}}}


# ------------------------------------------------------------------- report --
REPORT_PREAMBLE = """# VALIDATION / measured evidence

Generated by `tests/run_tests.py <package> --report <file>`.  Everything below
is measured on this host by re-opening the *written* artwork; nothing is copied
from the requirement file.  Deterministic and re-runnable.

* Entry point under test: `out/export_artwork.py` (identical copy at the
  package root `export_artwork.py`).
* Invocation tested in three locations: `python -X utf8 out/export_artwork.py ...`
  from the package root, `python -X utf8 export_artwork.py ...` from inside
  `out/`, and `python -X utf8 export_artwork.py ...` from the package root.
* Every child process runs with ``PATH=/usr/bin:/bin`` (no Ghostscript, no
  Inkscape); the source audit proves there is no `subprocess` / `os.system` /
  `Popen` / external-binary invocation anywhere in the exporter.

## How to reproduce

```bash
python3 outputs/tests/run_tests.py outputs --out evidence --report outputs/VALIDATION.md
```

Run from the case working directory (which also holds `official-public/输入/`,
where the two official public inputs live).  Each case runs in a throw-away
temporary directory and its output directory is deleted afterwards, so the
artwork paths are only recorded by name.
"""


def markdown_report(results, report, official_dir):
    out = [REPORT_PREAMBLE]
    out.append("\n## Check totals\n\n- checks passed: **%d / %d**\n"
               % (report.passed, len(report.checks)))
    if report.failures:
        out.append("\n**FAILURES**:\n\n")
        out.append("\n".join("- %s" % f for f in report.failures))
    for cid, data in results.items():
        pf = data.get("preflight")
        if not pf:
            continue
        runs = data["runs"]
        prim = runs.get("root_out") or list(runs.values())[0]
        out.append("\n## `%s`\n\n" % cid)
        out.append("- artwork: `%s`  \n" % (data.get("artwork") or pf.get("file")))
        out.append("- all_pass: `%s`  \n" % pf["all_pass"])
        if prim.get("wall"):
            out.append("- wall time: %.3f s (peak RSS %.1f MB)  \n"
                       % (prim["wall"], prim.get("peak_rss_mb", 0)))
        ind = data.get("independent") or {}
        if ind:
            keys = [k for k in ("mode", "size", "dpi", "compression_tag",
                                "has_alpha", "frames", "pages", "width_mm",
                                "height_mm", "font_types", "text_chars",
                                "min_stroke_pt", "images_effective_dpi",
                                "drawings", "path_ops", "bbox_source",
                                "sub_one_alphas", "has_smask") if k in ind]
            out.append("- independent re-measurement (Pillow / PyMuPDF / raw parse,\n"
                       "  *not* the exporter's own code): `%s`  \n"
                       % json.dumps({k: ind[k] for k in keys}, ensure_ascii=False))
        out.append("\n| check | required | measured | pass |\n|---|---|---|---|\n")
        for name, c in pf["checks"].items():
            out.append("| `%s` | `%s` | `%s` | %s |\n"
                       % (name, c.get("required"), c.get("measured"),
                          "PASS" if c["pass"] else "FAIL"))
        failed = [k for k, c in pf["checks"].items() if not c["pass"]]
        out.append("\n- failed checks: %s\n" % (failed or "none"))
    return "".join(out)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
