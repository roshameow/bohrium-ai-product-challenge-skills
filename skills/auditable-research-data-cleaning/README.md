# auditable-research-data-cleaning

A standard-library-only Skill that turns dirty research aggregate tables into an
analysis-ready table **and** a reviewable rule/evidence bundle.

- Entry point: `scripts/clean.py` (subcommands `inspect`, `prepare`, `finalize`,
  `validate`, `report`).
- No dependencies, no network, deterministic.
- Never imputes; marks missing/censored/sentinel values and keeps a true `0`
  distinct.
- Converts units losslessly with a recorded factor; an unknown/mismatched unit
  keeps the original value and is flagged, never guessed.
- Flags out-of-range values against declared QC bounds and keeps them by default.
- Deduplicates by the declared primary key with normalised content identity.
- Adapts to the case's own `output_contract` (json-schema, fields-dict,
  field-list, flat, prose, fallback) and emits exactly its keys.
- Never withholds a usable result: a caveat is a `kind = disclosure` issue, not a
  downgrade. Only an unfillable declared field (`partial`) or an unreadable input
  (`failed`) changes the status.

## Quick start

```bash
CLEAN=scripts/clean.py
python3 "$CLEAN" inspect  --input examples/synthetic-cleaning
python3 "$CLEAN" prepare  --input examples/synthetic-cleaning \
                          --work /tmp/clean-work --output /tmp/clean-out
python3 "$CLEAN" validate --input examples/synthetic-cleaning \
                          --work /tmp/clean-work --output /tmp/clean-out
python3 "$CLEAN" report   --output /tmp/clean-out
```

The output directory then contains `result.json` (exact `case_id` and exactly the
declared contract fields), the cleaned table, the field report, the cleaning log, the
duplicate and conversion reports, the statistical-assumptions / figure-selection /
database-schema / code-record artefacts, `issues.json`, `REPORT.md` and `evidence/`.

## Tests

```bash
python3 tests/run_tests.py          # 81 behaviour checks
python3 tests/resource_guard.py     # 10-file corpus, ≈65 MB / ≈2 s
python3 tests/validate_package.py   # packaging limits and hygiene
```

## Contents

| Path | Purpose |
|---|---|
| `SKILL.md` | Agent-facing usage, protocol and hard rules |
| `scripts/sc_codec.py` | byte/encoding/mojibake/delimiter repair |
| `scripts/sc_valueparse.py` | typed value coercion |
| `scripts/sc_units.py` | unit canonicalisation and conversion |
| `scripts/sc_discover.py` | case discovery (dictionary, rules, workorder, contract) |
| `scripts/sc_engine.py` | the cleaning pipeline |
| `scripts/sc_contract.py` | output-contract adaptation |
| `scripts/sc_deliverables.py` | assumptions / figure-selection / DDL / code-record artefacts |
| `references/` | normative rule sheets |
| `examples/synthetic-cleaning/` | a fully synthetic end-to-end case |
| `tests/` | behaviour suite, resource guard, package validator |

See `METHOD.md`, `OUTPUT_CONTRACT.md` and `VALIDATION.md` for detail.
