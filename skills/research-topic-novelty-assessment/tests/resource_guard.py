#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Resource guard: measure peak RSS and wall time of a full assessment.

Runs the engine as a child process (so ``ru_maxrss`` is the child's peak),
on the bundled example and on a generated large corpus, and checks the declared
budgets: < 200 MB peak RSS and < 20 s wall time per case.

    python3 tests/resource_guard.py
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
SCRIPTS = os.path.join(PKG, "scripts")
LIMIT_MB = 200.0
LIMIT_SECONDS = 20.0

WRAPPER = r"""
import json, resource, subprocess, sys, time
cmd = sys.argv[1:]
start = time.time()
proc = subprocess.run(cmd, capture_output=True, text=True)
elapsed = time.time() - start
usage = resource.getrusage(resource.RUSAGE_CHILDREN)
peak = usage.ru_maxrss
if sys.platform == "darwin":
    peak_mb = peak / (1024.0 * 1024.0)
else:
    peak_mb = peak / 1024.0
print(json.dumps({"returncode": proc.returncode, "seconds": elapsed,
                  "peak_mb": peak_mb, "stdout": proc.stdout[-2000:],
                  "stderr": proc.stderr[-2000:]}))
"""


def measure(input_dir, work, out):
    wrapper = os.path.join(tempfile.mkdtemp(prefix="guard-"), "wrapper.py")
    with open(wrapper, "w", encoding="utf-8") as handle:
        handle.write(WRAPPER)
    proc = subprocess.run(
        [sys.executable, "-B", wrapper, sys.executable, "-B",
         os.path.join(SCRIPTS, "assess.py"), "assess",
         "--input", input_dir, "--work", work, "--output", out],
        capture_output=True, text=True, timeout=300)
    if proc.returncode != 0:
        raise RuntimeError("wrapper failed: %s %s" % (proc.stdout, proc.stderr))
    return json.loads(proc.stdout.strip().splitlines()[-1])


def large_corpus(root):
    """30 sources, ~1.2 MB total, ~2000 sentence passages."""
    for i in range(30):
        sections = []
        for j in range(5):
            paragraph = (
                "Graph neural networks for single-cell perturbation response "
                "prediction propagate expression over an interaction graph and "
                "are evaluated with mean absolute error against a linear "
                "baseline. Causal discovery methods recover directed regulatory "
                "graphs but edge recovery remains low at realistic sample "
                "sizes. Contrastive pretraining aligns augmented views of the "
                "same cell and improves representation quality without "
                "providing causal structure. Encoding batch effects and donor "
                "variation remains an open problem, and reported gains are not "
                "significant under perturbation-disjoint splits. ")
            sections.append("## Section %d\n\n%s\n" % (j + 1, paragraph * 2))
        path = os.path.join(root, "sources", "source%02d.md" % i)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("# Source %d\n\n" % i + "\n".join(sections))
    with open(os.path.join(root, "case.json"), "w", encoding="utf-8") as handle:
        json.dump({
            "case_id": "GUARD-LARGE",
            "research_idea": ("We propose a causal graph neural network with a "
                              "contrastive objective that predicts single-cell "
                              "perturbation responses and generalises to unseen "
                              "perturbations better than linear baselines."),
            "claims": [
                "We propose a causal graph neural network trained with a "
                "contrastive objective for perturbation response prediction.",
                "We introduce a benchmark dataset of 1.2 million perturbed "
                "cells with directed regulatory labels.",
            ],
            "constraints": ("We have access to three CRISPR screens and one "
                            "A100 GPU for six weeks."),
        }, handle, indent=2)


def check_case(name, result, verbose=True):
    ok = True
    if result["returncode"] != 0:
        print("FAIL %s: engine exit %d" % (name, result["returncode"]))
        ok = False
    if result["peak_mb"] > LIMIT_MB:
        print("FAIL %s: peak RSS %.1f MB > %.0f MB"
              % (name, result["peak_mb"], LIMIT_MB))
        ok = False
    if result["seconds"] > LIMIT_SECONDS:
        print("FAIL %s: %.2f s > %.0f s"
              % (name, result["seconds"], LIMIT_SECONDS))
        ok = False
    if verbose:
        print("%-12s peak=%7.1f MB  wall=%6.2f s  exit=%d"
              % (name, result["peak_mb"], result["seconds"],
                 result["returncode"]))
    return ok


def main():
    ok = True

    example = os.path.join(PKG, "examples", "synthetic-topic")
    work = tempfile.mkdtemp(prefix="guard-work-")
    out = tempfile.mkdtemp(prefix="guard-out-")
    ok &= check_case("example", measure(example, work, out))

    root = tempfile.mkdtemp(prefix="guard-large-")
    try:
        large_corpus(root)
        work2 = tempfile.mkdtemp(prefix="guard-work-")
        out2 = tempfile.mkdtemp(prefix="guard-out-")
        result = measure(root, work2, out2)
        ok &= check_case("large", result)
        result_path = os.path.join(out2, "result.json")
        if os.path.exists(result_path):
            payload = json.load(open(result_path, encoding="utf-8"))
            print("large corpus: %d sources, %d evidence rows, status=%s"
                  % (len(payload.get("sources", [])),
                     len(payload.get("evidence_matrix", [])),
                     payload.get("status_detail", {}).get("state")))
        else:
            print("FAIL large: no result.json")
            ok = False
    finally:
        shutil.rmtree(root, ignore_errors=True)

    print("")
    if ok:
        print("resource_guard: PASS (< %.0f MB, < %.0f s)" % (LIMIT_MB,
                                                             LIMIT_SECONDS))
        return 0
    print("resource_guard: FAIL")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
