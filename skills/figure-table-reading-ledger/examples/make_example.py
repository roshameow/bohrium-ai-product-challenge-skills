#!/usr/bin/env python3
"""make_example.py — build the synthetic illustrative example and run the full pipeline.

The example is author-authored and SYNTHETIC (not an organizer case, not an official
answer).  The raster fixture is generated in a work directory because the submission
package accepts only text files.

Usage:
  python3 examples/make_example.py --out /tmp/figread-example [--update-example]

Steps: write <out>/input/{case.json,material.json,artifacts/EX01-fig1.png}
       -> figure_scan probe <out>/work
       -> copy EX01/readings.json to <out>/work/readings.json
       -> assemble_result -> <out>/output/result.json + interpretation-notes.md
       -> result_check -> <out>/work/readback.json
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import hashlib
import json
import pathlib
import shutil
import struct
import zlib

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import figure_scan as fs
import assemble_result as ar
import result_check as rc

W, H = 400, 300


def chunk(typ: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + typ + data + struct.pack(">I", zlib.crc32(typ + data) & 0xFFFFFFFF)


def example_pixel(x, y):
    white, black = (255, 255, 255), (0, 0, 0)
    if 40 <= y <= 252 and 50 <= x <= 52:
        return black
    if 250 <= y <= 252 and 50 <= x <= 360:
        return black
    if y in (250, 200, 150, 100, 50) and 40 <= x <= 50:
        return black
    if 80 <= x <= 120 and 150 <= y <= 249:
        return (200, 30, 30)
    if 160 <= x <= 200 and 110 <= y <= 249:
        return (30, 160, 30)
    if 240 <= x <= 280 and 90 <= y <= 249:
        return (30, 30, 200)
    return white


def write_png(path: pathlib.Path, w: int, h: int, pixel_fn):
    raw = bytearray()
    for y in range(h):
        raw.append(0)
        for x in range(w):
            r, g, b = pixel_fn(x, y)
            raw.extend((r & 255, g & 255, b & 255))
    data = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
    data += chunk(b"IDAT", zlib.compress(bytes(raw), 6)) + chunk(b"IEND", b"")
    path.write_bytes(data)


def build(out_dir: pathlib.Path) -> dict:
    inp = out_dir / "input"
    work = out_dir / "work"
    out = out_dir / "output"
    (inp / "artifacts").mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)

    png = inp / "artifacts" / "EX01-fig1.png"
    write_png(png, W, H, example_pixel)
    sha = hashlib.sha256(png.read_bytes()).hexdigest()

    case = json.loads((HERE / "EX01" / "input.json").read_text(encoding="utf-8"))
    case["organizer_supplied_scope"]["required_actual_image_files"][0]["sha256"] = sha
    (inp / "case.json").write_text(json.dumps(case, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    shutil.copyfile(HERE / "EX01" / "materials" / "material.json", inp / "material.json")
    shutil.copyfile(HERE / "EX01" / "readings.json", work / "readings.json")

    fs.main(["probe", "--input", str(inp), "--out", str(work)])
    res = ar.assemble(inp / "case.json", inp, work, work / "readings.json",
                      out / "result.json", out / "interpretation-notes.md")
    rep = rc.check(out / "result.json", inp / "case.json", inp, work)
    (work / "readback.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1, sort_keys=True) + "\n",
                                        encoding="utf-8")
    print(f"[make_example] status={res['status']} claims={len(res['claims'])} "
          f"uncertainties={len(res['uncertainties'])} readback={rep['verdict']} "
          f"{rep['passed']}/{rep['total']}")
    return {"out_dir": out_dir, "status": res["status"], "readback": rep, "sha": sha}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="/tmp/figread-example")
    ap.add_argument("--update-example", action="store_true")
    args = ap.parse_args(argv)
    out_dir = pathlib.Path(args.out)
    info = build(out_dir)
    if args.update_example:
        ill = HERE / "EX01" / "illustrative"
        ill.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(out_dir / "output" / "result.json", ill / "result.json")
        shutil.copyfile(out_dir / "work" / "readback.json", ill / "readback.json")
        print(f"[make_example] updated {ill}")
    print(f"EXAMPLE_OK status={info['status']} readback={info['readback']['verdict']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
