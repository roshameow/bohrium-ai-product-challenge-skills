# research-frontier-trend-analysis

A standalone, deterministic, standard-library-only Skill that turns a finite
supplied corpus into an **auditable research-frontier and trend analysis**: an
annual time trend with an explicit year basis, a topic evolution with phases,
representative works per phase, and scope-bounded research gaps — each claim
anchored to an exact source passage.

- `SKILL.md` — the runtime protocol the Agent follows.
- `METHOD.md` — every decision rule (changepoints, fluctuations, basis
  sensitivity, merge evidence gate, representative rule, gap gate).
- `OUTPUT_CONTRACT.md` — the `analysis.json` authoring schema and the
  contract-adaptation rules for `result.json`.
- `references/` — compact rule sheets.
- `examples/synthetic-frontier/` — a runnable, explicitly synthetic example.
- `tests/` — the deterministic behaviour suite and the package validator.

## Install

Copy the package to the path the runtime expects and run it with Python 3.9+.
No `pip install`, no network, no service.

```bash
# The evaluator installs this package at /skills/weekly-skill.
python3 /skills/weekly-skill/scripts/trend.py --version
```

## Quick start

```bash
mkdir -p /app/work /app/output
python3 /skills/weekly-skill/scripts/trend.py prepare \
  --input /input --work /app/work --output /app/output
# ...the Agent fills /app/work/analysis.json from the actual sources...
python3 /skills/weekly-skill/scripts/trend.py finalize \
  --input /input --work /app/work --output /app/output
python3 /skills/weekly-skill/scripts/trend.py validate \
  --input /input --work /app/work --output /app/output
```

## Run the shipped example

```bash
TMP=$(mktemp -d); mkdir -p "$TMP/input" "$TMP/work" "$TMP/output"
cp examples/synthetic-frontier/case.json "$TMP/input/"
cp -R examples/synthetic-frontier/materials "$TMP/input/"
python3 scripts/trend.py prepare  --input "$TMP/input" --work "$TMP/work" --output "$TMP/output"
python3 scripts/trend.py finalize --input "$TMP/input" --work "$TMP/work" --output "$TMP/output" \
  --analysis examples/synthetic-frontier/analysis.json
python3 scripts/trend.py validate --input "$TMP/input" --work "$TMP/work" --output "$TMP/output" \
  --analysis examples/synthetic-frontier/analysis.json
```

`examples/minimal-example.md` shows the input, the call and the (labelled)
sample output.

## Self-check

```bash
python3 tests/run_tests.py         # 45 deterministic checks
python3 tests/validate_package.py  # limits, hygiene, frontmatter, secrets
```

## Design boundaries

- No live or global retrieval; only the supplied corpus is analysed.
- No prepared answers: the Agent must read the real sources.
- No embeddings, vector database, network or third-party dependency.
- No fabricated numbers: every count is a pure function of the authored table.

## Troubleshooting

| Symptom | Cause | Action |
|---|---|---|
| `validate` fails on evidence | excerpt not found in the cited file | re-read the source and paste the exact passage or mark the material binary |
| `status: partial` with `_unmapped_required` | contract field has no substantive source | map it explicitly in a follow-up or report the limitation; do not invent a value |
| no inflections reported | flat or short series | report the descriptive trend; do not lower thresholds to manufacture a trend |
| topic merge rejected | authored relation lacked evidence | supply the exact excerpt or keep the topics separate |
| `case.json` malformed | bad input | the run fails closed with a message and keeps a partial result |
