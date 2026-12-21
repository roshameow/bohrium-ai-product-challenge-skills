# Input contract, dictionary format and configuration

## 1. Runtime task layout

The platform typically mounts:

```text
/input/case.json     optional case metadata and output contract
/input/task.md       task statement (Chinese or English)
/input/*             data files: .csv .tsv .json .jsonl .ndjson .xlsx .sqlite .sqlite3 .db
/app/work/           scratch space
/app/output/         final actual artifacts (result.json, report.md, cleaned_data.csv, figures/, reproduce.py)
```

The CLI defaults to `--input /input --task /input/task.md --out /app/output`
when those paths exist. Explicit arguments override defaults. If the platform
places the skill under `/skills/weekly-skill`, call:

```bash
python3 /skills/weekly-skill/scripts/run_analysis.py \
  --input /input --task /input/task.md --out /app/output
```

## 2. Supported case.json shapes

The parser only reads; it never executes case content. Recognised keys include:

- `case_id` / `id` / `challenge_id` / `name` / `title`
- `task` / `task_md` / `task_text` / `description` / `instructions` / `prompt`
- `output_contract` / `outputContract` / `output_schema` / `required_fields`
- `data_dictionary` / `dictionary` / `codebook` / `columns_meta`
- `hints`: `{group, target, group_by, target_column, response, sql_queries, …}`
- file references in string fields whose key contains `path`, `file`, `dataset`,
  `data`, `db`, `database`, `sqlite`, `csv`, `json`, `input`, `material`,
  `artifact`, `attachment`; relative paths resolve against `case.json`'s folder
- inline tabular data under `data`, `rows`, `records`, `items`, `observations`,
  `table`, or `datasets[]`

Sibling table files next to `case.json` are auto-discovered (dictionary files
are excluded from being loaded as data).

### Output contract handling

If `output_contract` is present, it is echoed under `result.json.output_contract`.
Required field names are extracted from a list, or from keys `fields`,
`required`, `required_fields`, `properties`, or top-level keys. Known aliases
are mapped to real result blocks:

| Contract field | Mapped result block |
|---|---|
| `case_id`, `status`, `input_id`, `input_identifier` | matching top-level values |
| `analysis_result`, `analysis_results`, `results`, `main_results` | `main_results` |
| `quality_evidence`, `reproducibility`, `evidence`, `provenance` | `evidence` |
| `rules`, `cleaning_rules` | `rules` |
| `figures`, `charts` | `figures` |
| `anomalies`, `exceptions`, `exception_notes` | `anomalies` |
| `uncertainties`, `uncertainty`, `limitations` | matching list |
| `sources` | `evidence.sources` |
| `checks`, `quality_checks` | `checks` |
| `outputs`, `artifacts` | `outputs` / `evidence.artifacts` |

Every mapped field is also stored in `result.json.contract_fields`. Unknown
fields are set to `null` and listed in `anomalies` as
`contract_field_not_mapped`; they are never filled with invented values.

## 3. Data dictionary formats

Accepted as `--dictionary`, `case.json.data_dictionary` (path or inline object),
or auto-detected files named like `*dictionary*`, `*codebook*`, `*fields*`.

JSON object mapping column to metadata:

```json
{
  "columns": {
    "sepal_length": {"description": "sepal length", "unit": "cm", "role": "numeric", "aliases": ["sepal length (cm)"]},
    "species": {"description": "iris species", "role": "categorical"}
  }
}
```

or a list / CSV with columns `name`, optional `description`, `unit`, `role`,
`aliases` (semicolon separated). Roles understood: `numeric`, `categorical`,
`identifier`, `datetime`, `text`. Units are displayed in tables, figures and
axis labels.

## 4. Config JSON / CLI options

