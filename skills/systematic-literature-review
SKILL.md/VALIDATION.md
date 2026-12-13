# Validation record

Scope: this file records what was actually executed for this package. It does
not report organizer-case scores, model benchmarks or hidden results — those are
produced by the platform.

Environment: macOS (arm64), CPython 3.12, offline, standard library only.
Commands are run from the package root.

## 1. Unit + end-to-end + matrix

```bash
python3 tests/run_tests.py
```

Result: `Ran 34 tests ... OK`, `28/28 case shapes passed`, `RESULT: PASS`.

Covers: contract discovery/forms/coercion/enums/strict additionalProperties,
screening negation guards and abbreviation matching, pending semantics, evidence
resolution (JSON Pointer, material line, PDF text layer, missing material),
extraction regexes and `not_reported` discipline, direction labels, quality
ratings (`unclear` never `low`), PRISMA reconciliation, duplicate handling,
language handling, claim-locator resolution, artifact completeness, byte-identical
determinism, authored-override audit, CLI `prepare/finalize/validate`, and a
300-record resource guard (< 20 s, < 200 MB RSS).

## 2. Synthetic case-shape matrix

```bash
python3 tests/case_shape_matrix.py -v
```

Result: `28/28 case shapes passed`. Machine-readable run:
`tests/matrix-results.json`. Shapes and expectations are documented in
`references/case-shape-matrix.md` (contract forms, CJK, PDF, JSONL/CSV, missing
case file, malformed JSON, empty corpus, duplicates, refusal, conflict, unmappable
required field, 120 records, binary material, single record).

## 3. End-to-end run on the synthetic example

```bash
python3 scripts/slr.py finalize --input examples/synthetic-review --out-dir /tmp/out --run-at 2026-01-01
python3 scripts/slr.py validate --input examples/synthetic-review --result /tmp/out/result.json
```

Observed (example corpus, 10 synthetic records):

```
identified 10 = duplicates 1 + screened 9
screened 9   = excluded_title_abstract 3 + full_text_assessed 6
assessed 6   = full_text_not_retrieved 1 + excluded_full_text 0 + included 5 + pending 0
status: complete; 0 validation problems; contract fields exactly as declared
```

## 4. Scale / resource guard

Fresh process, 500 synthetic records with inline full text:

```
records=500 included=500 seconds=0.77 peak_rss_mb=28.0
```

Well inside the stated guard (< 20 s, < 200 MB). The in-suite guard uses 300
records and asserts the same limits.

## 5. Determinism

Two independent `finalize` runs with the same inputs and `--run-at` produced
byte-identical `result.json` (asserted in `EndToEndTests.test_deterministic`).

## 6. Packaging

```bash
python3 tests/validate_package.py .
python3 <workspace>/scripts/boer_preflight.py .   # author-side precheck simulation
```

Checks: ≤ 50 UTF-8 text files, ≤ 500 KB per file, ≤ 2 MB total, no `.jsonl`/
`.ndjson`/`.sha256`, no symlinks, valid YAML frontmatter, required sections,
GitHub URL first line, no non-stdlib imports, no credentials/phone numbers/author
paths. Preflight receipt: `../DRY_RUN.md` and `../evidence/`.

## What is deliberately not claimed

- No organizer-case result, score or ranking.
- No comparison against the base Agent: the platform runs that comparison.
- No claim of global literature recall, meta-analytic pooling or human consensus.
- The synthetic fixtures are mechanics tests, not literature.
