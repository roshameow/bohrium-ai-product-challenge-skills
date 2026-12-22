#!/usr/bin/env python3
"""fixtures — deterministic synthetic figures for the packaged tests/examples.

The submission package may contain TEXT files only, so the example case ships a
`figure-spec.json` (a text description of a synthetic figure) instead of a PNG.
This module renders that spec into pixels at run time with the standard-library
PNG codec, and applies the declared local edit, so the whole pipeline can be
exercised offline without shipping or downloading any binary.

Everything here is deliberately simple and deterministic: same spec -> same bytes.

NOT an organiser case and NOT an official answer.
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import json
import pathlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "scripts"))
import pngkit  # noqa: E402


def build_figure(spec):
    """Render a figure spec to (width, height, RGBA pix)."""
    w, h = int(spec["width"]), int(spec["height"])
    bg = tuple(spec.get("background", [255, 255, 255]))
    pix = bytearray(w * h * 4)
    for i in range(w * h):
        pix[4 * i] = bg[0]
        pix[4 * i + 1] = bg[1]
        pix[4 * i + 2] = bg[2]
        pix[4 * i + 3] = 255
    for obj in spec["objects"]:
        rect = pngkit.norm_to_px(obj["rect"], w, h)
        colour = tuple(obj["colour"])
        pngkit.blend_fill_rect(pix, w, h, rect, colour, 1.0)
        if obj.get("frame"):
            pngkit.draw_rect_outline(pix, w, h, rect, tuple(obj["frame"]), 1)
    return w, h, pix


def apply_edit(spec, pix, width, height, edit):
    """Apply one deterministic local edit; only the named object's rect changes."""
    out = bytearray(pix)
    target_id = edit["object"]
    obj = next((o for o in spec["objects"] if o["id"] == target_id), None)
    if obj is None:
        return out, {"object": target_id, "applied": False, "reason": "object not in spec"}
    rect = pngkit.norm_to_px(obj["rect"], width, height)
    colour = tuple(edit["to_rgb"])
    pngkit.blend_fill_rect(out, width, height, rect, colour, 1.0)
    return out, {"object": target_id, "applied": True, "rect_px": list(rect),
                 "from_rgb": list(obj["colour"]), "to_rgb": list(colour)}


def region_rects(spec, keys, width, height):
    rects = []
    for key in keys:
        obj = next((o for o in spec["objects"] if o["id"] == key), None)
        if obj:
            rects.append(pngkit.norm_to_px(obj["rect"], width, height))
    return rects


def load_spec(path):
    return json.loads(pathlib.Path(path).read_text(encoding="utf-8"))


def pixel_area(rect_px):
    return (rect_px[2] - rect_px[0]) * (rect_px[3] - rect_px[1])


def write_case_inputs(case_dir, spec_path, case, versions, scope, task, edit_spec):
    """Write the whole text-only input tree for one synthetic example."""
    case_dir = pathlib.Path(case_dir)
    (case_dir / "input").mkdir(parents=True, exist_ok=True)
    (case_dir / "expected").mkdir(parents=True, exist_ok=True)
    (case_dir / "illustrative").mkdir(parents=True, exist_ok=True)
    for name, payload in (("case.json", case), ("versions.json", versions),
                          ("capability_scope.json", scope), ("edit-spec.json", edit_spec)):
        (case_dir / "input" / name).write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (case_dir / "input" / "task.md").write_text(task, encoding="utf-8")
    (case_dir / "input" / "figure-spec.json").write_text(
        pathlib.Path(spec_path).read_text(encoding="utf-8"), encoding="utf-8")


# --------------------------------------------------------------------------- harness
def hex_to_rgb(text):
    if not isinstance(text, str):
        return None
    t = text.strip().lstrip("#")
    if len(t) == 3:
        t = "".join(c * 2 for c in t)
    if len(t) != 6:
        return None
    try:
        return [int(t[0:2], 16), int(t[2:4], 16), int(t[4:6], 16)]
    except ValueError:
        return None


