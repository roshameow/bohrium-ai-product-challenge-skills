#!/usr/bin/env python3
"""Deterministic regression tests using synthetic data only."""
from __future__ import annotations

import copy
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "scripts" / "rlqa.py"
FIXTURE = ROOT / "examples" / "synthetic-library"

PASSED = 0


def check(condition, message):
    global PASSED
    if not condition:
        raise AssertionError(message)
    PASSED += 1


def run(args, ok=True, timeout=30):
    proc = subprocess.run([sys.executable, str(CLI)] + list(args), text=True,
                          capture_output=True, timeout=timeout)
    if ok and proc.returncode != 0:
        raise AssertionError("command failed (%s):\nSTDOUT\n%s\nSTDERR\n%s" %
                             (proc.returncode, proc.stdout, proc.stderr))
    if not ok and proc.returncode == 0:
        raise AssertionError("command unexpectedly passed: %s" % args)
    return proc


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write(path, obj):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(obj, ensure_ascii=False, sort_keys=True,
                                     indent=2) + "\n", encoding="utf-8")


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def setup_case(base):
    input_dir = base / "input"
    library = input_dir / "library"
    work = base / "work"
    out = base / "output"
    shutil.copytree(FIXTURE, library)
    shutil.copy2(ROOT / "examples" / "case.example.json", input_dir / "case.json")
    (input_dir / "task.md").write_text(
        "# Synthetic task\nAnswer every supplied question from actual fixture files.\n",
        encoding="utf-8")
    # Runtime-only binary/permission edge cases; none are shipped in the package.
    scan = library / "misc" / "scanned-supplementary.pdf"
    scan.write_bytes(b"%PDF-1.4\n% SYNTHETIC NO_TEXT_LAYER\n")
    (library / "misc" / "unsupported.bin").write_bytes(b"\x00\x01\x02\xff")
    unreadable = library / "misc" / "permission-denied.txt"
    unreadable.write_text("restricted synthetic evidence\n", encoding="utf-8")
    unreadable.chmod(0)
    try:
        (library / "papers" / "article-alias.symlink").symlink_to("article-v2.md")
    except (OSError, NotImplementedError):
        pass
    deep = library
    for i in range(15):
        deep = deep / ("deep-%02d" % i)
    deep.mkdir(parents=True)
    (deep / "too-deep.txt").write_text("must not be indexed\n", encoding="utf-8")
    return input_dir, library, work, out, unreadable


def conflict_decisions(index_dir):
    candidates = read(index_dir / "conflict_candidates.json")["candidates"]
    decisions = []
    for candidate in candidates:
        pair = {candidate["a_relpath"], candidate["b_relpath"]}
        if pair == {"papers/preprint-v1.md", "papers/article-v2.md"} or \
                pair == {"notes/lab-notes-2024-11.md", "papers/article-v2.md"}:
            decision = "version_difference"
            explanation = "Administrative version evidence makes this a historical/current difference."
        elif pair == {"data/measurements-notes.md", "data/measurements.csv"}:
            decision = "confirmed_conflict"
            explanation = "The same R2 event retains unreconciled 68.4% and 70.2% values."
        else:
            decision = "not_conflict"
            explanation = "The full anchors describe compatible context or explicitly preserve the same discrepancy."
        decisions.append({"candidate_id": candidate["candidate_id"],
                          "decision": decision, "explanation": explanation,
                          "evidence": [candidate["a_anchor"], candidate["b_anchor"]]})
    return {"schema": "rlqa-conflicts-1", "case_id": "synthetic-example-only",
            "notes": ["Generated only for synthetic regression tests."],
            "decisions": decisions}


