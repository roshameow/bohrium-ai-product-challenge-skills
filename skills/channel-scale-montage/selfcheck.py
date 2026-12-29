#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Small offline self-check for make_figure.py (writes only to a temp directory).

Usage:
    python -X utf8 selfcheck.py
"""
import base64
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

import numpy as np
from PIL import Image, TiffImagePlugin


def _pattern(h, w, seed, amp=2500):
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:h, 0:w]
    arr = rng.normal(100, 10, (h, w))
    for _ in range(4):
        cy, cx = rng.integers(0, h), rng.integers(0, w)
        sy, sx = max(8, h // 8), max(8, w // 8)
        arr += amp * rng.uniform(0.4, 1.0) * np.exp(
            -((yy - cy) ** 2 / (2 * sy ** 2) + (xx - cx) ** 2 / (2 * sx ** 2))
        )
    return np.clip(arr, 0, 4095).astype(np.uint16)


def _svg_ids(root):
    out = {}
    for el in root.iter():
        gid = el.attrib.get("id")
        if gid:
            out[gid] = el
    return out


def _find_img(root, gid):
    for el in root.iter():
        if el.attrib.get("id") == gid:
            href = el.attrib.get("{http://www.w3.org/1999/xlink}href") or el.attrib.get("href")
            return Image.open(io.BytesIO(base64.b64decode(href.split("base64,", 1)[1])))
    raise AssertionError("missing " + gid)


def run_case(tmp, name, cfg, sample_builders):
    inp = os.path.join(tmp, name + "_in")
    out = os.path.join(tmp, name + "_out")
    os.makedirs(inp)
    with open(os.path.join(inp, "figure.json"), "w", encoding="utf-8") as f:
        json.dump(cfg, f)
    for filename, builder in sample_builders:
        builder(inp, filename)
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "make_figure.py")
    subprocess.run(
        [sys.executable, "-X", "utf8", script, inp, out],
        cwd=tmp,
        check=True,
        timeout=90,
    )
    return inp, out


def make_json_sample(channels_by_page, h, w, px_val, unit, bits, keys, seed, filename):
    def builder(inp, stem):
        pages = [_pattern(h, w, seed + i) for i in range(len(channels_by_page))]
        frames = [Image.fromarray(p) for p in pages]
        frames[0].save(os.path.join(inp, stem + ".tif"), save_all=True, append_images=frames[1:])
        meta = {
            keys["px"]: px_val,
            keys["unit"]: unit,
            keys["bits"]: bits,
            keys["ch"]: [
                {keys["name"]: n, keys["em"]: em} for n, em in channels_by_page
            ],
        }
        with open(os.path.join(inp, stem + ".json"), "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False)
    return builder


def make_ome_sample(channels_by_page, h, w, px_val, unit, bits, filename, seed):
    def builder(inp, stem):
        pages = [_pattern(h, w, seed + i) for i in range(len(channels_by_page))]
        chan_xml = "".join(
            '<Channel Name="%s" EmissionWavelength="%s"/>' % (n, em)
            for n, em in channels_by_page
        )
        unit_attr = "" if unit is None else ' PhysicalSizeXUnit="%s"' % unit
        bits_attr = "" if bits is None else ' SignificantBits="%d"' % bits
        xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06">'
            '<Image ID="Image:0"><Pixels DimensionOrder="XYCZT" Type="uint16" '
            'SizeX="%d" SizeY="%d" SizeC="%d" SizeZ="1" SizeT="1" '
            'PhysicalSizeX="%s"%s%s>%s'
            % (w, h, len(channels_by_page), px_val, unit_attr, bits_attr, chan_xml)
            + "".join(
                '<TiffData FirstC="%d" IFD="%d" PlaneCount="1"/>' % (i, i)
                for i in range(len(channels_by_page))
            )
            + "</Pixels></Image></OME>"
        )
        info = TiffImagePlugin.ImageFileDirectory_v2()
        info[270] = xml
        frames = [Image.fromarray(p) for p in pages]
        frames[0].save(
            os.path.join(inp, stem + ".tif"),
            save_all=True,
            append_images=frames[1:],
            tiffinfo=info,
        )
    return builder


def main():
    tmp = tempfile.mkdtemp(prefix="montage_selfcheck_")
    try:
        errors = []
        # Case 1: 3 channels in shuffled page order, 2 samples, JSON + OME, 8.3 cm.
        c3 = [("DAPI", 461), ("Alexa Fluor 488", 519), ("Alexa Fluor 568", 603)]
        cfg1 = {
            "width_cm": 8.3,
            "samples": [
                {"name": "Control", "file": "ctrl.tif"},
                {"name": "siRNA", "file": "kd.ome.tif"},
            ],
        }
        keys = dict(px="PHYSICALSIZEX", unit="physicalsizexunit",
                    bits="significantbits", ch="channels",
                    name="name", em="emissionWavelength")
        b1 = make_json_sample([c3[1], c3[0], c3[2]], 300, 240, 180, "nm", 12, keys, 10, "ctrl")
        b2 = make_ome_sample([c3[2], c3[1], c3[0]], 280, 320, 0.108, None, 14, "kd.ome", 20)
        inp1, out1 = run_case(tmp, "case1", cfg1, [("ctrl", b1), ("kd.ome", b2)])

        info = json.load(open(os.path.join(out1, "figure_info.json"), encoding="utf-8"))
        if [c["name"] for c in info["samples"][0]["channels"]] != [c[0] for c in c3]:
            errors.append("channel sort order")
        if [s["name"] for s in info["samples"]] != ["Control", "siRNA"]:
            errors.append("sample order")
        if abs(info["samples"][0]["pixel_size_um"] - 0.18) > 1e-9:
            errors.append("nm unit conversion")
        if abs(info["samples"][1]["pixel_size_um"] - 0.108) > 1e-9:
            errors.append("default OME unit")
        if info["samples"][0]["bit_depth"] != 12 or info["samples"][1]["bit_depth"] != 14:
            errors.append("bit depth")
        if info["samples"][0]["channels"] != info["samples"][1]["channels"]:
            errors.append("unified LUT not identical")

        svg = ET.parse(os.path.join(out1, "figure.svg")).getroot()
        ids = _svg_ids(svg)
        for i in (1, 2):
            for gid in ("img-%d-1" % i, "img-%d-2" % i, "img-%d-3" % i,
                        "merge-%d" % i, "name-%d" % i, "scalebar-%d" % i,
                        "scalelabel-%d" % i):
                if gid not in ids:
                    errors.append("missing " + gid)
        for gid in ("chlabel-1", "chlabel-2", "chlabel-3", "chlabel-merge"):
            if gid not in ids:
                errors.append("missing " + gid)
        for gid, el in ids.items():
            if gid.startswith(("name-", "chlabel-", "scalelabel-")):
                for t in el.iter():
                    if t.tag.rsplit("}", 1)[-1] == "text":
                        m = re.search(r"font:\s*([0-9.]+)px", t.attrib.get("style", ""))
                        if not m or not (6.0 <= float(m.group(1)) <= 8.0):
                            errors.append("font size " + gid)
        # Scalebar length and label agreement.
        for i, smp in enumerate(info["samples"], 1):
            g = ids["scalebar-%d" % i]
            d = next(e for e in g.iter() if e.tag.rsplit("}", 1)[-1] == "path").attrib["d"]
            nums = [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", d)]
            bar_len = max(nums[0::2]) - min(nums[0::2])
            tr = ids["img-%d-1" % i].attrib["transform"]
            mat = [float(x) for x in re.search(r"matrix\(([^)]+)\)", tr).group(1).split()]
            disp_w = mat[0] * float(ids["img-%d-1" % i].attrib["width"])
            frac = bar_len / disp_w
            if not (0.08 - 1e-4 <= frac <= 0.40 + 1e-4):
                errors.append("scalebar fraction")
            lab = "".join(ids["scalelabel-%d" % i].itertext()).strip()
            m = re.match(r"([0-9]+(?:\.[0-9]+)?)\s*(nm|\u00b5m)\s*$", lab)
            if not m:
                errors.append("scalebar label " + lab)
            else:
                length_um = float(m.group(1)) / (1000.0 if m.group(2) == "nm" else 1.0)
                orig_w = _find_img(ids["img-%d-1" % i], "img-%d-1" % i).size[0]
                phys_w = orig_w * smp["pixel_size_um"]
                rel = abs(frac * phys_w - length_um) / length_um
                if rel >= 0.01:
                    errors.append("scalebar length error %.4f" % rel)
        png = Image.open(os.path.join(out1, "figure.png"))
        if abs(png.info.get("dpi", (0, 0))[0] - 300) > 1.5:
            errors.append("png dpi")
        if not os.path.isfile(os.path.join(out1, "figure.pdf")):
            errors.append("missing pdf")

        # Case 2: single channel -> no merge column.
        cfg2 = {"width_cm": 8.3, "samples": [{"name": "Only", "file": "one.tif"}]}
        b3 = make_json_sample([("DAPI", 461)], 256, 384, 0.5, "\u00b5m", 16, keys, 30, "one")
        inp2, out2 = run_case(tmp, "case2", cfg2, [("one", b3)])
        svg2 = ET.parse(os.path.join(out2, "figure.svg")).getroot()
        ids2 = _svg_ids(svg2)
        if "merge-1" in ids2 or "chlabel-merge" in ids2:
            errors.append("single channel should have no merge")
        if "img-1-1" not in ids2 or "scalebar-1" not in ids2:
            errors.append("single channel required ids")

        if errors:
            print("SELFCHECK FAIL")
            for e in errors:
                print(" -", e)
            return 1
        print("SELFCHECK PASS")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
