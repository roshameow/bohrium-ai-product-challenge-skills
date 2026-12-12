#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Resource-guard test: the whole tracker pipeline under a hard ceiling.

The Harbor verifier runs a Skill in a memory-limited process, so this test
builds a realistic 10-file corpus (a multi-MB Crossref response, a large CSV,
a large JSON export, plus small notes and single rows), then runs the real
pipeline ``run -> validate -> replay`` on it and fails unless every step
completes inside the deadline while the process peak RSS stays under the cap.

Memory enforcement works on Linux and macOS:

* on Linux the child additionally sets ``RLIMIT_AS`` to the cap (a real kernel
  limit); and
* on every platform a watchdog thread inside the child watches the process peak
  RSS (``ru_maxrss``) and aborts if the cap is crossed.

The child is this same file re-executed with ``--child`` so no extra module is
needed and the test can never hang: the parent enforces a hard ``timeout`` and
the child's watchdog aborts a runaway run.

Run directly::

    python3 tests/resource_guard.py
    LUT_GUARD_MB=128 LUT_GUARD_TIMEOUT=180 python3 tests/resource_guard.py
"""
from __future__ import annotations

import json
import os
import resource
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
PKG = HERE.parent
SCRIPTS = PKG / "scripts"
CAP_MB = int(os.environ.get("LUT_GUARD_MB", "150"))
CAP_BYTES = CAP_MB * 1024 * 1024
DEADLINE_S = int(os.environ.get("LUT_GUARD_TIMEOUT", "180"))
CORPUS_FILES = 10
RUN_AT = "2026-06-01T00:00:00Z"


def _rss_bytes() -> int:
    value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return value if sys.platform == "darwin" else value * 1024


# --------------------------------------------------------------------------
# corpus (generated at run time so no large file is shipped)
# --------------------------------------------------------------------------
def build_corpus(root: Path) -> dict:
    src = root
    src.mkdir(parents=True, exist_ok=True)
    case = {
        "_synthetic": True,
        "case_id": "resource-guard-corpus",
        "subscription": {
            "topic": "resource guard synthetic corpus",
            "requested_sources": ["crossref", "europe_pmc", "arxiv"],
            "windows": [
                {"start": "2026-05-01T00:00:00Z", "end": "2026-05-08T00:00:00Z"},
                {"start": "2026-05-08T00:00:00Z", "end": "2026-05-15T00:00:00Z"},
            ],
        },
        "output_contract": {"fields": {"case_id": "string", "status": "string",
                                       "changes": "array"},
                            "required": ["case_id", "status", "changes"]},
    }
    (src / "case.json").write_text(json.dumps(case, indent=2), encoding="utf-8")

    items = []
    for i in range(300):
        items.append({
            "DOI": "10.5555/guard.%d" % i,
            "title": ["Synthetic guard record %d on graph catalysis" % i],
            "author": [{"family": "Smith", "given": "A."}],
            "published-online": {"date-parts": [[2026, 5, 2]]},
            "container-title": ["Synthetic Guard Journal"],
            "type": "journal-article",
            "indexed_at": "2026-05-02T0%d:00:00Z" % (i % 10),
        })
    (src / "big_crossref.json").write_text(json.dumps({
        "source": "crossref", "status": "ok",
        "window_start": "2026-05-01T00:00:00Z",
        "window_end": "2026-05-08T00:00:00Z",
        "message": {"total-results": len(items), "items": items},
    }, ensure_ascii=False), encoding="utf-8")

    with open(src / "large_import.csv", "w", encoding="utf-8") as handle:
        handle.write("doi,title,year,author,indexed_at\n")
        for i in range(120):
            handle.write("10.5555/csv.%d,Synthetic csv row %d,2026,Alice Smith,"
                         "2026-05-09T00:00:00Z\n" % (i, i))

    big = [{"doi": "10.5555/export.%d" % i, "title": "Synthetic export %d" % i,
            "year": 2026, "author": "Bob Li", "indexed_at": "2026-05-09T01:00:00Z"}
           for i in range(200)]
    (src / "library_export.json").write_text(json.dumps(big), encoding="utf-8")

    (src / "preprint.json").write_text(json.dumps([{
        "arxiv": "arXiv:2605.00001v1", "title": "Synthetic guard preprint",
        "authors": [{"family": "Gallo", "given": "S."}],
        "published_at": "2026-05-04T00:00:00Z",
        "indexed_at": "2026-05-04T06:00:00Z", "type": "preprint"}]), encoding="utf-8")
    (src / "europepmc.json").write_text(json.dumps({
        "source": "europe_pmc", "status": "ok",
        "resultList": {"result": [{
            "id": "MED-1", "pmid": "99990001",
            "title": "Synthetic Europe PMC guard record",
            "firstPublicationDate": "2026-05-10",
            "firstIndexDate": "2026-05-10",
            "journalTitle": "Synthetic Guard Journal"}]}}), encoding="utf-8")
    (src / "publisher_response.json").write_text(json.dumps({
        "source": "publisher", "status": "ok",
        "window_start": "2026-05-08T00:00:00Z",
        "window_end": "2026-05-15T00:00:00Z",
        "records": [{"doi": "10.5555/pub.1", "title": "Synthetic publisher row",
                     "published_at": "2026-05-11T00:00:00Z",
                     "indexed_at": "2026-05-11T00:00:00Z"}]}), encoding="utf-8")
    (src / "retry_batch.json").write_text(json.dumps({
        "source": "crossref", "status": "ok",
        "window_start": "2026-05-08T00:00:00Z",
        "window_end": "2026-05-15T00:00:00Z",
        "retry_of": {"start": "2026-05-01T00:00:00Z",
                     "end": "2026-05-08T00:00:00Z"},
        "records": [{"doi": "10.5555/retry.1", "title": "Synthetic retried row",
                     "indexed_at": "2026-05-03T00:00:00Z"}]}), encoding="utf-8")
    (src / "methods_note.md").write_text(
        "# Methods note\nAlias: GC-methods. Project Catalyst.\n", encoding="utf-8")
    (src / "manuscript_excerpt.txt").write_text(
        "Graph catalysis study excerpt. " * 20000, encoding="utf-8")

    files = [p for p in src.rglob("*") if p.is_file()]
    assert len(files) == CORPUS_FILES, (len(files), sorted(p.name for p in files))
    return {"files": len(files), "bytes": sum(p.stat().st_size for p in files)}


# --------------------------------------------------------------------------
# child: run the pipeline under the cap
# --------------------------------------------------------------------------
def _child(src: Path, work: Path, out: Path) -> int:
    if sys.platform.startswith("linux"):
        try:
            resource.setrlimit(resource.RLIMIT_AS, (CAP_BYTES, CAP_BYTES))
        except (ValueError, OSError):
            pass
    stop = threading.Event()

    def watch() -> None:
        while not stop.is_set():
            if _rss_bytes() > CAP_BYTES:
                sys.stderr.write("resource-guard: peak RSS exceeded %d MB\n" % CAP_MB)
                os._exit(3)
            stop.wait(0.05)

    threading.Thread(target=watch, daemon=True).start()
    sys.path.insert(0, str(SCRIPTS))
    import tracker  # noqa: E402

    steps = [
        ["run", "--input-dir", str(src), "--work-dir", str(work),
         "--out-dir", str(out), "--run-at", RUN_AT],
        ["validate", "--result", str(out / "result.json"), "--input-dir", str(src)],
        ["replay", "--out-dir", str(out)],
    ]
    for step in steps:
        rc = tracker.main(step)
        if rc not in (0, 2):
            sys.stderr.write("resource-guard: step %s exited %s\n" % (step[0], rc))
            stop.set()
            return 1
    stop.set()
    print("child_peak_bytes=%d" % _rss_bytes())
    return 0


def run_guard(verbose: bool = True) -> tuple:
    """Return ``(ok, peak_bytes, seconds, detail)`` for the capped run."""
    with tempfile.TemporaryDirectory(prefix="lut-guard-") as tmp:
        tmp_path = Path(tmp)
        src = tmp_path / "case"
        stats = build_corpus(src)
        work = tmp_path / "work"
        out = tmp_path / "output"
        work.mkdir(parents=True, exist_ok=True)
        started = time.monotonic()
        try:
            proc = subprocess.run(
                [sys.executable, "-B", str(Path(__file__).resolve()), "--child",
                 str(src), str(work), str(out)],
                capture_output=True, text=True, timeout=DEADLINE_S,
                env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
        except subprocess.TimeoutExpired:
            return False, 0, time.monotonic() - started, \
                "exceeded %d s deadline" % DEADLINE_S
        seconds = time.monotonic() - started
        peak = 0
        for line in (proc.stdout or "").splitlines():
            if line.startswith("child_peak_bytes="):
                peak = int(line.split("=", 1)[1])
        detail = "files=%d bytes=%d rc=%d peak=%.1f MB (cap %d MB) %.1fs" % (
            stats["files"], stats["bytes"], proc.returncode, peak / 1048576.0,
            CAP_MB, seconds)
        ok = proc.returncode == 0 and 0 < peak <= CAP_BYTES and seconds < DEADLINE_S
        if verbose and not ok:
            sys.stderr.write(detail + "\n")
            sys.stderr.write((proc.stderr or "")[-1500:] + "\n")
            sys.stderr.write((proc.stdout or "")[-500:] + "\n")
        return ok, peak, seconds, detail


def main() -> int:
    if len(sys.argv) >= 5 and sys.argv[1] == "--child":
        return _child(Path(sys.argv[2]), Path(sys.argv[3]), Path(sys.argv[4]))
    ok, _peak, _seconds, detail = run_guard()
    print("resource-guard: %s — %s" % ("PASS" if ok else "FAIL", detail))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