def run_pipeline(base):
    input_dir, library, work, out, unreadable = setup_case(base)
    run(["doctor", "--input", str(input_dir), "--case", str(input_dir / "case.json"),
         "--task", str(input_dir / "task.md")])
    run(["index", "--input", str(input_dir), "--case", str(input_dir / "case.json"),
         "--task", str(input_dir / "task.md"), "--work-dir", str(work),
         "--index-dir", str(work)])
    run(["questions", "--input", str(input_dir), "--case", str(input_dir / "case.json"),
         "--out", str(work / "questions.json"), "--template", str(work / "template.json")])
    run(["retrieve", "--index-dir", str(work), "--questions",
         str(work / "questions.json"), "--out-dir", str(work / "queries")])
    shutil.copy2(ROOT / "examples" / "answers.example.json", work / "answers.json")
    write(work / "conflicts.json", conflict_decisions(work))
    assemble = run(["assemble", "--input", str(input_dir), "--case",
                    str(input_dir / "case.json"), "--task", str(input_dir / "task.md"),
                    "--index-dir", str(work), "--answers", str(work / "answers.json"),
                    "--conflicts", str(work / "conflicts.json"), "--out-dir", str(out)])
    summary = json.loads(assemble.stdout)
    check(summary["errors"] == 0, "example assembly must have no validation error")
    run(["validate", "--input", str(input_dir), "--case", str(input_dir / "case.json"),
         "--task", str(input_dir / "task.md"), "--index-dir", str(work),
         "--result", str(out / "result.json"), "--strict"])
    unreadable.chmod(stat.S_IRUSR | stat.S_IWUSR)
    return input_dir, library, work, out


def test_pipeline():
    with tempfile.TemporaryDirectory(prefix="rlqa-tests-") as td:
        base = Path(td)
        input_dir, library, work, out = run_pipeline(base)
        inventory = read(work / "inventory.json")
        docs = read(work / "documents.json")
        duplicates = read(work / "duplicates.json")
        aliases = read(work / "aliases.json")
        versions = read(work / "version_graph.json")
        coverage = read(work / "coverage.json")
        validation = read(out / "evidence" / "validation.json")
        result = read(out / "result.json")

        check(duplicates["counts"]["exact_groups"] == 1,
              "byte-identical article copy must be an exact duplicate")
        check(any(x["alias"] == "ghost-document" and x["status"] == "broken_alias"
                  for x in aliases["aliases"]), "broken alias must remain visible")
        check(any(f["precedence"] == "explicit" and len(f["document_ids"]) == 2
                  for f in versions["families"]), "preprint/current family must be explicit")
        check(versions["counts"]["relation_cycles"] == 0,
              "normal fixture must not have a relation cycle")
        check("misc/scanned-supplementary.pdf" in
              coverage["extraction"]["scan_or_ocr_required"],
              "scan-only PDF must be reported")
        check("misc/unsupported.bin" in coverage["extraction"]["unparsed"],
              "unsupported binary must be explicit")
        check(coverage["scope"]["depth_truncated"] is True,
              "deep traversal must be bounded")
        check(not any(e["relpath"].endswith("too-deep.txt")
                      for e in inventory["entries"]),
              "file below depth bound must not be indexed")
        symlinks = [e for e in inventory["entries"] if e["status"] == "symlink_skipped"]
        if (library / "papers" / "article-alias.symlink").is_symlink():
            check(bool(symlinks), "symlink must be inventoried but not followed")
        check(all(a.get("locator") and a.get("excerpt_sha256")
                  for a in read_jsonl(work / "anchors.jsonl")),
              "every anchor must have locator and content hash")
        check(validation["counts"]["errors"] == 0,
              "accepted example must have zero assembly errors")
        check(result["status"]["state"] == "partial",
              "blocked files and broken aliases require honest partial status")
        check(not any(k.startswith("__") for k in result["result"]["library_qa"]),
              "internal assembly keys must not leak")
        case = read(input_dir / "case.json")
        check(set(case["output_contract"]) <= set(result["result"]),
              "all original contract fields must be preserved")
        check(result["rubric"] == case["rubric"], "rubric must be verbatim")
        check(len(result["result"]["library_qa"]["claims"]) == 5,
              "example must produce five atomic claims")
        check(len(result["result"]["library_qa"]["refusals"]) == 2,
              "example must produce two explicit refusals")

        manifest = out / "MANIFEST.json"
        run(["manifest", "--input", str(input_dir), "--case", str(input_dir / "case.json"),
             "--index-dir", str(work), "--out-dir", str(out), "--work-dir", str(work),
             "--out", str(manifest)])
        first = sha(manifest)
        old = base / "manifest-old.json"
        shutil.copy2(manifest, old)
        second_run = run(["manifest", "--input", str(input_dir), "--case",
                          str(input_dir / "case.json"), "--index-dir", str(work),
                          "--out-dir", str(out), "--work-dir", str(work),
                          "--out", str(manifest), "--compare", str(old)])
        second = read(manifest)
        check(json.loads(second_run.stdout)["comparison"]["changed"] == [],
              "manifest comparison must be stable")
        # comparison_to_previous changes the second file by design; core file table remains stable.
        check(not any(td in json.dumps(second) for td in [str(base), str(input_dir)]),
              "manifest must not expose host-local temporary paths")
        check(all(row["path"] != "MANIFEST.json" for row in second["files"]
                  if row["scope"] == "output"),
              "manifest must exclude itself")
        check(first != "", "manifest must be hashable")

        # Zero-hit classification must not blame an unrelated scan.
        unrelated = run(["retrieve", "--index-dir", str(work), "--question",
                         "QX::zebrafish embryo acute toxicity", "--out-dir",
                         str(work / "zero-unrelated")])
        zero_u = read(work / "zero-unrelated" / "QX.json")
        zero_u_reason = zero_u["zero_reason_candidates"] or zero_u["refusal_hints"]
        check(zero_u_reason["reason"] == "absent_in_index",
              "unrelated blocked file must not cause scan refusal")
        run(["retrieve", "--index-dir", str(work), "--question",
             "QY::funding in scanned supplementary", "--out-dir",
             str(work / "zero-scan")])
        zero_s = read(work / "zero-scan" / "QY.json")
        zero_s_reason = zero_s["zero_reason_candidates"] or zero_s["refusal_hints"]
        check(zero_s_reason["reason"] == "scan_or_ocr_required",
              "matched scan path should suggest OCR refusal")

        negative_tests(input_dir, work, out, base)
        override_tests(input_dir, work, base)


