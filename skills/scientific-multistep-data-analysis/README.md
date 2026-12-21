# Scientific Multi-Step Data Analysis Skill

An offline, standard-library-only analysis skill for small/medium scientific
tables and SQLite databases. It implements the full chain requested by the
task: input discovery and field alignment, audited cleaning, statistical
analysis with assumption checks, data-appropriate SVG visualization, and a
report whose numbers are rendered from the same structured result.

## Quick start

```bash
# Run the bundled synthetic example into a temporary directory
python3 examples/run_example.py

# Or run directly
python3 scripts/run_analysis.py \
  --input examples/input.csv \
  --task examples/task.md \
  --dictionary examples/dictionary.json \
  --out /tmp/sdal_example
```

No third-party package is required. Python 3.10+ is recommended (tested on
3.12). SQLite support uses the bundled `sqlite3` module. XLSX input is optional
and uses `openpyxl` only if installed; all core formats (CSV/TSV/JSON/JSONL/
SQLite) are stdlib-only.

## Files

```text
SKILL.md                         Skill instructions and triggering metadata
README.md                        This file
SUBMISSION.md                    Task-facing summary (good task / good work / good effect)
scripts/run_analysis.py          CLI entry point
scripts/sda_orchestrate.py       Orchestration, report rendering, checks, reproduce generator
scripts/sda_pipeline.py          Profiling, cleaning rules, column inference
scripts/sda_analysis.py          Descriptives, group tests, correlations, regression, figures
scripts/sda_stats.py             Pure-Python statistical distributions and tests
scripts/sda_io.py                CSV/TSV/JSON/JSONL/XLSX/SQLite adapters and discovery
scripts/sda_svg.py               Dependency-free SVG chart builders
scripts/sda_utils.py             Deterministic utilities
references/methods.md            Statistical methods, assumptions, formulas, boundaries
references/field_alignment.md    Input contract, dictionary format, config options
references/output_schema.json    Structured description of result.json fields
examples/                        Synthetic input, dictionary, task and runner
tests/test_skill.py              Unit/integration/robustness tests (synthetic fixtures)
tests/test_resources.py          Package constraints, example run, determinism/scale tests
```

## Outputs per run

| File | Contents |
|---|---|
| `result.json` | `case_id`, `status`, `input_id`, `main_results`, `rules`, `evidence`, `figures`, `uncertainties`, `anomalies`, `limitations`, `checks`, `change_records`, `reproduce`, output contract echo |
| `report.md` | Chinese Markdown report (sections: summary, inputs/dictionary, cleaning, descriptives, tests, correlations, regression, classification, figures, uncertainty/limits, reproduction) |
| `cleaned_data.csv` | Cleaned primary table; missing preserved by default |
| `reproduce.py` | `--check` independent recomputation from cleaned data; `--rerun` deterministic pipeline comparison |
| `figures/*.svg` | Chart files with `<title>`, `<desc>` and embedded JSON `<metadata>` |

## Design highlights

- **Audited cleaning**: every rule records rows before/after, changed rows and
  cells, examples and evidence. No silent deletion or imputation.
- **Assumption-aware inference**: Jarque-Bera normality, Brown-Forsythe Levene,
  Welch/Student t, Mann-Whitney U (exact small-sample), ANOVA/Welch ANOVA,
  Kruskal-Wallis, chi-square, Holm-Bonferroni corrections, effect sizes.
- **Read-only database**: SQLite opened with `mode=ro` and a deny-write
  authorizer; supplied SQL queries are attempted read-only and failures are
  explicitly reported before any fallback.
- **Honest incomplete data handling**: empty/broken/missing inputs yield
  `partial` or `failed` with anomalies and no fabricated numbers or charts.
- **Reproducibility**: fixed timestamp by default (`SOURCE_DATE_EPOCH` or
  `--timestamp`), deterministic figure layout, hashes of inputs and artifacts,
  and a rerun script that compares canonical results.
- **Original and testable**: all statistical routines are implemented in pure
  Python with hand-checked reference values in `tests/test_skill.py`; SVG charts
  are generated from scratch without plotting libraries.

## Boundaries

Not suitable for causal inference, survival/mixed models, deep learning,
interactive dashboards, network access, or writing to databases. See
`references/methods.md` and the `limitations` array in each `result.json`.

## Tests

```bash
python3 -m unittest discover -s tests -v
python3 tests/test_resources.py -v
```

All tests generate synthetic fixtures in temporary directories. No real case
data or official answers are stored in this package.