def load_case_inputs(pkg_dir, name):
    d = pathlib.Path(pkg_dir) / "examples" / "example-case" / name / "input"
    out = {}
    for key, fname in (("case", "case.json"), ("versions", "versions.json"),
                       ("scope", "capability_scope.json"), ("edit_spec", "edit-spec.json"),
                       ("spec", "figure-spec.json")):
        out[key] = json.loads((d / fname).read_text(encoding="utf-8"))
    out["task"] = (d / "task.md").read_text(encoding="utf-8")
    return out


def apply_declared_edits(spec, pix, width, height, edit_spec):
    infos = []
    cur = bytearray(pix)
    for edit in edit_spec.get("edits", []):
        obj_id = edit.get("object_id")
        if not obj_id:
            idx = edit.get("region_index")
            if isinstance(idx, int) and idx < len(edit_spec.get("targets", [])):
                obj_id = edit_spec["targets"][idx].get("label")
        to_rgb = edit.get("to_rgb") or hex_to_rgb(edit.get("to"))
        if not obj_id or not to_rgb:
            infos.append({"edit_id": edit.get("edit_id"), "applied": False, "reason": "unresolved"})
            continue
        cur, info = apply_edit(spec, cur, width, height,
                               {"object": obj_id, "to_rgb": to_rgb})
        info["edit_id"] = edit.get("edit_id")
        infos.append(info)
    return cur, infos


def stage_case(pkg_dir, name, tmp, regenerate_versions=True):
    """Materialise the text-only example input into a runnable temp case."""
    tmp = pathlib.Path(tmp)
    (tmp / "input").mkdir(parents=True, exist_ok=True)
    (tmp / "work").mkdir(parents=True, exist_ok=True)
    (tmp / "output").mkdir(parents=True, exist_ok=True)
    inp = load_case_inputs(pkg_dir, name)
    src = pathlib.Path(pkg_dir) / "examples" / "example-case" / name / "input"
    for f in sorted(src.rglob("*")):
        if f.is_file():
            (tmp / "input" / f.name).write_text(f.read_text(encoding="utf-8"), encoding="utf-8")
    spec = inp["spec"]
    w, h = int(spec["width"]), int(spec["height"])
    orig = build_figure(spec)[2]
    cur = bytearray(orig)
    for ce in (inp["scope"].get("confirmed_edits") or []):
        rgb = ce.get("to_rgb") or hex_to_rgb(ce.get("to"))
        if rgb and ce.get("object"):
            cur, _info = apply_edit(spec, cur, w, h, {"object": ce["object"], "to_rgb": rgb})
    pngkit.write_png(tmp / "input" / "original.png", w, h, orig)
    pngkit.write_png(tmp / "input" / "current.png", w, h, cur)
    if regenerate_versions:
        versions = json.loads((tmp / "input" / "versions.json").read_text(encoding="utf-8"))
        for e in versions.get("versions", []):
            cand = tmp / "input" / str(e.get("file"))
            if cand.exists():
                e["sha256"] = sha_bytes(cand.read_bytes())
        (tmp / "input" / "versions.json").write_text(
            json.dumps(versions, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"spec": spec, "edit_spec": inp["edit_spec"], "case": inp["case"], "w": w, "h": h,
            "orig": orig, "current": cur, "tmp": tmp}


def sha_bytes(blob):
    import hashlib
    return hashlib.sha256(blob).hexdigest()


def run_cli(pkg_dir, script_rel, args, timeout=120):
    import subprocess
    argv = [sys.executable, "-B", str(pathlib.Path(pkg_dir) / script_rel)] + [str(a) for a in args]
    proc = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
    parsed = None
    try:
        parsed = json.loads(proc.stdout)
    except Exception:
        for line in reversed(proc.stdout.strip().splitlines()):
            try:
                parsed = json.loads(line)
                break
            except Exception:
                continue
    if not isinstance(parsed, (dict, list)):
        parsed = None
    return proc.returncode, parsed, proc.stdout, proc.stderr