| Key | CLI | Default | Meaning |
|---|---|---|---|
| `group` | `--group` | inferred | Grouping column (2–20 levels; >15 truncates to largest 15 with warning) |
| `target` | `--target` | phrase/mention/regression fallback | Outcome column; numeric → OLS, categorical → optional k-NN |
| `roles` | `--roles col=role` | inferred | Force column roles; explicit roles are not silently changed by heuristics |
| `missing_policy` | `--missing-policy` | `preserve_flag` | `preserve_flag`, `drop_rows`, `median`, `mean`, `mode` |
| `outlier_policy` | `--outlier-policy` | `flag` | `flag` (keep + sensitivity) or `remove` |
| `dedupe` | `--dedupe` / `--no-dedupe` | true | Remove exact duplicate rows |
| `regression` | `--regression` | false | Force OLS when a numeric target is available |
| `classify` | `--classify` | false | Force k-NN baseline when a categorical target is available |
| `knn_k` | `--knn-k` | 5 | Neighbours for k-NN |
| `sql_queries` | `--sql` | extracted from fenced SQL blocks | Read-only SQL attempted on SQLite inputs |
| `dictionary` | `--dictionary` | auto/case | Data dictionary path or inline object |
| `--timestamp` | | `1970-01-01T00:00:00Z` | Fixed UTC timestamp for reproducibility (`SOURCE_DATE_EPOCH` also honoured) |
| `--wall-clock` | | off | Use real UTC time |
| `--strict` | | off | Exit code 2 if status is `partial` |

## 5. Intent parsing and column selection evidence

The task text is scanned for cleaning, statistics, correlation, regression,
classification, visualization and SQL keywords (Chinese and English). Columns
are matched in this order:

1. Explicit `--group` / `--target` or `case.json` hints (`config`/`case_hint`).
2. Column name mentioned in task text: normalized full name, all long tokens,
   standalone word boundary match, dictionary description/alias match, or a
   small bilingual concept bridge (for example Chinese `强度` → `strength`,
   `花萼` → `sepal`, `物种` → `species`).
3. Column name appearing within 60 characters after target-like keywords
   (`target`, `predict`, `regress`, `因变量`, `预测`, `目标`, …).
4. Heuristic fallback: categorical columns for group (preferring names like
   species/class/group), last non-group numeric column as provisional target
   when regression intent exists without any name match.

Every inferred selection is recorded in
`main_results.selected_columns` (`group_source`, `target_source`) and, when not
explicit, in `uncertainties`. If no valid group column exists, group tests are
skipped and disclosed rather than guessed.

## 6. SQLite policy

- URI `file:...?mode=ro` plus `sqlite3.Connection.set_authorizer` allowing only
  `SELECT`, `READ`, `FUNCTION`, `RECURSIVE` — `INSERT/UPDATE/DELETE/DROP/ALTER/
  CREATE/PRAGMA/ATTACH` are denied.
- Table inventory from `sqlite_master` (excluding `sqlite_%` internals).
- Supplied SQL (fenced ```sql block in `task.md`/case hints/`--sql`) is tried
  first. Failure is recorded (`sql_query_failed`) with the exact error, status
  becomes `partial`, and automatic profiling continues.
- Automatic lookup join: largest table is the main relation; another table is
  joined as a LEFT JOIN when it has a unique non-missing key column also present
  in the main table (preferring names hinting id/code/class/species/name/key).
  Row count equality is verified before accepting the join; collisions are
  renamed `table__column`; unmatched rows are counted. No fan-out joins.
- Database file sha256 is recorded before analysis; the file is never modified.

## 7. Exit codes and status

- `0` — `status` is `ok` or `partial` (unless `--strict` and partial → `2`).
- `2` — `status` is `failed` (no analyzable dataset; `result.json` and a minimal
  `report.md` are still written with error anomalies).
- Uncaught Python exceptions are prevented for expected input failures; tests
  cover missing path, empty file, header-only table, broken JSON, latin-1
  fallback, ragged rows, duplicate headers, all-missing columns, constant
  columns and single-row tables.
