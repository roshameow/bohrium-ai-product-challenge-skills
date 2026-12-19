#!/usr/bin/env python3
"""Resource guard: run the shipped chain on ~3× the largest shipped example
(advisory, exit 0 — it reports numbers and PASS/FAIL, it never blocks a case).

    python3 /skills/weekly-skill/scripts/resource_guard.py
    python3 scripts/resource_guard.py --json --multiple 3

Limits come from `resources/coverage-policy.json`:
`resource_guard_input_multiple = 3`, `resource_guard_max_total_seconds = 60`,
`resource_guard_max_single_seconds = 10`, `resource_guard_max_child_rss_mib = 512`.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import resource
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
PY = sys.executable
CASES = ["EX01", "EX02", "EX03"]
DEFAULTS = {"resource_guard_input_multiple": 3, "resource_guard_max_total_seconds": 60,
            "resource_guard_max_single_seconds": 10, "resource_guard_max_child_rss_mib": 512}


def policy_limits() -> dict:
    try:
        policy = json.loads((ROOT / "resources" / "coverage-policy.json").read_text(encoding="utf-8"))
        thresholds = policy.get("thresholds", {})
        return {key: thresholds.get(key, value) for key, value in DEFAULTS.items()}
    except Exception:                                     # noqa: BLE001
        return dict(DEFAULTS)


def peak_rss_mib() -> float:
    value = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    return round(value / (1024 * 1024) if value > 2_000_000 else value / 1024, 2)


def biggest_case() -> tuple:
    best, best_size = None, -1
    for case in CASES:
        path = ROOT / "examples" / "example-case" / case / "input.json"
        size = sum(p.stat().st_size for p in (ROOT / "examples" / "example-case" / case).rglob("*")
                   if p.is_file())
        if size > best_size:
            best, best_size = case, size
    return best, best_size


def scaled_case(multiple: int) -> dict:
    """Scale the largest shipped example's raw materials by `multiple`."""
    case_name, size = biggest_case()
    case = json.loads((ROOT / "examples" / "example-case" / case_name / "input.json")
                      .read_text(encoding="utf-8"))
    known_set = (ROOT / "examples" / "example-case" / case_name / "materials" / "known-set.md")
    lines = [line for line in known_set.read_text(encoding="utf-8").splitlines()
             if line.strip().startswith("- [")]
    records = []
    import re as _re
    for repeat in range(multiple):
        for index, line in enumerate(lines, start=1):
            match = _re.match(r"-\s*\[([^\]]+)\]", line)
            if not match:
                continue
            scaled = line.replace(f"[{match.group(1)}]", f"[S{repeat + 1}-{index:02d}]", 1)
            scaled = _re.sub(r"(doi:[^\s;|]+)", lambda m, r=repeat: f"{m.group(1)}-{r + 1}", scaled)
            records.append(scaled)
    log_path = ROOT / "examples" / "example-case" / case_name / "materials" / "search-log.json"
    log = json.loads(log_path.read_text(encoding="utf-8"))
    queries = []
    for repeat in range(multiple):
        for index, query in enumerate(log.get("queries", []), start=1):
            clone = json.loads(json.dumps(query))
            clone["query_id"] = f"{query.get('query_id', 'Q')}-{repeat + 1}"
            for h_index, hit in enumerate(clone.get("hits", []), start=1):
                hit["hit_id"] = f"{clone['query_id']}-H{h_index}"
                if isinstance(hit.get("identifiers"), dict) and hit["identifiers"].get("doi"):
                    hit["identifiers"]["doi"] = f"{hit['identifiers']['doi']}-{repeat + 1}"
            queries.append(clone)
    produce = [line + "\n" for line in records]
    return {
        "case": {
            "case_id": "GUARD", "research_question": case.get("research_question"),
            "query_date": case.get("query_date"),
            "materials": ["materials/known-set.md", "materials/search-log.json"],
            "search_scope": case.get("search_scope"), "unexecuted_queries": [],
            "reference_sources": [{"name": f"scaled {case_name} known set", "kind": "systematic_review",
                                   "locator": "materials/known-set.md",
                                   "inclusion_reason": "resource guard fixture"}],
            "output_contract": case.get("output_contract"),
        },
        "known_set": "".join(produce),
        "search_log": {"queries": queries},
        "case_name": case_name, "records": len(records), "queries": len(queries),
        "hits": sum(len(q.get("hits", [])) for q in queries),
        "source_bytes": size,
    }


