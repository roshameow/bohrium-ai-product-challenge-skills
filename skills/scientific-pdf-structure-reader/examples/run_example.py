#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""run_example.py -- minimal, reproducible call example (ILLUSTRATIVE, not an official case).

The example PDF is not shipped (the package is text-only), so this script builds it
from the shipped JSON spec with the shipped deterministic writer, writes the case
input, and runs the same entry point the evaluator uses.

  python3 examples/run_example.py            # writes examples/example-output/
  python3 examples/run_example.py --out DIR

Outputs: extraction.json, report.md, result.json (real outputs of the shipped
command on a synthetic paper -- illustrative interface, not a competition result).
"""
from __future__ import annotations

import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import extract  # noqa: E402
import synth_pdf  # noqa: E402

CASE_INPUT = os.path.join(HERE, "example-case", "EX01", "input")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default=os.path.join("examples", "example-output"))
    args = ap.parse_args(argv)
    os.chdir(ROOT)
    spec_path = os.path.join("examples", "example-case", "EX01", "input", "paper_spec.json")
    case_path = os.path.join("examples", "example-case", "EX01", "input", "case.json")
    pdf_path = os.path.join("examples", "example-case", "EX01", "input", "EX01.pdf")
    print("build  : %s -> %s" % (spec_path, pdf_path))
    synth_pdf.cmd_build(argparse.Namespace(spec=spec_path, out=pdf_path, truth=None))
    try:
        print("run    : extract.py run --case %s --out %s" % (case_path, args.out))
        rc = extract.main(["run", "--case", case_path, "--out", args.out])
    finally:
        if os.path.isfile(pdf_path):
            os.remove(pdf_path)
    print("files  : %s" % sorted(os.listdir(args.out)))
    return rc


if __name__ == "__main__":
    sys.exit(main())
