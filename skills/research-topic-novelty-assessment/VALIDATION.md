# Validation

Everything below runs offline with the standard library only.

```bash
python3 tests/run_tests.py            # 397 behaviour checks
python3 tests/case_shape_matrix.py    # 22 input shapes, 213 checks
python3 tests/adversarial_cases.py    # 29 attack-shape checks
python3 tests/validate_package.py     # platform rules + stdlib/offline audit
python3 tests/resource_guard.py       # peak RSS and wall time
```

Measured on the packaged version (macOS arm64, Python 3.13):

| Test | Result |
|---|---|
| behaviour suite | `self_test: PASS (397 checks)` |
| case-shape matrix | `case_shape_matrix: PASS (213 checks across 22 shapes)` |
| adversarial cases | `adversarial_cases: PASS (29 checks)` |
| package audit | `package_valid: PASS` |
| example run | peak 23.1 MB, 0.07 s |
| 30-source / 1.2 MB corpus | peak 29.7 MB, 0.38 s |
| determinism | re-run produces byte-identical `result.json` |
| replay | `assess.py replay` reports `identical: true`, exit 0; a moved leaf exits 1 |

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
| review blocks | per-claim threat ranking is deduplicated, descending and dense-ranked with a reason and a valid level; every query in the trace has an origin and the declared strings are attributed to `$/search_protocol`; every claim records its element query and top passage; every criterion is published as a threshold, the declared-but-unused one is `applied: false`, and every rule has a condition and an outcome; counterfactuals deduplicate covering sources and state a flip per claim and per premise; the coverage ratios recompute from their own numbers; the 16 scoring rows sum to 100 and each names a locator; the two CSV artifacts exist and the threat CSV has one row per ranked threat; `replay` is identical on the stored result and detects a moved leaf |
| content completeness | a case shaped like the task's own cases (9 sources / 10 declared records / a prospective search protocol / grouped constraints): the interrogative question is decomposed with recorded derivations and kept verbatim; the declared search strings and criteria reach `search_plan` and per-query coverage; an off-domain source is screened out with a reason; declared criteria are mapped onto sources; all 10 records are located with claim links and fields; a deliberately unlocatable record is `unresolved` and disclosed; gap statements never contradict the delivered matrix; all six content classes and four deliverables report present; grouped constraints become typed premises (the case's own question is not one); the epistemic three-way split covers every judgement; `change_records` states inputs are read-only and names the exclusions; a Chinese case keeps its short CJK constraints; an unstated expectation is not invented; the added blocks are deterministic |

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

## Determinism and additive equivalence

```bash
for seed in 0 7 424242; do
  PYTHONHASHSEED=$seed python3 scripts/assess.py assess \
    --input examples/synthetic-topic --work /tmp/w-$seed --output /tmp/o-$seed
  sha1sum /tmp/o-$seed/result.json
done
```

The three hashes are identical. The same holds for the declared-shape fixture.
For the content review, `tests/additive_equivalence.py` (shipped in the attempt
directory, not in this package, because it needs the previous build) runs the
previous build and this one on the shipped example and on six input shapes:

- shipped example: `2039` added leaves, `0` removed, `1` changed
  (`/method/engine_version`, declared: the engine version moves because the
  result gained the review blocks);
- status policy: `status`, the novelty classification, the per-claim verdicts,
  the feasibility verdict and every headline count are identical on all six
  shapes (complete, thin, unrelated, empty, unmapped contract, no claims).

## Reproducing a single case

```bash
python3 scripts/assess.py inspect --input <case-dir> --out /tmp/inspection.json
python3 scripts/assess.py assess  --input <case-dir> --work /tmp/work --output /tmp/out
python3 scripts/assess.py validate --input <case-dir> --work /tmp/work \
        --output /tmp/out --check-determinism
python3 scripts/assess.py replay   --input <case-dir> --work /tmp/work \
        --output /tmp/out
```

`replay` writes nothing; it exits `0` when the stored result is reproducible and
`1` when a leaf moved (and prints the path).

`validate` fails if a contract field is missing, a required field is null without
being declared unmapped, an evidence quote is not an exact substring at its
recorded offset, an evidence row references an unknown source, an
absolute-language claim was not bounded, `status` claims `complete` while
required fields are unmapped, or the deterministic re-run differs by one byte.
