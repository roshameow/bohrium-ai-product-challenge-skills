# Minimal Call Examples (Synthetic Demo)

> **Important:** the fixture in this directory is a **synthetic toy paper**
> (`synthetic: true`) for demonstrating commands and regression tests. It is
> not a real scientific paper, not an official platform case, and the output
> below is an illustrative **synthetic example**, not a benchmark score or
> hidden-case answer.

Set `SKILL_DIR=/skills/weekly-skill` (the installed directory; use the local
package root instead when trying this copy). Commands can run from any working
directory; input `/input/case.json`, work `/app/work`, output `/app/output`.

## 1. Prepare the actual case input

```bash
python3 -B "$SKILL_DIR/scripts/case_prepare.py" \
  --case "$SKILL_DIR/examples/synthetic_case.json" \
  --out work/case_index.json
```

Illustrative output (synthetic fixture):

```text
case_id=SYNTHETIC-NANO-001 sources=2 blocks=16 warnings=0
```

For the official run, use:

```bash
python3 -B "$SKILL_DIR/scripts/case_prepare.py" --case /input/case.json --out /app/work/case_index.json
```

Exit code `3` means ingestion problem (e.g. `no_text_layer`); do not invent
text. Read `work/case_index.json` for the actual blocks and output contract,
then author `work/assertions.json` (see `references/field_dictionary.md`).

## 2. Validate and export

```bash
python3 -B "$SKILL_DIR/scripts/review_export.py" \
  --case-index work/case_index.json \
  --draft "$SKILL_DIR/examples/synthetic_assertions_20.json" \
  --out work/demo_out
```

Illustrative output on the 20 synthetic assertions (example only):

```text
case_id=SYNTHETIC-NANO-001 status=partial assertions=20 evidence_located=19/22 unresolved=4 issues=3 fatal=0
```

The `partial` status is intentional: the synthetic example includes one
cross-version quote, one repeated/ambiguous quote and one wrong locator hint.
They are exported with diagnostics and left unresolved instead of being
silently accepted. Files written: `result.json`, `nanopub.json`,
`assertions.csv`, `evidence.csv`.

## 3. Local self-check

```bash
python3 -B "$SKILL_DIR/scripts/selfcheck.py" --workdir work/selfcheck
```

Observed summary for this package version (synthetic/regression only):

```text
selfcheck: 97 passed, 0 failed; workdir=...
```

## 4. Mini binding test set

`examples/mini_suite.json` contains 9 synthetic binding-only cases (unique,
ambiguous, locator-disambiguated, wrong locator, cross-version, missing
version/source, blank quote, numeric drift). `scripts/selfcheck.py` runs all
of them against `bind.py`; they assert location status only, not semantic
support. This is a small synthetic test set, not the platform's fixed cases.
