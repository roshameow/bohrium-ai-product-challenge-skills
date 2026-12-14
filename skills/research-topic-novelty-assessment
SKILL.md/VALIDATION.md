# Validation

Everything below runs offline with the standard library only.

```bash
python3 tests/run_tests.py            # 315 behaviour checks
python3 tests/case_shape_matrix.py    # 22 input shapes, 215 checks
python3 tests/adversarial_cases.py    # 29 attack-shape checks
python3 tests/validate_package.py     # platform rules + stdlib/offline audit
python3 tests/resource_guard.py       # peak RSS and wall time
```

Measured on the packaged version (macOS arm64, Python 3.13):

| Test | Result |
|---|---|
| behaviour suite | `self_test: PASS (315 checks)` |
| case-shape matrix | `case_shape_matrix: PASS (215 checks across 22 shapes)` |
| adversarial cases | `adversarial_cases: PASS (29 checks)` |
| package audit | `package_valid: PASS` |
| example run | peak 23.1 MB, 0.07 s |
| 30-source / 1.2 MB corpus | peak 29.7 MB, 0.38 s |
| determinism | re-run produces byte-identical `result.json` |

## What the behaviour suite covers

| Group | Checks |
|---|---|
| text utilities | NFKC, whitespace, sentence splitting (English abbreviations, CJK), tokenisation and stemming, CJK bigrams, BM25 ranking, Jaccard/overlap, clipping |
| corpus readers | inline documents, Markdown/text/CSV/JSON/HTML, JSON list expansion, DOCX (OOXML), PDF (FlateDecode text layer), malformed JSON, unknown extensions, records and source references, exact passage offsets, quote location, and the rule that the proposal's own claims are never corpus sources |
| decomposition | idea discovery and pointer, five question components, missing components, derived falsifier, claim extraction and typing, absolute-language detection, premise extraction and categories, search plan and its offline bound, spec overrides |
| novelty | element matching without false prefix collisions, negated mentions discounted, coverage bounds, verdict enum, nearest prior art, evidence quote offsets, comparison matrix shape and ranks, conflict registration and adjudication, gaps, corpus-relative overall classification, thin/empty corpus behaviour, absolute claims, underspecified claims |
| feasibility | supported/qualified/confirmed-limitation/declared/assumed/unverifiable statuses, blocking premise, verdict mapping, risks and verification hints |
| contract | contract discovery at depth, seven declaration shapes, Chinese field names, type coercion, unmapped required → null + partial, status object flattened to a state string, documented default |
| adversarial | twin source (the claim itself) not substantive, negated-only corpus not covered, off-topic keyword corpus undetermined, absolute claim undetermined, unsourceable number null + partial, proposal claims never sources, one-line document, unicode contract field, element-less claim, text-layer-free PDF refused, 60-level nesting, CRLF markdown, object status preserved, 500-row CSV bounded, empty input refused, mechanism rejected by every source → `rejected_in_corpus` |
| case declarations | a case-named `sources` id is kept instead of re-numbered, a record quoting its source exactly resolves to it with an exact char offset (records are not extra sources), a paraphrased record claims no locator, declared claims without a novelty cue are used verbatim, a claim-less case still falls back to the idea sentence |
| end to end | required result fields, screening decisions, offline/no-network declaration, report and evidence files, `validate` on a real run, detection of a corrupted offset and of a fabricated quote, empty corpus → refused, thin corpus → undetermined, spec override, mismatched spec ignored, no-contract default, fully specified case → complete |
| determinism | the CLI runs twice in separate processes with different `PYTHONHASHSEED` values and the two `result.json` files must be byte-identical |
| pruned gates | best-effort status policy: unmappable string field stays `complete` + advisory, underivable number stays `partial`, locator defects are advisories with exit 0, a thin corpus keeps its decided verdict with a caveat, a broken `spec.json` cannot withhold the assessment, a refused run still exits 0, a proposal-restating record is never prior art |

## What the matrix covers

22 synthetic input shapes, each asserting status/classification/contract
outcome and running `validate`: mixed-shape contract, inline documents +
JSON-schema contract, PDF-only corpus, DOCX + HTML, CSV/TSV + structured
records, JSON document list + list-of-specs contract, Chinese corpus + Chinese
contract fields, empty input, single source, absolute firstness claim, nested
schema + status string, free-text contract, spec override, malformed/binary
files, near-duplicate sources, off-topic-only corpus, no contract, optional
fields, unmappable required field, and a 12-source long corpus. The full table
is in `references/case-shape-matrix.md`.

## Package audit

Enforces the platform limits (≤ 50 UTF-8 text files, ≤ 500 KB per file, ≤ 2 MB
total, no symlinks, no `*.jsonl` / `*.ndjson` / `*.sha256`), checks the
SKILL.md frontmatter slug and description, compiles every module, rejects
network-capable or non-stdlib imports, scans for credentials, phone numbers and
private absolute paths, and verifies `MANIFEST.txt` hashes and
`GITHUB_URL.txt`.

## Reproducing a single case

```bash
python3 scripts/assess.py inspect --input <case-dir> --out /tmp/inspection.json
python3 scripts/assess.py assess  --input <case-dir> --work /tmp/work --output /tmp/out
python3 scripts/assess.py validate --input <case-dir> --work /tmp/work \
        --output /tmp/out --check-determinism
```

`validate` fails only when the result cannot be read as this case's result: a
missing / non-object `result.json`, a `case_id` mismatch, an invalid
`status.state`, or a contract field absent from the file. Everything else is a
printed `WARN:` advisory and does not change the exit code — a required field
left null without being declared unmapped, an evidence quote that is not an
exact substring at its recorded offset, an evidence row referencing an unknown
source, an unbounded absolute-language claim, or a non-deterministic re-run.
The advisory list is what `validate_advisories()` checks; the hard list is
`validate()`.
