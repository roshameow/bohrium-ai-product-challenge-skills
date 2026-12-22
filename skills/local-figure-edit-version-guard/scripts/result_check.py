#!/usr/bin/env python3
"""result_check — read the finished result.json back against the published rules.

This is the canonical read-back step: it re-derives the contract conformance,
checks that `status` matches the actual evidence (V16), that the version ledger's
hashes still match the bytes on disk (V02), and that the artifacts named by the
contract exist. It does not re-judge the pixel metrics (that is `edit_verify`).

ADVISORY: always exits 0. `readback: review` is a "look at this" hint, never a
refusal.

  python3 result_check.py --case /input/case.json --result /app/output/result.json \\
      --output-dir /app/output --work /app/work --out /app/work/readback.json --json
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
import pathlib

PKG_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PKG_ROOT / "scripts"))

import edit_guard  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Read the result back (advisory, exit 0).")
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--result", default="/app/output/result.json")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--output-dir", default="/app/output")
    ap.add_argument("--out", default=None)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    ns = argparse.Namespace(case=args.case, result=args.result, work=args.work,
                            output_dir=args.output_dir,
                            out=args.out or str(pathlib.Path(args.work) / "readback.json"))
    try:
        rc = edit_guard.cmd_check(ns)
    except Exception as exc:  # noqa: BLE001 - advisory layer
        print(json.dumps({"ok": False, "advisory": True,
                          "error": "%s: %s" % (type(exc).__name__, exc)}, ensure_ascii=False))
        return 0
    if args.json and pathlib.Path(ns.out).exists():
        print(pathlib.Path(ns.out).read_text(encoding="utf-8"))
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