def run(argv, timeout=120):
    import os
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    started = time.perf_counter()
    proc = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, env=env)
    return proc, round(time.perf_counter() - started, 3)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Resource guard (advisory, exit 0).")
    parser.add_argument("--multiple", type=int, default=None)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)
    limits = policy_limits()
    multiple = args.multiple or int(limits["resource_guard_input_multiple"])
    fixture = scaled_case(multiple)
    started = time.perf_counter()
    results = []
    problems = []
    with tempfile.TemporaryDirectory() as td:
        tmp = pathlib.Path(td)
        (tmp / "materials").mkdir(parents=True, exist_ok=True)
        (tmp / "materials" / "known-set.md").write_text(fixture["known_set"], encoding="utf-8")
        (tmp / "materials" / "search-log.json").write_text(
            json.dumps(fixture["search_log"], ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        case_path = tmp / "input.json"
        case_path.write_text(json.dumps(fixture["case"], ensure_ascii=False, indent=2) + "\n",
                             encoding="utf-8")
        ledger_path = tmp / "ledger.json"
        result_path = tmp / "result.json"
        steps = [
            ("coverage_ledger", [PY, "-B", str(ROOT / "scripts" / "coverage_ledger.py"),
                                 "--case", str(case_path), "--out", str(ledger_path),
                                 "--result", str(result_path), "--json-only"]),
            ("result_check", [PY, "-B", str(ROOT / "scripts" / "result_check.py"),
                              "--result", str(result_path), "--ledger", str(ledger_path),
                              "--case", str(case_path), "--report", str(tmp / "readback.json"),
                              "--json-only"]),
            ("evidence_check", [PY, "-B", str(ROOT / "scripts" / "evidence_check.py"),
                                "--case", str(case_path), "--ledger", str(ledger_path),
                                "--report", str(tmp / "evidence.json"), "--json-only"]),
            ("query_plan", [PY, "-B", str(ROOT / "scripts" / "query_plan.py"),
                            "--case", str(case_path), "--out", str(tmp / "plan.json"), "--json-only"]),
        ]
        for label, argv_step in steps:
            try:
                proc, seconds = run(argv_step)
            except subprocess.TimeoutExpired:
                results.append({"step": label, "seconds": None, "exit_code": None,
                                "status": "timeout"})
                problems.append(f"{label} exceeded the {limits['resource_guard_max_single_seconds']}s step limit")
                continue
            status = "ok" if proc.returncode == 0 else "error"
            if proc.returncode != 0:
                problems.append(f"{label} exit {proc.returncode}: {proc.stderr.strip()[-160:]}")
            if seconds > float(limits["resource_guard_max_single_seconds"]):
                problems.append(f"{label} took {seconds}s > "
                                f"{limits['resource_guard_max_single_seconds']}s")
            results.append({"step": label, "seconds": seconds, "exit_code": proc.returncode,
                            "status": status})
        ledger = {}
        if ledger_path.is_file():
            ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
    total_seconds = round(time.perf_counter() - started, 3)
    rss = peak_rss_mib()
    if total_seconds > float(limits["resource_guard_max_total_seconds"]):
        problems.append(f"total {total_seconds}s > {limits['resource_guard_max_total_seconds']}s")
    if rss > float(limits["resource_guard_max_child_rss_mib"]):
        problems.append(f"peak child RSS {rss} MiB > {limits['resource_guard_max_child_rss_mib']} MiB")
    payload = {
        "schema": "search-coverage-resource-guard/v1",
        "input_multiple": multiple,
        "base_case": fixture["case_name"],
        "fixture": {"records": fixture["records"], "queries": fixture["queries"],
                    "hits": fixture["hits"], "source_bytes": fixture["source_bytes"]},
        "steps": results,
        "totals": {"seconds": total_seconds, "peak_child_rss_mib": rss},
        "limits": limits,
        "verdict": "PASS" if not problems else "FAIL",
        "problems": problems,
        "ledger_summary": {"denominator": (ledger.get("coverage_after_supplementary") or
                                          ledger.get("coverage") or {}).get("denominator"),
                           "coverage": (ledger.get("coverage_after_supplementary") or
                                        ledger.get("coverage") or {}).get("coverage"),
                           "grade": (ledger.get("grade") or {}).get("grade")},
        "note_zh": ("FAIL 只是资源诊断（超时或超内存），不是拒答；平台限时为 900 s/案例，"
                    "本守卫的限额是随包脚本自身的安全线。"),
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    elif not args.quiet:
        print(f"{payload['verdict']}  ×{multiple} 输入({fixture['records']} 条记录 / "
              f"{fixture['queries']} 条查询 / {fixture['hits']} 条命中)  "
              f"{total_seconds}s / 峰 {rss} MiB")
        for step in results:
            print(f"  {step['step']}: {step['seconds']}s exit={step['exit_code']}")
        for problem in problems:
            print(f"  FAIL {problem}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
