# Research Library QA

A text-only Agent Skill for deterministic, source-linked question answering over messy research libraries. It inventories real files, preserves versions and aliases, emits stable paragraph/page anchors, validates claim quotes, surfaces evidence conflicts, refuses unsupported questions, and writes a replay manifest.

## Why this is different from “search then answer”

A fluent answer is not accepted merely because retrieval found similar words. The workflow separates:

1. **file identity** — path, bytes, SHA-256, permissions, detected type;
2. **document identity** — exact copies and canonical path without deleting aliases;
3. **work/version identity** — related versions with explicit ordering evidence or an honest unknown state;
4. **evidence identity** — stable file/version/page-or-paragraph anchors and content hashes;
5. **claim identity** — atomic statements, exact quote checks, confidence, and version basis;
6. **negative evidence** — scoped refusal reasons and recovery actions;
7. **replay identity** — input/core fingerprints and output hashes.

This borrows general, publicly reusable ideas from research-library classification (inventory first), citation fact checking (claim-to-evidence ledgers), and federated evidence ledgers (preserve conflicts and provenance), while implementing a distinct research-library QA runtime. No challenge answer is embedded.

## Contents

- `SKILL.md` — the Agent-facing execution contract.
- `scripts/rlqa.py` — index, retrieve, show, assemble, validate, manifest, doctor.
- `scripts/rlqa_index.py` — discovery, extraction, duplicate/alias/version index.
- `scripts/rlqa_qa.py` — retrieval, claim/refusal/conflict validation, contract adapter.
- `docs/METHOD.md` — algorithms and evidence rules.
- `docs/OUTPUT_CONTRACT.md` — runtime artifacts and schemas.
- `docs/FAILURE_POLICY.md` — fail-closed behavior and recovery.
- `docs/FAIR_COMPARISON.md` — how to measure baseline/Skill gain without invented scores.
- `examples/` — clearly synthetic multi-file fixture and illustrative answer/conflict records.
- `tests/run_tests.py` — end-to-end and adversarial regression suite.
- `scripts/validate_package.py` — file-count, size, UTF-8, privacy, and package checks.

## Quick local demonstration

The test suite creates runtime-only scan, binary, permission, symlink, and deep-directory cases in a temporary directory. No binary document is shipped.

```bash
PYTHONDONTWRITEBYTECODE=1 python3 tests/run_tests.py
python3 scripts/validate_package.py .
```

For an actual case, follow `SKILL.md`. The main path is:

```bash
python3 scripts/rlqa.py index --input /input --case /input/case.json \
  --task /input/task.md --work-dir /app/work/qa --index-dir /app/work/qa --ocr
python3 scripts/rlqa.py questions --input /input --case /input/case.json \
  --out /app/work/qa/questions.json --template /app/work/qa/answers.template.json
python3 scripts/rlqa.py retrieve --index-dir /app/work/qa \
  --questions /app/work/qa/questions.json --out-dir /app/work/qa/queries
# Agent writes answers.json and conflicts.json from actual evidence.
python3 scripts/rlqa.py assemble --input /input --case /input/case.json \
  --index-dir /app/work/qa --answers /app/work/qa/answers.json \
  --conflicts /app/work/qa/conflicts.json --out-dir /app/output
python3 scripts/rlqa.py validate --input /input --case /input/case.json \
  --index-dir /app/work/qa --result /app/output/result.json --strict
python3 scripts/rlqa.py manifest --input /input --case /input/case.json \
  --index-dir /app/work/qa --out-dir /app/output --work-dir /app/work/qa \
  --out /app/output/MANIFEST.json
```

## Safety and reproducibility

- Offline and standard-library-only; optional extraction calls only local preinstalled tools.
- Does not follow symlinks or write into the input library.
- Exact duplicates require equal SHA-256. Probable duplicates remain review-only.
- Filename version hints never establish current/latest state.
- Direct claims need both a resolvable anchor and a verified source substring.
- Assembly errors make strict validation fail even when status is `partial`.
- Core output order and IDs are stable for unchanged bytes and tool outputs.
- The submitted package is at most 50 UTF-8 text files and contains no prepared official answers.

## Limitations

The validator proves source existence, locator integrity, quote membership, contract coverage, and status honesty; it cannot prove scientific entailment. OCR quality and version semantics still require Agent review. Unsupported legacy formats remain explicit gaps rather than guessed content. See `docs/FAILURE_POLICY.md`.
