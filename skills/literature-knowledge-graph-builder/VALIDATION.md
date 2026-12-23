# Validation

All numbers below were measured by running the shipped commands on this package
and on its author-written synthetic fixtures (not official cases). Receipts are
reproducible from the commands shown; no official score is claimed.

## Gates

| gate | command | result |
|-|-|-|
| package audit + MANIFEST | `python3 tests/validate_package.py --json` | **PASS** 48 files, largest 229734 B, MANIFEST 47 entries (exact total bytes in receipt `evidence/validate_package.json`) |
| fast install precheck (<1 s) | `python3 scripts/precheck.py --json` | **PASS** 22/22 checks, ~0.1 s (budget 1000 ms) |
| deterministic self-test | `python3 scripts/self_test.py --json` | **PASS 108/108** (~0.2 s) |
| scenario suite | `python3 tests/run_tests.py --json` | **PASS 30/30** (7 scenarios) |
| input shape matrix | `python3 tests/case_shape_matrix.py --json` | **PASS 232/232** assertions / 13 shapes |
| resource guard (~3x example) | `python3 scripts/resource_guard.py --json` | **PASS 8/8**: scale 3.0x (12 -> 36 paragraphs), 42 nodes / 24 edges, total pipeline ~0.06 s (limit 60 s), step max ~0.03 s (limit 10 s), peak RSS ~39 MiB (limit 512 MiB); exact values in `evidence/resource_guard.json` |
| illustrative same-input A/B | `python3 scripts/ab_harness.py --input examples/example-case/EX01/input --json` | arm A 4.0 / arm B 100.0, delta 96.0 (scripted, **not** a model run / official score) |
| statement gap matrix | `python3 tests/gap_matrix.py --json` | candidate **42/42** (base declared 24/42, not machine-checked) |
| platform preflight simulation | `python3 <workspace>/scripts/boer_preflight.py outputs` | PASS (<=50 files, <=2 MB, <=500 KB/file, UTF-8, no symlink/forbidden suffix) |

## Measured example results (illustrative synthetic fixture)

| example | sources | paragraphs | nodes | edges | abstentions | alignments | conflicts | queries | readback |
|-|-|-|-|-|-|-|-|-|-|
| EX01 two-paper | 2 | 12 | 11 | 6 (4 direct, 2 cited-other) | 18 | 1 candidate + 3 non-merge | 3 | 5/5 answered | **pass** 37/37 checks, 11 quotes re-verified, 0 failed |
| EX02 incremental onto EX01 | 3 | 3 | 14 (11 retained + 3 new) | 7 (6 retained + 1 new) | 5 | 0 (7 cross-source non-merge records) | 7 | 5/5 answered | **pass** 37/37 checks, 3 quotes re-verified, 11 prior quotes skipped & counted |

Determinism: running `kg_pipeline.py` twice on the same EX01 input produced
byte-identical `result.json` and `summary.md`. `self_test.py` also asserts
canonical-JSON equality of `build_graph` across two runs.

## How the evidence rules are tested

- `self_test.py` (108 assertions): sentence splitting (decimals/abbreviations),
  quote verification (exact / fragmented / wrong paragraph / too short /
  missing), label cleanup, two-source discovery from manifest, 12-paragraph
  dedup across index + per-paper + JATS copies, source metadata isolation,
  auto entity/relation extraction incl. full decimal values, metric condition
  rejection, cited-other downgrade, co-occurrence never an edge, not-reported
  abstention, valid/invalid/bad-JSON claims, same-paper alias merge with basis,
  cross-paper no-auto-merge, condition-diff non-merge block, two-sided verified
  merge, explicit contradiction conflict, query statuses (entity/relation/
  neighbourhood/alignment/undetermined/path/unknown), contract field fill,
  determinism, incremental ID preservation, missing/empty/malformed inputs,
  broken-result read-back = review, package hygiene helpers.
- `tests/run_tests.py` (30 assertions, 7 scenarios): auto run, valid claims,
  invalid claims, bad-JSON claims, incremental update, custom queries, missing
  input output completeness.
- `tests/case_shape_matrix.py` (232 assertions, 13 shapes): standard two-paper,
  JATS-only, embedded sources in case.json, flat paragraph list, single paper,
  missing dir, empty dir, malformed JSON + binary, valid claims, invalid claims,
  incremental prior graph, long paragraph clipping, materials without case.json.
  Every shape asserts: no exception, `ok`, declared status, non-empty
  `case_id`/`status_reason`, all required fields, all 5 output files, >= 3
  queries with declared statuses, attributed decisions/abstentions, complete
  verified evidence on every node/edge, measured counts == real arrays.
- `result_check.py`: re-verifies every evidence quote against the material on
  disk; checks contract/required fields, graph vs result counts, edge endpoints
  and relation types, query statuses/evidence/reasons, attributed decisions and
  abstentions, status consistency, artifact existence. Advisory `pass|review`,
  exit 0. Prior-graph retained items are counted as skipped (prior material not
  in the current input), never silently passed off as re-verified.

## No fail-closed gates

All scripts (`kg_pipeline.py`, `kg_query.py`, `result_check.py`, `precheck.py`,
`self_test.py`, `resource_guard.py`, `ab_harness.py`, `tests/*.py`) end with
`return 0`; `precheck.py` scans shipped scripts for refusal switch words
(`--strict`, `--fail-closed`, `--refuse`, `fail_closed`, `abort_on_invalid`).
Abstentions are outputs with reasons, never gates.

## Trace and dry-run (author-side receipts, not inside the package)

Recorded in `../evidence/` and `../trace/` when the main Pi exports the real Pi
session trace and runs `playground trace validate` +
`playground submit --dry-run` (see `../CHECKPOINT.md` / `../PI_REVIEW_INPUT.md`).
