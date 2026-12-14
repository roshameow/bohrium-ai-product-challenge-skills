# Validation record

Validation date: 2026-12-14 (local, +08:00). Environment: Python 3.12 on macOS;
standard library only. No network access was used.

Scope: local synthetic behaviour, resource ceilings and package integrity only.
No official fixed case, baseline result, hidden-case score, global coverage, or
live "latest literature" claim is made.

## Commands

From the package root:

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -B tests/run_tests.py        # behaviour suite
PYTHONDONTWRITEBYTECODE=1 python3 -B tests/validate_package.py # limits + hygiene
PYTHONDONTWRITEBYTECODE=1 python3 -B tests/resource_guard.py   # memory/time ceiling
```

## Behaviour suite

Observed final result:

```text
checks: 100 passed, 0 failed, 100 total
self_test: PASS
```

Coverage:

| Area | What is checked |
|---|---|
| Shipped example | two windows, three real changes, preprint then journal version in one family, exact `case_id`, strict contract, `validate` valid, `replay` id-identical, re-run is a no-op |
| Rich multi-window (generated) | `new_work`, `preprint_to_published`, `correction`, `retraction`, `late_index_backfill`, explicit failed-source gap list with `status` still `complete`, labelled `retry_backfill` that clears the matching debt, half-open window boundary, every event resolves to a ledger row, contract still validates |
| Content completeness | every record evidence row has a resolvable `query_plan_id`, a `relevance` basis, a stable `dedup_key`/`dedup_role` and a version label; change events carry the supplied authors; `candidates.json` covers every supplied row with disposition, rank and normalization detail; `uncertainty.omissions` names the re-supplied out-of-window record; the digest renders the author line; and the run status stays `complete` |
| Content accounting (new) | a cross-source duplicate is named with a primary pointer; `dedup_report.json`, `normalization_report.json`, `coverage_matrix.json`, `diffs.json` and `notices.json` exist and agree with each other; the coverage matrix records a failed source and a continuity gap; the retraction/erratum register resolves declared targets and affected work status; the compact `uncertainty.deliverable_accounting` agrees with the artifacts; `diff` returns all windows or exactly one; `replay` succeeds for all and for a single window |
| Determinism | `result.json`, `change_events.jsonl`, `windows.json`, `evidence_ledger.jsonl` byte-identical across two runs with the same input and `--run-at` |
| Fallback + lifecycle | derived-window labelling, `status`, `pause`/`resume` audit |
| Normalization units | DOI/arXiv/PMID/PMCID/instant/date-parts/title-key/version-rank/type classification |
| Identity units | shared-key auto-merge, conflict blocking, conservative title review, correction relation, uid stability, preprint↔journal family, no false retry label |
| Contract units | JSON-Schema/fields/aliases, enum mapping, extra keys and null required fields as warnings, unmappable required field reported not fabricated, unsupported composition detected and reported |
| Pruned gates | runtime `case_id` emitted under a strict contract that omits it, run exits 0 with validation warnings, mapping notes never rewrite `status`, no-contract result uses exactly the five declared fields, `uncertainty.completeness` always present, pause still reports `skipped` |
| Static guarantees | no network client imported, no bytecode/cache, valid frontmatter, no `*.sha256` in the package |

## Resource guard

A 10-file corpus is generated in a throwaway directory (a Crossref response with
300 items, a 120-row CSV, a 200-record JSON export, single-row preprint /
Europe PMC / publisher / retry materials, a methods note and a text excerpt),
then the real pipeline `run -> validate -> replay` runs in a child process under
a hard 150 MB ceiling with a watchdog and deadline.

```text
resource-guard: PASS — files=10 bytes=748502 rc=0 peak=126.8 MB (cap 150 MB) 1.4s
```

Memory scales approximately linearly with supplied record count (~0.15 MB per
record in the live structures). The per-material record cap was lowered to 2000
so a single oversized source response cannot inflate peak memory; the
organizer's fixed cases (nine documents) are far below that. Reaching the cap is
reported as a material warning and as a `complete_with_gaps` entry in
`uncertainty.completeness`.

## Package validator

Observed result:

```text
files: 24 / 50
bytes: 544152 / 2097152 (largest scripts/tracker.py = 147237 bytes)
package_valid: PASS
```

The validator checks:

- at most 50 UTF-8 text files, 500 KB per file, 2 MB total;
- only platform-accepted text suffixes; `.jsonl`, `.ndjson`, `.sha256` and
  binary document suffixes are rejected outright (the exact cause of two earlier
  precheck failures of this package);
- no symlinks, `__pycache__`, `.pyc`, or `.pyo`;
- valid `SKILL.md` frontmatter and the required runtime paths;
- every JSON file parses; every Python source compiles in memory;
- the full behaviour suite passes without writing inside the package;
- common credential-shaped strings and private-key blocks.

The validator prints live byte values, so rerun it after any edit instead of
relying on the snapshot above.

## Additional smoke checks

```bash
python3 -B scripts/tracker.py inspect --input-dir examples/synthetic-two-windows --out /tmp/ii.json
python3 -B scripts/tracker.py run --input-dir examples/synthetic-two-windows \
  --work-dir /tmp/lut/work --out-dir /tmp/lut/out --run-at 2026-05-18T01:00:00Z
python3 -B scripts/tracker.py validate --result /tmp/lut/out/result.json \
  --input-dir examples/synthetic-two-windows
python3 -B scripts/tracker.py replay --out-dir /tmp/lut/out
```

Expected: two committed windows, three real changes, two deliveries,
`"valid": true`, and `{"ok": true, "windows": 2, "replayable": true,
"differences": []}`.

## Verified boundaries

Verified locally:

- stateful snapshots with monotonic global and per-source watermarks;
- stable UTC half-open windows and an explicit display timezone;
- conservative identity plus visible version/correction/retraction chains;
- late-index and explicit retry-backfill labelling, clearing only the matching
  failed range;
- deterministic alert suppression/digest and delivery idempotency;
- material → record → normalization → identity → event → alert → delivery ledger;
- frozen-window replay through the resulting state digest;
- strict common output-contract shapes, honest gap reporting and the
  pruned-gate status policy (a note never discards a produced result);
- bounded memory and time on a generated multi-source corpus.

Not verified or claimed:

- the three official cases or an official score;
- baseline-Agent or whiteboard gain;
- live database behaviour or global recall;
- PDF/OCR/XML/RIS/BibTeX extraction beyond checksum inventory;
- real email/chat delivery (the package writes a digest and delivery ledger);
- public accessibility of `GITHUB_URL.txt` before a future release.

## Known limitations

- The tracker accounts for supplied candidate rows; it does not independently
  re-judge topical relevance or read full text.
- Near-title candidates without sufficient identity evidence remain manual
  review.
- Year/month-only publication dates cannot support a newly-published claim.
- Unsupported advanced JSON Schema constructs such as `$ref`/`oneOf` fail
  closed and require manual contract mapping.
- Peak memory grows with record count; the 2000-record per-material cap bounds
  the worst case and is reported when reached.
- Scheduling and external notification transports are deliberately outside this
  offline Skill; lifecycle and delivery records are implemented locally.