def negative_tests(input_dir, work, out, base):
    answers = read(ROOT / "examples" / "answers.example.json")
    conflicts = read(work / "conflicts.json")

    bad = copy.deepcopy(answers)
    bad["answers"][0]["claims"][0]["quote_checks"][0]["quote"] = "fabricated quote"
    bad_path = base / "bad-quote.json"
    write(bad_path, bad)
    bad_out = base / "bad-quote-out"
    summary = json.loads(run(["assemble", "--input", str(input_dir), "--case",
                              str(input_dir / "case.json"), "--index-dir", str(work),
                              "--answers", str(bad_path), "--conflicts",
                              str(work / "conflicts.json"), "--out-dir", str(bad_out)]).stdout)
    check(summary["errors"] > 0, "fabricated quote must create assembly error")
    run(["validate", "--input", str(input_dir), "--case", str(input_dir / "case.json"),
         "--index-dir", str(work), "--result", str(bad_out / "result.json"), "--strict"],
        ok=False)

    wrong_anchor = copy.deepcopy(answers)
    claim = wrong_anchor["answers"][0]["claims"][0]
    claim["quote_checks"][0]["anchor_id"] = "anc_d8871bb3532c"
    path = base / "bad-anchor.json"
    write(path, wrong_anchor)
    summary = json.loads(run(["assemble", "--input", str(input_dir), "--case",
                              str(input_dir / "case.json"), "--index-dir", str(work),
                              "--answers", str(path), "--conflicts", str(work / "conflicts.json"),
                              "--out-dir", str(base / "bad-anchor-out")]).stdout)
    check(summary["errors"] > 0, "quote anchor outside claim evidence must fail")

    stale = copy.deepcopy(answers)
    stale_claim = stale["answers"][1]["claims"][0]
    stale_claim["evidence"] = ["anc_6cc853fd9090"]
    stale_claim["quote_checks"] = [{"anchor_id": "anc_6cc853fd9090",
                                     "quote": "yield of 72% after 6 hours at 60 C"}]
    path = base / "stale.json"
    write(path, stale)
    summary = json.loads(run(["assemble", "--input", str(input_dir), "--case",
                              str(input_dir / "case.json"), "--index-dir", str(work),
                              "--answers", str(path), "--conflicts", str(work / "conflicts.json"),
                              "--out-dir", str(base / "stale-out")]).stdout)
    check(summary["errors"] > 0, "stale current-state claim must fail")

    bad_scope = copy.deepcopy(answers)
    bad_scope["answers"][4]["refusal"]["checked_scope"] = ["papers/article-v2.md"]
    path = base / "bad-scope.json"
    write(path, bad_scope)
    summary = json.loads(run(["assemble", "--input", str(input_dir), "--case",
                              str(input_dir / "case.json"), "--index-dir", str(work),
                              "--answers", str(path), "--conflicts", str(work / "conflicts.json"),
                              "--out-dir", str(base / "bad-scope-out")]).stdout)
    check(summary["errors"] > 0, "blocked-file refusal must cover the blocked path")

    bad_conflicts = copy.deepcopy(conflicts)
    bad_conflicts["decisions"][0]["evidence"] = ["anc_d8871bb3532c"]
    path = base / "bad-conflicts.json"
    write(path, bad_conflicts)
    summary = json.loads(run(["assemble", "--input", str(input_dir), "--case",
                              str(input_dir / "case.json"), "--index-dir", str(work),
                              "--answers", str(work / "answers.json"), "--conflicts", str(path),
                              "--out-dir", str(base / "bad-conflict-out")]).stdout)
    check(summary["errors"] > 0, "conflict evidence outside candidate pair must fail")


