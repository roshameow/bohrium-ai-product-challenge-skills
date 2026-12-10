# Validation record

Validation date: 2026-12-10 (UTC). Environment: Python 3.12.7 on macOS,
standard library only. No network access was used.

Scope: local synthetic behavior and package integrity only. No official fixed
case, baseline result, hidden-case score, global coverage, or live “latest
literature” claim is made.

## Commands

From the package root:

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -B tests/run_tests.py
PYTHONDONTWRITEBYTECODE=1 python3 -B tests/validate_package.py
PYTHONDONTWRITEBYTECODE=1 python3 -B scripts/tracker.py --help
```

## Behavior suite

Observed final result:

```text
checks: 150 passed, 0 failed, 150 total
groups: C=7, D=2, E=2, F=5, I=10, K=11, L=7, M=68, N=19, R=7, S=3, T=9
self_test: PASS (contract, windows, identity, chains, backfill, alerts, ledger, replay, idempotency, determinism)
```

Coverage by group:

| Group | Checks | Coverage |
|---|---:|---|
| M | 68 | Five realistic windows; half-open boundary; cross-source duplicate; DOI normalization; malformed row retention; late indexing; preprint→published→correction→retraction; failed source plus explicit retry recovery; empty window; alerts/digest; ledger links; per-window query plans; replay; no-op rerun; recompute without duplicate delivery; no-change sentinel excluded from contract changes; aggregate chain retains later nodes |
| D | 2 | Byte determinism for identical input/policy/`--run-at`; stable unique event IDs |
| C | 7 | Cooldown suppression and retained evidence |
| R | 7 | Conflicting identifiers remain separate/manual review |
| L | 7 | Lookback overlap and display timezone without UTC membership drift |
| F | 5 | Honest derived-window fallback when no boundary is supplied |
| E | 2 | Embedded `sources` maps retain source names and deduplicate corroborating rows |
| N | 19 | DOI/arXiv/PMID/PMCID/date/title/type normalization |
| I | 10 | Conservative identity, explicit correction relation, UID stability, preprint DOI→journal DOI family, conflict blocking, and prevention of false retry labels on future normal rows |
| K | 11 | Plain/fields/JSON-Schema contracts, enum status mapping, strict extra keys, nested item requirements, aliases such as `caseId`/`run_status`, and fail-closed unsupported schema composition |
| T | 9 | Two-phase stage/promote, token mismatch, stale-stage recovery, and exactly one lifecycle `create` entry |
| S | 3 | No network clients and no bytecode/cache artifacts |

## Package validator

Observed final result before handoff:

```text
files: 41 / 50
bytes: 477977 / 2097152
largest: scripts/tracker.py = 99461 bytes
package_valid: PASS
```

The validator checks:

- at most 50 UTF-8 text files, 500 KB per file, 2 MB total;
- no symlinks, `__pycache__`, `.pyc`, or `.pyo`;
- valid Skill frontmatter and required runtime paths;
- required docs, scripts, references, examples, fixtures, and tests;
- JSON/JSONL integrity, with one explicitly intentional malformed fixture line;
- in-memory Python compilation;
- the full behavior suite in a bounded subprocess;
- common credential-shaped strings and private-key blocks.

The validator prints live byte values, so rerun it after any edit instead of
relying on the snapshot above.

## Additional smoke checks

```bash
python3 -B scripts/tracker.py inspect \
  --input-dir tests/fixtures/multiwindow --out /tmp/lut-inspection.json
python3 -B scripts/tracker.py run \
  --input-dir examples/synthetic-two-windows \
  --work-dir /tmp/lut-demo/work --out-dir /tmp/lut-demo/out \
  --run-at 2026-05-18T01:00:00Z
python3 -B scripts/tracker.py validate \
  --input-dir examples/synthetic-two-windows \
  --result /tmp/lut-demo/out/result.json
python3 -B scripts/tracker.py replay --out-dir /tmp/lut-demo/out
```

Expected from the packaged synthetic example: two committed windows, three real
changes, two deliveries, valid contract output, and replay with no differences.

## Verified boundaries

Verified locally:

- stateful snapshots, monotonic global and per-source watermarks;
- stable UTC half-open windows and explicit display timezone;
- conservative identity plus visible version/correction/retraction chains;
- late-index and explicit retry-backfill labeling;
- retry recovery clears only the matching failed range;
- deterministic alert suppression/digest and delivery idempotency;
- material→record→normalization→identity→event→alert→delivery ledger;
- frozen-window replay through resulting state digest;
- strict common output-contract shapes and honest partial/failure behavior.

Not verified or claimed:

- the three official cases or an official score;
- baseline-Agent or whiteboard gain;
- live database behavior or global recall;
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
- Scheduling and external notification transports are deliberately outside this
  offline Skill; lifecycle and delivery records are implemented locally.
