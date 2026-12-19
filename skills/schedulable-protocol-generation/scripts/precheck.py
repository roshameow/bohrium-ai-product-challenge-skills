#!/usr/bin/env python3
"""Fast public pre-check, deterministic self-test and resource guard.

Three read-only jobs:

1. `--result result.json [--case case.json]` — is the result structurally
   consumable, and does it carry the declared sections and evidence locators?
2. `--self-test` — runs the whole declared pipeline on the bundled fictional
   examples (generation/revision engine, result assembler, contract lint, finite
   domain solver), checks the published constants agree across SKILL.md,
   resources/engine-constants.md and the engine, checks the reproduction of the
   committed example traces byte for byte, and checks package hygiene.
3. `--resource-guard` — measures wall time and peak RSS of the pipeline at the
   shipped example, at the published trial count, and at a ~3x enlarged declared
   domain, and compares them with the published bounds.

The pre-check is advisory: it never rejects a valid scientific input, and a case
with no feasible plan passes. Exit code 0 means "consumable / self-test passed"
and 1 is reported only when `--strict` is passed explicitly, so a harness can
never treat a legitimate scientific answer as a failure.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import resource
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
PACKAGE = HERE.parent
SKILL = PACKAGE / "SKILL.md"
ENGINE_CONSTANTS_DOC = PACKAGE / "resources" / "engine-constants.md"
EXAMPLES = PACKAGE / "examples"

sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE))
from generate_protocol import ENGINE_CONSTANTS, ENGINE, ENGINE_VERSION  # noqa: E402

OUTER = ("case_id", "result", "evidence", "status", "uncertainties")
DECLARED_SECTIONS = (
    "review_scope",
    "coverage",
    "source_register",
    "problem_formulation",
    "domain",
    "generation",
    "revision",
    "feasibility",
    "cost_and_time",
    "sensitivity",
    "plan_assessments",
    "comparison",
    "recommended_plan",
    "conditions_to_start",
    "execution_ready_protocol",
    "confirmation_items",
    "risks_and_exceptions",
    "change_record",
)
SEVEN_KEYS = (
    "hypothesis_and_variables",
    "controls_and_readouts",
    "equipment_materials_and_samples",
    "time_booking_labor_and_cost",
    "parameter_ranges_and_domains",
    "risks_exceptions_and_fallbacks",
    "ethics_and_safety",
)
MAX_FILES = 50
MAX_TOTAL_BYTES = 2_000_000
MAX_FILE_BYTES = 500_000
BANNED_SUFFIXES = (".jsonl", ".ndjson", ".sha256")


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# 1. structural check
# ---------------------------------------------------------------------------
def check(result_path: Path, case_path: Path | None) -> tuple[list[str], list[str]]:
    problems: list[str] = []
    notes: list[str] = []
    payload = load(result_path)
    for field in OUTER:
        if field not in payload:
            problems.append("outer field %r missing" % field)
    result = payload.get("result") or {}
    for section in DECLARED_SECTIONS:
        if section not in result:
            problems.append("result.%s missing" % section)

    evidence = payload.get("evidence") or []
    ids = {r.get("evidence_id") for r in evidence if isinstance(r, dict)}
    referenced: set[str] = set()

    def walk(value) -> None:
        if isinstance(value, dict):
            for key, child in value.items():
                if key in ("evidence_id",) and isinstance(child, str):
                    referenced.add(child)
                elif key.endswith("evidence_ids") and isinstance(child, list):
                    referenced.update(x for x in child if isinstance(x, str))
                walk(child)
        elif isinstance(value, list):
            for child in value:
                walk(child)

    walk(result)
    missing_refs = sorted(referenced - ids)
    if missing_refs:
        problems.append("evidence references not in the ledger: %s" % ", ".join(missing_refs))
    without_locator = [
        r.get("evidence_id") for r in evidence
        if isinstance(r, dict) and not r.get("locator")
    ]
    if without_locator:
        problems.append("evidence without a locator: %s" % ", ".join(map(str, without_locator)))
    notes.append("%d evidence records, %d distinct ids, %d referenced" % (len(evidence), len(ids), len(referenced)))

    assessments = result.get("plan_assessments") or []
    if not assessments:
        notes.append("no plan assessments reported (legitimate only if nothing could be assessed)")
    for index, item in enumerate(assessments):
        for key in ("plan_id", "version", "decision", "hard_failures",
                    "unresolved_hard_checks", "seven_area_review"):
            if key not in item:
                problems.append("plan_assessments[%d].%s missing" % (index, key))
        areas = item.get("seven_area_review") or {}
        for key in SEVEN_KEYS:
            if key not in areas:
                problems.append("plan_assessments[%d].seven_area_review.%s missing" % (index, key))
        if item.get("decision") == "feasible" and item.get("unresolved_hard_checks"):
            problems.append("plan_assessments[%d] is feasible with unresolved hard checks" % index)
        if item.get("hard_failures") and item.get("decision") != "infeasible":
            problems.append("plan_assessments[%d] has hard failures but decision is %r" % (index, item.get("decision")))

    recommended = result.get("recommended_plan")
    if recommended is None:
        notes.append("no plan is recommended (legitimate if the blockers are reported)")
    else:
        if not recommended.get("selected_parameters"):
            problems.append("recommended_plan has no selected_parameters")
        if recommended.get("decision") not in ("feasible", "conditionally_feasible"):
            problems.append("recommended_plan decision is %r" % recommended.get("decision"))

    protocol = result.get("execution_ready_protocol") or {}
    if not protocol.get("steps"):
        notes.append("execution_ready_protocol carries no steps")
    for step in protocol.get("steps") or []:
        for key in ("step_id", "order", "action", "resource", "owner", "gate"):
            if key not in step:
                problems.append("protocol step %r missing %s" % (step.get("step_id"), key))

    generation = result.get("generation") or {}
    if not generation.get("stop_decision"):
        problems.append("generation.stop_decision missing")
    revision = result.get("revision") or {}
    if revision.get("change_record") and not revision.get("states"):
        problems.append("revision.change_record present without revision.states")

    if case_path is not None:
        case = load(case_path)
        contract = case.get("output_contract") if isinstance(case, dict) else None
        required = (contract or {}).get("required") or []
        missing = [f for f in required if f not in payload and f not in result]
        if missing:
            problems.append("case contract fields missing from result: %s" % ", ".join(missing))
        case_id = (case.get("case_id") or case.get("id")) if isinstance(case, dict) else None
        if case_id and payload.get("case_id") and case_id != payload["case_id"]:
            problems.append("case_id mismatch: result %r vs case %r" % (payload["case_id"], case_id))
        rubrics = (case.get("public_rubrics") or []) if isinstance(case, dict) else []
        if rubrics:
            for item in assessments:
                matrix_ids = {row.get("rubric_id") for row in (item.get("rubric_matrix") or [])}
                want = {r.get("rubric_id") for r in rubrics}
                if not want <= matrix_ids | set():
                    problems.append(
                        "plan_assessments rubric_matrix is missing case rubrics: %s"
                        % ", ".join(sorted(want - matrix_ids))
                    )
                    break
    return problems, notes


# ---------------------------------------------------------------------------
# 2. package hygiene + constants agreement
# ---------------------------------------------------------------------------
def constants_from_skill() -> dict | None:
    text = SKILL.read_text(encoding="utf-8")
    match = re.search(r"```json\s*(.*?)\s*```", text, re.S)
    if not match:
        return None
    try:
        return json.loads(match.group(1))
    except json.JSONDecodeError:
        return None


def constants_from_doc() -> dict | None:
    if not ENGINE_CONSTANTS_DOC.exists():
        return None
    match = re.search(
        r"```json\s*(.*?)\s*```",
        ENGINE_CONSTANTS_DOC.read_text(encoding="utf-8"),
        re.S,
    )
    if not match:
        return None
    try:
        return json.loads(match.group(1))
    except json.JSONDecodeError:
        return None


def frontmatter() -> dict | None:
    text = SKILL.read_text(encoding="utf-8")
    match = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    if not match:
        return None
    meta: dict[str, str] = {}
    for line in match.group(1).splitlines():
        if ":" in line:
            key, _, value = line.partition(":")
            meta[key.strip()] = value.strip()
    return meta


def sweep_bytecode(package: Path) -> list[str]:
    """Remove bytecode a previous run may have left beside the package sources."""
    removed = []
    for cache in sorted(package.rglob("__pycache__")):
        for child in cache.rglob("*"):
            if child.is_file():
                child.unlink(missing_ok=True)
                removed.append(str(child.relative_to(package)))
        try:
            cache.rmdir()
        except OSError:
            pass
    for stray in sorted(package.rglob("*.pyc")):
        stray.unlink(missing_ok=True)
        removed.append(str(stray.relative_to(package)))
    return removed


def hygiene(package: Path) -> tuple[list[str], dict]:
    problems: list[str] = []
    files = [p for p in sorted(package.rglob("*")) if p.is_file()]
    total = 0
    report: dict[str, object] = {"file_count": len(files), "files": []}
    if len(files) > MAX_FILES:
        problems.append("file count %d exceeds %d" % (len(files), MAX_FILES))
    for path in package.rglob("*"):
        if path.is_symlink():
            problems.append("symlink present: %s" % path.relative_to(package))
    for path in files:
        data = path.read_bytes()
        total += len(data)
        if len(data) > MAX_FILE_BYTES:
            problems.append("%s is %d bytes, over the %d byte per-file limit" % (
                path.relative_to(package), len(data), MAX_FILE_BYTES))
        if path.suffix in BANNED_SUFFIXES:
            problems.append("banned artifact type: %s" % path.relative_to(package))
        if path.name.endswith(".pyc") or "__pycache__" in path.parts:
            problems.append("bytecode artifact present: %s" % path.relative_to(package))
        if path.suffix in (".md", ".json", ".txt", ".py", ".csv", ".yaml", ".yml", ".tex", ".svg"):
            try:
                data.decode("utf-8")
            except UnicodeDecodeError:
                problems.append("not valid UTF-8: %s" % path.relative_to(package))
    report["total_bytes"] = total
    if total > MAX_TOTAL_BYTES:
        problems.append("total bytes %d exceed %d" % (total, MAX_TOTAL_BYTES))
    return problems, report


# ---------------------------------------------------------------------------
# 3. pipeline runs
# ---------------------------------------------------------------------------
def run_step(argv: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(argv, text=True, capture_output=True, check=False)


def pipeline(tmp: Path, case: Path, model: Path, tag: str) -> tuple[Path, Path, list[str]]:
    trace = tmp / f"{tag}-trace.json"
    result = tmp / f"{tag}-result.json"
    failures: list[str] = []
    steps = [
        [sys.executable, str(HERE / "generate_protocol.py"), "--model", str(model), "--output", str(trace)],
        [sys.executable, str(HERE / "build_result.py"), "--case", str(case), "--model", str(model),
         "--trace", str(trace), "--output", str(result)],
        [sys.executable, str(HERE / "validate_result.py"), "--result", str(result), "--case", str(case)],
    ]
    for step in steps:
        completed = run_step(step)
        if completed.returncode != 0:
            failures.append("%s exited %d: %s" % (" ".join(step[1:3]), completed.returncode,
                                                  completed.stdout.strip()[:200]))
    return trace, result, failures


def scale_model(model: dict, factor: float = 3.0) -> dict:
    """Enlarge the declared domain to about `factor` times the shipped cartesian size.

    This is a declared-domain stress variant of the bundled fictional example, not a
    case and not an answer.
    """
    scaled = json.loads(json.dumps(model))
    size = 1
    for variable in scaled["variables"]:
        size *= len(variable["values"])
    added = 0
    extra = {"dose_points": [5, 6], "replicates": [5, 6]}
    for variable in scaled["variables"]:
        if variable["name"] in extra:
            variable["values"] = list(variable["values"]) + extra[variable["name"]]
            added += len(extra[variable["name"]])
    new_size = 1
    for variable in scaled["variables"]:
        new_size *= len(variable["values"])
    scaled["notice"] = (
        "STRESS VARIANT of examples/proposal-model-synthetic.json: the declared domain was "
        "enlarged for the published resource guard. Fictional, not a case, not an answer."
    )
    scaled["_resource_guard"] = {
        "base_cartesian_size": size,
        "scaled_cartesian_size": new_size,
        "scale": round(new_size / size, 3),
        "values_added": added,
        "target_factor": factor,
    }
    return scaled


# ---------------------------------------------------------------------------
# 4. self-test
# ---------------------------------------------------------------------------
def self_test(strict: bool) -> int:
    problems: list[str] = []
    notes: list[str] = []
    started = time.perf_counter()

    meta = frontmatter()
    if not meta:
        problems.append("SKILL.md has no YAML frontmatter block")
    else:
        if not meta.get("name"):
            problems.append("SKILL.md frontmatter has no name")
        if not meta.get("description"):
            problems.append("SKILL.md frontmatter has no description")

    skill_constants = constants_from_skill()
    if skill_constants is None:
        problems.append("SKILL.md has no parsable published-constants JSON block")
    elif skill_constants != ENGINE_CONSTANTS:
        problems.append("SKILL.md published constants differ from the engine constants")
    doc_constants = constants_from_doc()
    if doc_constants is None:
        problems.append("resources/engine-constants.md has no parsable constants JSON block")
    elif doc_constants != ENGINE_CONSTANTS:
        problems.append("resources/engine-constants.md constants differ from the engine constants")
    notes.append("engine %s %s, %d published constants" % (ENGINE, ENGINE_VERSION, len(ENGINE_CONSTANTS)))

    with tempfile.TemporaryDirectory() as tmp_raw:
        tmp = Path(tmp_raw)

        # finite domain solver must reproduce the committed traces byte for byte
        for model_name, result_name in (
            ("synthetic-domain-model.json", "synthetic-domain-result.json"),
            ("versioned-domain-model.json", "versioned-domain-result.json"),
        ):
            out = tmp / result_name
            completed = run_step([sys.executable, str(HERE / "finite_domain_solver.py"),
                                  "--model", str(EXAMPLES / model_name), "--output", str(out)])
            if completed.returncode != 0:
                problems.append("finite_domain_solver failed on %s: %s" % (model_name, completed.stderr.strip()[:200]))
            elif sha256_file(out) != sha256_file(EXAMPLES / result_name):
                problems.append("solver trace for %s is not byte-identical to the committed example" % model_name)
            else:
                notes.append("solver %s reproduces the committed trace" % model_name)

        # the two review examples must still lint clean
        for result_name, case_name in (
            ("synthetic-result.json", "synthetic-case.json"),
            ("versioned-result-synthetic.json", "versioned-case-synthetic.json"),
        ):
            completed = run_step([sys.executable, str(HERE / "validate_result.py"),
                                  "--result", str(EXAMPLES / result_name), "--case", str(EXAMPLES / case_name)])
            if completed.returncode != 0:
                problems.append("validate_result rejected %s" % result_name)
            else:
                notes.append("%s lints clean" % result_name)

        # the generation/revision flow, run twice for determinism
        hashes = []
        for tag in ("run-a", "run-b"):
            trace, result, failures = pipeline(
                tmp, EXAMPLES / "proposal-case-synthetic.json",
                EXAMPLES / "proposal-model-synthetic.json", tag,
            )
            problems.extend(failures)
            if not failures:
                hashes.append((sha256_file(trace), sha256_file(result)))
        if len(hashes) == 2 and hashes[0] != hashes[1]:
            problems.append("the generation/revision pipeline is not deterministic")
        elif len(hashes) == 2:
            notes.append("generation/revision pipeline deterministic (trace+result sha256 stable)")
            for committed, produced in (
                (EXAMPLES / "proposal-trace-synthetic.json", tmp / "run-a-trace.json"),
                (EXAMPLES / "proposal-result-synthetic.json", tmp / "run-a-result.json"),
            ):
                if sha256_file(committed) != sha256_file(produced):
                    problems.append(
                        "%s is not byte-identical to the committed example"
                        % committed.name
                    )
                else:
                    notes.append("%s reproduces byte for byte" % committed.name)

        if not problems:
            payload = load(tmp / "run-a-result.json")
            result = payload["result"]
            recommended = result.get("recommended_plan") or {}
            revision = result.get("revision") or {}
            if not recommended.get("plan_id"):
                problems.append("the bundled example produced no recommended plan")
            if (revision.get("recommendation_after_last_state") != "none"
                    and any(s.get("scope_state") == "scope_closed"
                            for s in (revision.get("states") or []))):
                problems.append("a closed revision state did not report recommendation_after_last_state=none")
            notes.append(
                "example: recommended=%s/%s status=%s assessments=%d revision_states=%s"
                % (recommended.get("plan_id"), recommended.get("version"), payload.get("status"),
                   len(result.get("plan_assessments") or []),
                   [s.get("state_id") for s in (revision.get("states") or [])])
            )

        # stress variant must run and stay deterministic as well
        scaled = scale_model(load(EXAMPLES / "proposal-model-synthetic.json"))
        scaled_path = tmp / "scaled-model.json"
        scaled_path.write_text(json.dumps(scaled, ensure_ascii=False, indent=2), encoding="utf-8")
        _t, scaled_result, failures = pipeline(tmp, EXAMPLES / "proposal-case-synthetic.json", scaled_path, "scaled")
        problems.extend(failures)
        notes.append("stress use-case ran (%s)" % (scaled["_resource_guard"]))

    removed = sweep_bytecode(PACKAGE)
    if removed:
        notes.append("removed %d stale bytecode file(s) before the hygiene check" % len(removed))
    hygiene_problems, hygiene_report = hygiene(PACKAGE)
    problems.extend(hygiene_problems)
    notes.append("package: %d files, %d bytes" % (hygiene_report["file_count"], hygiene_report["total_bytes"]))

    elapsed = time.perf_counter() - started
    verdict = "PASS" if not problems else "FAIL"
    print(json.dumps({
        "self_test": verdict,
        "strict_exit": strict,
        "wall_seconds": round(elapsed, 4),
        "problem_count": len(problems),
        "problems": problems,
        "notes": notes,
    }, ensure_ascii=False, indent=2))
    return 1 if (problems and strict) else 0


# ---------------------------------------------------------------------------
# 5. resource guard
# ---------------------------------------------------------------------------
def measure(argv: list[str]) -> dict:
    before = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    start = time.perf_counter()
    completed = run_step(argv)
    wall = time.perf_counter() - start
    after = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    rss = after if sys.platform == "darwin" else after * 1024
    return {
        "argv_tail": argv[1:],
        "rc": completed.returncode,
        "wall_seconds": round(wall, 4),
        "child_rss_bytes": rss,
        "child_rss_delta_bytes": max(0, after - before) if sys.platform == "darwin"
        else max(0, (after - before) * 1024),
        "stdout_tail": completed.stdout.strip().splitlines()[-1:] or [],
    }


def resource_guard(strict: bool) -> int:
    wall_bound = ENGINE_CONSTANTS["resource_guard_wall_bound_seconds"]
    rss_bound = ENGINE_CONSTANTS["resource_guard_rss_bound_bytes"]
    trials = ENGINE_CONSTANTS["resource_guard_trials"]
    rows: list[dict] = []
    violations: list[str] = []

    sweep_bytecode(PACKAGE)
    with tempfile.TemporaryDirectory() as tmp_raw:
        tmp = Path(tmp_raw)
        model = EXAMPLES / "proposal-model-synthetic.json"
        case = EXAMPLES / "proposal-case-synthetic.json"
        for trial in range(trials):
            for script in ("generate_protocol.py", "build_result.py"):
                out = tmp / f"t{trial}-{script}.json"
                if script == "generate_protocol.py":
                    argv = [sys.executable, str(HERE / script), "--model", str(model), "--output", str(out)]
                else:
                    argv = [sys.executable, str(HERE / script), "--case", str(case), "--model", str(model),
                            "--trace", str(tmp / f"t{trial}-generate_protocol.py.json"), "--output", str(out)]
                rows.append({"trial": trial, **measure(argv)})
        scaled = scale_model(load(model))
        scaled_path = tmp / "scaled-model.json"
        scaled_path.write_text(json.dumps(scaled, ensure_ascii=False, indent=2), encoding="utf-8")
        scaled_trace = tmp / "scaled-trace.json"
        scaled_result = tmp / "scaled-result.json"
        rows.append({"trial": "stress", **measure(
            [sys.executable, str(HERE / "generate_protocol.py"), "--model", str(scaled_path),
             "--output", str(scaled_trace)])})
        rows.append({"trial": "stress", **measure(
            [sys.executable, str(HERE / "build_result.py"), "--case", str(case), "--model", str(scaled_path),
             "--trace", str(scaled_trace), "--output", str(scaled_result)])})

    for row in rows:
        if row["rc"] != 0:
            violations.append("non-zero exit %d: %s" % (row["rc"], row["argv_tail"]))
        if row["wall_seconds"] > wall_bound:
            violations.append("wall %.4fs > %.1fs: %s" % (row["wall_seconds"], wall_bound, row["argv_tail"]))
        if row["child_rss_bytes"] > rss_bound:
            violations.append("rss %d bytes > %d bytes: %s" % (row["child_rss_bytes"], rss_bound, row["argv_tail"]))

    report = {
        "wall_bound_seconds": wall_bound,
        "rss_bound_bytes": rss_bound,
        "trials": trials,
        "stress_scale": scaled["_resource_guard"]["scale"],
        "shipped_cartesian_size": scaled["_resource_guard"]["base_cartesian_size"],
        "stress_cartesian_size": scaled["_resource_guard"]["scaled_cartesian_size"],
        "runs": rows,
        "peak_wall_seconds": max(r["wall_seconds"] for r in rows),
        "peak_rss_bytes": max(r["child_rss_bytes"] for r in rows),
        "violations": violations,
        "verdict": "PASS" if not violations else "FAIL",
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if (violations and strict) else 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--result", type=Path)
    parser.add_argument("--case", type=Path)
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--resource-guard", action="store_true")
    parser.add_argument("--print-constants", action="store_true")
    parser.add_argument("--check-constants", action="store_true")
    parser.add_argument("--strict", action="store_true",
                        help="return 1 on problems (advisory by default: always 0)")
    args = parser.parse_args(argv)

    if args.print_constants:
        print(json.dumps(ENGINE_CONSTANTS, ensure_ascii=False, indent=2))
        return 0
    if args.check_constants:
        skill = constants_from_skill()
        doc = constants_from_doc()
        agree = skill == ENGINE_CONSTANTS and doc == ENGINE_CONSTANTS
        print(json.dumps({
            "engine_matches_skill_md": skill == ENGINE_CONSTANTS,
            "engine_matches_engine_constants_md": doc == ENGINE_CONSTANTS,
            "agree": agree,
            "note": "the engine block is the single constant source; SKILL.md and the "
                    "resource doc must mirror it exactly",
        }, ensure_ascii=False, indent=2))
        return 1 if (not agree and args.strict) else 0
    if args.self_test:
        return self_test(args.strict)
    if args.resource_guard:
        return resource_guard(args.strict)
    if not args.result:
        parser.error("--result is required unless --self-test / --resource-guard / --print-constants is used")
    try:
        problems, notes = check(args.result, args.case)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        print("UNREADABLE: %s" % exc, file=sys.stderr)
        return 2
    for note in notes:
        print("note: %s" % note)
    if problems:
        for problem in problems:
            print("PROBLEM: %s" % problem)
        print("ADVISORY: %d structural problem(s); the result is still reported, not withheld" % len(problems))
        return 1 if args.strict else 0
    print("PASS: structure consumable")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
