#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Resource-guard test: the full pipeline under a hard memory ceiling.

The harbor verifier runs the Skill in a memory-limited process; an unbounded
sidecar export (a 50k-line JSONL) or an unbounded PDF used to push the engine
well past a gigabyte and get the verifier OOM-killed.  This test builds a
realistic corpus (>= 9 files, one 8 MB PDF and a 50k-line sidecar), runs the
whole ``prepare -> finalize -> validate -> retrieve`` pipeline, and fails unless
it completes while staying under ``CAP_BYTES``.

Memory enforcement is a cgroup-less equivalent that works on both Linux and
macOS:

* on Linux the child additionally sets ``RLIMIT_AS`` to the cap (a real kernel
  limit); and
* on every platform a watchdog thread inside the child watches the process peak
  RSS (``ru_maxrss``) and aborts if the cap is crossed.

Run directly::

    python3 tests/resource_guard.py            # standalone
    ANNOTATE_RESOURCE_GUARD=1 python3 tests/run_tests.py

The child is this same file re-executed with ``--child`` so the test needs no
extra module in the package.
"""
from __future__ import annotations

import json
import os
import resource
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
PKG = HERE.parent
SCRIPTS = PKG / "scripts"
# The verifier may run under a low RLIMIT_AS (address-space) cap.  The guard
# sets a real 128 MB RLIMIT_AS in the child on Linux and, on every platform,
# watches the peak RSS (ru_maxrss) against a 96 MB ceiling.  It also bounds
# wall time so a memory fix cannot trade correctness for an unbounded run.
AS_CAP_MB = 128
AS_CAP_BYTES = AS_CAP_MB * 1024 * 1024
RSS_CAP_MB = 96
RSS_CAP_BYTES = RSS_CAP_MB * 1024 * 1024
WALL_CAP_SECONDS = 8.0
CAP_MB = AS_CAP_MB  # backwards-compatible alias for callers
CAP_BYTES = AS_CAP_BYTES
JSONL_LINES = 50000
PDF_TARGET_BYTES = 8_000_000


def _rss_bytes() -> int:
    value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    # macOS reports bytes, Linux reports kilobytes.
    return value if sys.platform == "darwin" else value * 1024


# --------------------------------------------------------------------------
# corpus (synthetic; built at run time so no binary is shipped)
# --------------------------------------------------------------------------
def _make_big_pdf(target_bytes: int = PDF_TARGET_BYTES) -> bytes:
    out = bytearray(b"%PDF-1.7\n")
    children = []
    n_pages = 420
    nextnum = 3
    text_chunk = (b"BT /F1 10 Tf 72 720 Td (The stabilised interface retains "
                  b"92% capacity after 500 cycles.) Tj ET\n"
                  b"BT /F1 10 Tf 72 700 Td (Films were dried at 60 C for 12 h "
                  b"under vacuum in the glovebox.) Tj ET\n"
                  b"BT /F1 10 Tf 72 680 Td (" + b"filler text " * 200 + b") Tj ET\n")

    def emit(num: int, body: bytes) -> None:
        out.extend(b"%d 0 obj\n" % num)
        out.extend(body)
        out.extend(b"\nendobj\n")

    for i in range(n_pages):
        pnum, cnum = nextnum, nextnum + 1
        anums = [nextnum + 2, nextnum + 3, nextnum + 4]
        nextnum += 5
        children.append(pnum)
        emit(pnum, b"<< /Type /Page /Parent 2 0 R /Contents %d 0 R "
                   b"/MediaBox [0 0 612 792] /Annots [%s] >>" % (
                       cnum, b" ".join(b"%d 0 R" % a for a in anums)))
        emit(cnum, b"<< /Length %d >>\nstream\n" % len(text_chunk) +
                   text_chunk + b"endstream")
        emit(anums[0], b"<< /Type /Annot /Subtype /Highlight /Rect [70 695 300 712] "
                       b"/QuadPoints [70 712 300 712 70 695 300 695] /C [1 0.8 0] "
                       b"/T (Alice) /M (D:20240101000000Z) /NM (ann-%d-a) "
                       b"/Contents (key result %d) >>" % (i, i))
        emit(anums[1], b"<< /Type /Annot /Subtype /Text /Rect [30 695 45 710] "
                       b"/C [0 0 1] /T (Bob) /Contents (check this %d) >>" % i)
        emit(anums[2], b"<< /Type /Annot /Subtype /Underline /Rect [10 20 600 40] "
                       b"/QuadPoints [10 40 600 40 10 20 600 20] /C [0 0.5 0] "
                       b"/Contents (method note %d with a fairly long piece of "
                       b"annotation content so the anchor text is non-trivial) >>" % i)
    emit(1, b"<< /Type /Catalog /Pages 2 0 R >>")
    emit(2, b"<< /Type /Pages /Kids [%s] /Count %d /MediaBox [0 0 612 792] >>"
            % (b" ".join(b"%d 0 R" % c for c in children), n_pages))
    out += b"trailer\n<< /Root 1 0 R >>\n%%EOF\n"
    padding = target_bytes - len(out)
    if padding > 0:
        out += b"\n% " + (b"P" * padding)
    return bytes(out)


def build_corpus(root: Path) -> dict:
    lib = root / "library"
    papers = lib / "papers"
    admin = lib / "admin"
    papers.mkdir(parents=True)
    admin.mkdir(parents=True)

    (papers / "big-paper.pdf").write_bytes(_make_big_pdf())
    with open(papers / "zotero-export.jsonl", "w", encoding="utf-8") as handle:
        for i in range(JSONL_LINES):
            handle.write(json.dumps({
                "id": "ann-%06d" % i, "page": (i % 400) + 1,
                "text": "highlighted passage number %d about interface "
                        "stability and capacity retention after 500 cycles" % i,
                "comment": "reviewer note %d" % i, "color": "#ffd400",
                "author": "Alice", "created": "2024-01-%02d" % ((i % 28) + 1),
                "tags": ["key result", "topic-%d" % (i % 20)],
            }) + "\n")
    with open(papers / "zotero-export.csv", "w", encoding="utf-8") as handle:
        handle.write("Key,Type,Author,Page,Text,Comment,Color,Created\n")
        for i in range(20000):
            handle.write(
                "AAAA%06d,highlight,Alice,%d,\"highlighted passage number %d about "
                "interface stability and capacity retention after 500 cycles\","
                "\"reviewer note %d\",#ffd400,2024-01-%02d\n"
                % (i, (i % 400) + 1, i, i, (i % 28) + 1))
    (papers / "reading-notes.md").write_text(
        "# Notes\n\n> Films were dried at 60 C for 12 h under vacuum.\n\n"
        "- Cell assembly followed the 2032 coin-cell procedure. :: method\n" * 30,
        encoding="utf-8")
    (papers / "clipping.html").write_text(
        "<html><body><blockquote data-page='3'>Capacity retention above 90% "
        "after 500 cycles is reported, but the measurement temperature is not "
        "stated.</blockquote><p><mark>interface stabilisation is the dominant "
        "degradation pathway</mark></p></body></html>", encoding="utf-8")
    (papers / "paper-v1.annotations.json").write_text(json.dumps({"annotations": [
        {"id": "a1", "page": 2,
         "text": "The stabilised interface retains 92% capacity after 500 cycles.",
         "color": "#ffd400", "comment": "key"},
        {"id": "a2", "page": 3,
         "text": "Drying time is shorter than the standard protocol.",
         "color": "#a0e7a0"},
    ]}), encoding="utf-8")
    (papers / "paper-v2.annotations.json").write_text(json.dumps({"annotations": [
        {"id": "a1", "page": 2,
         "text": "The stabilised interface retains 92% capacity after 500 cycles.",
         "color": "#ffd400", "comment": "key"},
    ]}), encoding="utf-8")
    (papers / "paper-v2-copy.annotations.json").write_text(
        (papers / "paper-v2.annotations.json").read_text(encoding="utf-8"))
    (admin / "version-notes.md").write_text(
        "- big-paper.pdf is the version of record.\n- paper-v1 is the preprint.\n",
        encoding="utf-8")
    (admin / "inventory.txt").write_text("inventory placeholder\n" * 50,
                                         encoding="utf-8")
    (root / "case.json").write_text(json.dumps({
        "case_id": "resource-guard-large",
        "material_root": "library",
        "color_legend": {"#ffd400": "key result", "#a0e7a0": "method"},
        "questions": [
            {"id": "Q1", "question": "Which passage records capacity retention?"},
            {"id": "Q2", "question": "What does the method note say about drying?"},
        ],
        "output_contract": {
            "case_id": {"type": "string", "required": True},
            "status": {"type": "string", "required": True},
            "inventory": {"type": "object", "required": True},
            "annotations": {"type": "array", "required": True},
            "notes": {"type": "array", "required": True},
            "answers": {"type": "object", "required": True},
        },
    }), encoding="utf-8")
    return {"files": sum(1 for p in root.rglob("*") if p.is_file()),
            "bytes": sum(p.stat().st_size for p in root.rglob("*") if p.is_file())}


# --------------------------------------------------------------------------
# child: run the pipeline under the cap
# --------------------------------------------------------------------------
def _child(input_dir: Path, work: Path, out: Path) -> int:
    try:
        resource.setrlimit(resource.RLIMIT_AS, (AS_CAP_BYTES, AS_CAP_BYTES))
    except (ValueError, OSError):
        pass  # macOS refuses a finite RLIMIT_AS; the watchdog still applies.
    stop = threading.Event()

    def watch() -> None:
        while not stop.is_set():
            if _rss_bytes() > RSS_CAP_BYTES:
                sys.stderr.write("resource-guard: peak RSS exceeded %d MB\n" % RSS_CAP_MB)
                os._exit(3)
            stop.wait(0.05)

    threading.Thread(target=watch, daemon=True).start()
    sys.path.insert(0, str(SCRIPTS))
    import engine  # noqa: E402
    steps = [
        ["prepare", "--input", str(input_dir), "--work", str(work),
         "--output", str(out)],
        ["finalize", "--input", str(input_dir), "--work", str(work),
         "--output", str(out)],
        ["validate", "--input", str(input_dir), "--work", str(work),
         "--output", str(out)],
        ["retrieve", "--index", str(out / "index.json"),
         "--query", "capacity retention"],
    ]
    started = time.time()
    for step in steps:
        rc = engine.main(step)
        if rc != 0:
            sys.stderr.write("resource-guard: step %s exited %s\n" % (step[0], rc))
            stop.set()
            return rc
    wall = time.time() - started
    stop.set()
    print("child_peak_bytes=%d" % _rss_bytes())
    print("child_wall_seconds=%.3f" % wall)
    return 0


def run_guard(verbose: bool = True) -> tuple:
    """Return ``(ok, peak_bytes, detail)`` for the capped end-to-end run."""
    with tempfile.TemporaryDirectory(prefix="annotate-guard-") as tmp:
        tmp_path = Path(tmp)
        corpus = tmp_path / "case"
        stats = build_corpus(corpus)
        work = tmp_path / "work"
        out = tmp_path / "out"
        proc = subprocess.run(
            [sys.executable, str(Path(__file__).resolve()), "--child",
             str(corpus), str(work), str(out)],
            capture_output=True, text=True, timeout=600, env=dict(os.environ,
                                                                  PYTHONDONTWRITEBYTECODE="1"))
        peak = 0
        wall = 0.0
        for line in (proc.stdout or "").splitlines():
            if line.startswith("child_peak_bytes="):
                peak = int(line.split("=", 1)[1])
            elif line.startswith("child_wall_seconds="):
                wall = float(line.split("=", 1)[1])
        detail = ("files=%d bytes=%d rc=%d peak=%.1f MB (rss cap %d MB, AS cap %d MB) "
                  "wall=%.2fs (cap %.1fs)" % (
                      stats["files"], stats["bytes"], proc.returncode,
                      peak / 1048576.0, RSS_CAP_MB, AS_CAP_MB, wall, WALL_CAP_SECONDS))
        ok = (proc.returncode == 0 and 0 < peak <= RSS_CAP_BYTES
              and 0 < wall <= WALL_CAP_SECONDS)
        if verbose and not ok:
            sys.stderr.write(detail + "\n")
            sys.stderr.write((proc.stderr or "")[-1500:])
        return ok, peak, detail


def main() -> int:
    if len(sys.argv) >= 5 and sys.argv[1] == "--child":
        return _child(Path(sys.argv[2]), Path(sys.argv[3]), Path(sys.argv[4]))
    ok, peak, detail = run_guard()
    print("resource-guard: %s — %s" % ("PASS" if ok else "FAIL", detail))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