def override_tests(input_dir, work, base):
    inventory = read(work / "inventory.json")
    article = next(e for e in inventory["entries"]
                   if e["relpath"] == "papers/article-v2.md")
    good = {
        "schema": "rlqa-overrides-1",
        "documents": [{
            "entry_id": article["entry_id"],
            "fields": {"project": "verified-fixture-project"},
            "evidence": {"source": "papers/article-v2.md",
                         "quote": "Synthetic fixture document."}
        }, {
            "entry_id": article["entry_id"],
            "fields": {"project": "fabricated"},
            "evidence": {"source": "papers/article-v2.md",
                         "quote": "text that is not in the source"}
        }]
    }
    path = base / "overrides.json"
    write(path, good)
    target = base / "override-work"
    run(["index", "--input", str(input_dir), "--case", str(input_dir / "case.json"),
         "--work-dir", str(target), "--index-dir", str(target),
         "--overrides", str(path)])
    report = read(target / "index_meta.json")["override_report"]
    check(len(report["applied"]) == 1 and len(report["rejected"]) == 1,
          "override evidence must be source-verified")
    check(report["applied"][0]["evidence"]["verified"] is True,
          "accepted override must record verification")


def test_checked_in_example():
    """The published illustrative JSON must remain executable on its synthetic fixture."""
    with tempfile.TemporaryDirectory(prefix="rlqa-example-") as td:
        base = Path(td)
        input_dir = base / "input"
        work = base / "work"
        out = base / "output"
        shutil.copytree(FIXTURE, input_dir / "library")
        shutil.copy2(ROOT / "examples" / "case.example.json", input_dir / "case.json")
        (input_dir / "task.md").write_text("# Synthetic example task\n", encoding="utf-8")
        (input_dir / "library" / "misc" / "scanned-supplementary.pdf").write_bytes(
            b"%PDF-1.4\n% SYNTHETIC NO_TEXT_LAYER\n")
        run(["index", "--input", str(input_dir), "--case", str(input_dir / "case.json"),
             "--work-dir", str(work), "--index-dir", str(work)])
        shutil.copy2(ROOT / "examples" / "answers.example.json", work / "answers.json")
        shutil.copy2(ROOT / "examples" / "conflicts.example.json", work / "conflicts.json")
        summary = json.loads(run(["assemble", "--input", str(input_dir), "--case",
                                  str(input_dir / "case.json"), "--index-dir", str(work),
                                  "--answers", str(work / "answers.json"), "--conflicts",
                                  str(work / "conflicts.json"), "--out-dir", str(out)]).stdout)
        check(summary["errors"] == 0, "checked-in synthetic example must assemble cleanly")
        check(summary["conflicts"]["open"] == 0,
              "checked-in synthetic conflict decisions must cover all candidates")
        run(["validate", "--input", str(input_dir), "--case", str(input_dir / "case.json"),
             "--index-dir", str(work), "--result", str(out / "result.json"), "--strict"])
        check(read(out / "result.json")["case_id"] == "synthetic-example-only",
              "checked-in example must preserve its synthetic case id")


def read_jsonl(path):
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines()
            if line.strip()]


def main():
    test_pipeline()
    test_checked_in_example()
    print("PASS: %d assertions" % PASSED)


if __name__ == "__main__":
    main()
