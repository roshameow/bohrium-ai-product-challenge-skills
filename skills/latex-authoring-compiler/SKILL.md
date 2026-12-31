---
name: latex-authoring-compiler
description: Author, revise, complete, and verify LaTeX manuscripts deterministically with source provenance, safe auto-repair, and honest compilation. Use when a task supplies research material (JSON, markdown, text or PDF) and/or a .tex manuscript plus task.md/case.json and asks for an editable manuscript or section edits, required sections/fields, equations, tables, floats, labels/refs/citations/bibliography resolution, template-class migration, modification records, source-quote provenance, or compilation error diagnosis and reproducible build notes. A deterministic repair pass closes unclosed environments, switches to the supplied template class, resolves uniquely-matchable refs/citation keys, and fills missing required front matter/sections from the supplied material with @source markers; explicit task requirements (equation, table, figure, citation, bibliography, bilingual, required file) are evaluated as a checklist. Detects whether a TeX toolchain exists; when it does not, performs structural/static verification and explicitly reports toolchain_unavailable instead of claiming a PDF. Missing elements become attributed abstentions (exit 0). Works offline with Python 3 standard library only; includes synthetic illustrative examples.
---

# LaTeX Authoring & Compilation (`latex-authoring-compiler`)

Deterministic, standard-library-only Skill for LaTeX manuscript work:
**assemble or copy → apply safe deterministic repairs → check structure → evaluate
explicit task requirements → bind provenance → compile honestly → read back**.
The deliverable is always an editable `.tex` source tree plus a structured
`result.json`; scripts never call a model and never contain prepared answers:
every number in a report is measured from a written artefact, and every
decision carries `{field, offending_value, limit}`.

Three capabilities beyond plain checking:
- **safe auto-repair/complete** (`records` in `result.json.repairs`): unclosed
  environments, missing `\end{document}`, supplied-template class switch,
  casefold/unique-close `\ref` and `\cite` key fixes, inferred section labels,
  and missing required title/author/abstract/keywords/sections filled **only**
  from supplied material with verified `% @source` markers;
- **task-requirement checklist** (`result.json.task_requirements`, check C15):
  explicit requirements in `task.md`/`case.json` (equation, table, figure,
  citations, bibliography, bilingual text, required field/section/file) are
  listed with met/unmet status, evidence and remediation, and unmet items become
  `suggested_fixes` + `needs_review`;
- **table & math structure checks**: tabular column-count vs cells, fixed-width
  sum against the text-width guard, `\resizebox` scaling flag, numbered-equation
  labels (`C04`/`C11`).

## Multi-file replay

Resolve included files relative to their containing file and the manuscript root, not the caller's working directory. Keep full relative paths in the audit, including the `@input/` prefix for secondary inputs. If the same basename occurs under multiple directories, inspect the reported origin before accepting its equation, label or table. An unresolved, circular or out-of-root dependency must be reviewed; a static scan alone is not compilation.

## 0. Quick start (3 commands)

```bash
# 1) inventory (+PDF text extraction) -> build/preserve editable manuscript ->
#    SAFE AUTO-REPAIR -> structural checks -> task-requirement checklist ->
#    provenance -> honest compile -> write all outputs (always exits 0)
python3 /skills/weekly-skill/scripts/latex_pipeline.py \
  --input /input --work /app/work --output /app/output --json

# 2) inspect the measured summary, requirement checklist, repairs and fixes
cat /app/output/summary.md
python3 -c "import json;d=json.load(open('/app/output/result.json'));print(json.dumps([r for r in d['task_requirements'] if r['status']!='met'],indent=2));print(json.dumps(d['structural']['suggested_fixes'],indent=2))"

# 3) read the written artefacts back against the published rules (advisory, exit 0)
python3 /skills/weekly-skill/scripts/result_check.py \
  --input /input --work /app/work --output /app/output --json
```

`--no-repair` disables the deterministic repair pass (default is ON). The
pipeline never overwrites an existing `/app/output/manuscript/*.tex` from a
previous run (use `--refresh-manuscript` to reset from `/input`).

Optional Agent workflow after the first run:

```bash
# edit the editable manuscript in place (never /input)
$EDITOR /app/output/manuscript/main.tex
# optional claim ledger with verbatim quotes (see resources/protocol.md)
python3 -c "import json;print(json.dumps({'claims':[{'unit_id':'U003','locator':'material.json#/sections/0/paragraphs/0','quote':'<verbatim quote>'}]},indent=2))" > /app/work/latex-claims.json
# rerun: edited manuscript is PRESERVED; use --refresh-manuscript to reset from /input
python3 /skills/weekly-skill/scripts/latex_pipeline.py --input /input --work /app/work --output /app/output --json
python3 /skills/weekly-skill/scripts/latex_pipeline.py --input /input --work /app/work --output /app/output --refresh-manuscript --json

# fast install self-check (< 1 s) and deterministic self-test
python3 /skills/weekly-skill/scripts/precheck.py --skill-root /skills/weekly-skill --json
python3 /skills/weekly-skill/scripts/self_test.py --json
```

All entry points are **advisory and always exit 0**. Never gate work on a
non-zero exit code; read `status`, `status_reason`, `compile.status`, the check
statuses and `failed` from the read-back.

## 1. When to use / applicability

Use when the task provides, under `/input`, any combination of `case.json`,
`task.md`, `.tex` manuscript(s), `.bib`, `.cls`/`.sty` template files,
`material.json` / markdown / text source material, and graphics. It supports:
revising an existing manuscript; assembling a new editable manuscript from
structured material; checking labels, references, citations, bibliography,
floats, includes and section hierarchy; template adaptation; change records;
provenance binding with verified quotes; compile-error localization and
reproducible-build recording. If no `.tex` and no readable material exist it
reports `unable_to_judge` honestly instead of inventing content.

## 2. Runtime contract (as executed by the harness)

| path | role |
|-|-|
| `/input/case.json` | optional: `case_id`, `required_fields`, `required_sections`, `output_contract` field names, template hints |
| `/input/task.md` | optional task constraints (trigger clauses parsed for required fields/sections) |
| `/input/*.tex`, `*.bib`, `*.cls`, `*.sty`, `*.bst` | manuscript, bibliography and template text files (read only) |
| `/input/material.json`, `*.md`, `*.txt`, other `*.json` | source material for provenance locators/quotes |
| `/input/*.pdf` | read as source material when a text layer is extractable (`pdftotext` if present, else pure-Python reader; locators are line ranges of the extracted text with `=== page N ===` markers); otherwise kept as a graphic with an honest warning |
| `/input/*.{png,jpg,jpeg,pdf,eps,svg}` | graphics resolved by floats for static analysis/compilation (not copied into text tree) |
| `/app/work/` | `inventory.json` (incl. `pdf_extractions`), `manuscript-build.json`, `claims-used.json`, `readback.json`, `compile/` scratch |
| `/app/output/` | `result.json`, `summary.md`, `structural-report.json`, `provenance.json`, `compile-report.json`, `changes.json`, `manuscript/` editable source tree |
| `/skills/weekly-skill/` | this Skill installed by the evaluator |

Skill resources: <= 50 UTF-8 text files, <= 500 KB per file, <= 2 MB total, no
symlinks, no `.jsonl/.ndjson/.sha256/.xml`. Python 3.8+ standard library only
(no pip install, no network).

## 3. Required workflow (follow in order)

1. **Run the pipeline first.** `latex_pipeline.py` inventories `/input` (PDF
   text extraction included), copies input `.tex` text files into
   `/app/output/manuscript/` (or assembles `main.tex` from material with
   `% @source` markers), applies the **safe deterministic repair pass**, then
   runs all 17 checks, the task-requirement checklist, provenance and compile.
   Repairs are recorded in `result.json.repairs.records` and in
   `change_records`; nothing uncertain is edited.
2. **Read the measured result.** Open `/app/output/summary.md` and
   `result.json`: `status`, `status_reason`, `task_requirements` (met/unmet),
   `repairs`, `structural.checks`, `suggested_fixes`. The summary ends with
   **"Remaining work to complete (unmet requirements)"** whenever an explicit
   task requirement is still unmet.
3. **Complete the deliverable in `/app/output/manuscript/` (never `/input`).**
   This is the part the Agent does that no script can: using ONLY the supplied
   material (quotes/locators in `provenance.json` or `% @source` markers), write
   the missing scientific content — missing required sections/abstract text,
   the requested equation (`equation`/`align` with `\label` and `\ref`), the
   requested table (`table` float + `tabular` + `\caption` + `\label`, no
   `\resizebox` scaling), `\cite{<bib-key>}` at the claims that the cited work
   supports (keys must exist in the `.bib`), or a bilingual abstract. Never
   invent numbers or references; every new paragraph gets
   `% @source <locator> :: <verbatim quote>` or a claim entry. Re-run the
   pipeline: the existing output manuscript is preserved and the change diff is
   recorded. Use `--refresh-manuscript` only for a clean reset from `/input`.
4. **Bind tricky units with claims or markers.** For paraphrased/new text,
   either add `% @source <locator> :: <verbatim quote>` before the unit or write
   `/app/work/latex-claims.json` (or pass `--claims`) with `unit_id`, `locator`
   and an exact short `quote`. Rejected claims/markers become attributed
   abstentions and never become evidence.
5. **Check numbers against material.** Every numeric token in a body/float unit
   is compared with material/bib sources; unsupported numbers are listed in
   `provenance.unsupported_numbers` and abstained. Fix or confirm them against
   the supplied material — never invent a value.
6. **Compilation is measured, not assumed.** If the runtime has a TeX engine the
   pipeline compiles (up to `max_compile_passes` passes, bibliography pass when
   needed) and records return codes, log errors (primary + cascade), packages
   and reproducibility. If no engine exists it reports
   `toolchain_unavailable` / `verified_by: static_structural_only` and claims no
   PDF. Do not write "compiled" when `compile.claims_compiled_pdf` is false.
7. **Finish the loop.** Iterate steps 3–6 until: every `task_requirements` entry
   is `met`, `structural.suggested_fixes` has no unmet/major item left, and
   `result_check.py` `verdict` is `pass` (inspect any `failed`). A `review`
   verdict or `needs_review` status is a to-do list, not a refusal.

## 4. Output contract (`/app/output`)

| file | content |
|-|-|
| `result.json` | `case_id`, `status` (one of 5 declared values), `status_reason`, `summary`, `summary_markdown`, `manuscript`, `provenance`, `evidence` (incl. `pdf_extractions`), `structural` (checks, `tables`, `math`, `suggested_fixes`), `task_requirements`, `repairs`, `compile`, `reproducibility`, `change_records`, `uncertainties`, `abstentions`, `decisions`, `limitations`, `measured`, `artifacts`, `contract_fields_declared/filled`, and every field declared by `output_contract` |
| `summary.md` | human-readable measured summary (status, compile, provenance, check table, suggested fixes, abstentions, artifacts) |
| `structural-report.json` | all checks C01–C15, P01, K01 with issues/locations/bases, `tables`, `math` |
| `provenance.json` | source units, unit bindings with verified quotes, markers, claims, unsupported numbers, change records |
| `compile-report.json` | toolchain discovery, engine/version, passes, errors with primary/cascade + class, warnings, log/package extract, PDF magic/sha, reproducibility |
| `changes.json` | build action, source map, change records (copied/assembled/added/removed/modified) |
| `manuscript/` | editable LaTeX source tree (`main.tex` or copied input `.tex`, `.bib`, template files) |

`result.json` keys: `manuscript.path`, `manuscript.files`, `documentclass`,
`sections[]`; `provenance.units_total/units_bound/coverage/material_coverage/
units[]/unsupported_numbers[]`; `structural.checks[]`, `structural.tables[]`,
`structural.math`; `task_requirements[]`
(`requirement_id, kind, requirement, source_locator, source_quote, status
(met|unmet|not_applicable|unverifiable), evidence, enforced_by, severity,
remediation`); `repairs` (`enabled, applied, rules, records[], skipped[]`);
`compile.status`; `uncertainties[]`; `abstentions[]`; `decisions[]`; `measured`
counts that equal the real arrays (incl. `requirements`,
`requirements_met/unmet`, `repairs`, `tables`, `math_environments`);
`artifacts` with bytes/sha256 of every written file (except `result.json`
itself, marked `self: true`). Declared `output_contract` fields
are mapped through `resources/latex-policy.json -> contract_field_map` with
keyword fallbacks; an unmatched field is still present with a summary pointer
and a `CONTRACT_FIELD_UNMAPPED` decision (never dropped).

## 5. Non-negotiable evidence and honesty rules

- Every check/decision/abstention/issue carries an attributed basis
  `{field, offending_value, limit}`. A finding without a basis is a bug.
- Every provenance binding must be a verbatim (whitespace-normalised) quote
  from the declared source locator, with length in
  `[min_quote_chars, max_quote_chars]`; `result_check.py` re-verifies quotes
  against freshly parsed `/input`.
- Material/bib bindings are preferred over draft bindings for numbers;
  `material_coverage` is the effective provenance threshold when material
  exists.
- Never fabricate a PDF, a toolchain, a package version, a benchmark score or
  a scientific value. `compile.status=compiled` requires a real engine return
  code 0, no parsed errors, and a `%PDF-` magic header; otherwise status is
  `compile_failed` or `toolchain_unavailable`.
- Missing required elements are exported as abstentions (critical -> status
  `insufficient_evidence`), never as a refusal path or non-zero exit.
- No fail-closed flags; the entry points always exit 0.
- Deterministic repairs are minimal and recorded: every edit is a
  `change_records` entry (`kind: repaired`) with rule, target and line, and the
  line-level diff against `/input` is also recorded. Uncertain defects (missing
  required content not present in material, ambiguous ref/cite matches, brace
  errors, duplicate labels, wrong numbers) are never auto-edited — they stay in
  `suggested_fixes` / `task_requirements` / abstentions for the Agent.
- No timestamps or durations in persisted results; same input + same toolchain
  state yields byte-identical `result.json`.

## 6. Published constants (single source: `resources/latex-policy.json`)

Every threshold used by the scripts lives in `resources/latex-policy.json`.
This table mirrors it; `scripts/precheck.py` reports drift.

<!-- CONSTANTS-TABLE -->
| constant | value |
|-|-|
| `max_files` | 50 |
| `max_file_bytes` | 500000 |
| `max_total_bytes` | 2000000 |
| `max_input_files` | 200 |
| `max_input_bytes` | 8000000 |
| `max_tex_files` | 40 |
| `max_source_chars` | 1500000 |
| `max_sections` | 300 |
| `max_labels` | 2000 |
| `max_refs` | 5000 |
| `max_citations` | 3000 |
| `max_bib_entries` | 2000 |
| `max_floats` | 500 |
| `max_units` | 2000 |
| `max_evidence_per_unit` | 8 |
| `min_quote_chars` | 4 |
| `max_quote_chars` | 600 |
| `min_provenance_match_chars` | 12 |
| `min_provenance_match_chars_cjk` | 8 |
| `max_claims` | 5000 |
| `max_change_records` | 500 |
| `min_provenance_coverage` | 0.6 |
| `max_compile_passes` | 3 |
| `compile_timeout_s` | 60 |
| `compile_total_budget_s` | 150 |
| `max_log_bytes` | 1000000 |
| `max_stdout_chars` | 20000 |
| `version_probe_timeout_s` | 5 |
| `max_suggested_fixes` | 100 |
| `max_findings_per_check` | 50 |
| `precheck_budget_ms` | 1000 |
| `resource_scale` | 3.0 |
| `resource_wall_limit_s` | 60.0 |
| `resource_rss_limit_mib` | 512.0 |
| `example_units_baseline` | 9 |
| `max_table_width_pt` | 469.0 |
| `max_requirements` | 50 |
| `max_pdf_pages` | 200 |
| `min_pdf_text_chars` | 200 |
| `max_float_items` | 500 |
| `status_count` | 5 |
| `compile_status_count` | 4 |
| `check_status_count` | 3 |
| `severity_count` | 4 |
| `check_count` | 17 |
| `section_level_count` | 7 |
| `citation_command_count` | 15 |
| `ref_command_count` | 9 |
<!-- /CONSTANTS-TABLE -->

## 7. Exception handling (see `resources/failure-policy.md`)

| situation | behaviour |
|-|-|
| `/input` missing/empty | status `unable_to_judge`; result/summary still written; exit 0 |
| malformed JSON / binary file | skipped with warning; remaining material still parsed |
| no `.tex` and no material | status `unable_to_judge`; `NO_TEX_OR_MATERIAL` decision |
| required field/section missing | critical abstention (`missing_required_field:*` / `missing_required_section:*`), status `insufficient_evidence` |
| missing package / class / font / permission | compile errors classified (`missing_package`, `missing_class`, `missing_font`, `permission_denied`), first error primary, later errors cascade |
| no TeX engine | `compile.status=toolchain_unavailable`, `verified_by=static_structural_only`, no PDF claim |
| PDF without a text layer / unmapped fonts / extraction below `min_pdf_text_chars` | kept as graphic with a warning in `evidence.pdf_extractions`; never guessed or OCR-faked |
| safe repair not determinable (ambiguous ref/cite, missing content absent from material) | left untouched; reported in `repairs.skipped` / `suggested_fixes` / `abstentions` |
| explicit task requirement unmet (equation/table/figure/citation/bibliography/bilingual/field/section/file) | C15 `review` + major issue + remediation; status `needs_review` (or higher-priority abstention status) |
| tabular row wider than the column spec / fixed widths above guard / `\resizebox` table | C11 major (row too wide, width overflow) or minor (`\resizebox` scaling) with line location |
| math environment with several labels or `\label` inside starred math | C04 minor issue with location and suggestion |
| compile failure | `compile.status=compile_failed`, `primary_error` with file:line/class, status `needs_review` |
| invalid marker/claim | rejected with `marker_rejected:*` / `claim_rejected:*` abstention + decision |
| unsupported number | `unsupported_number` abstention + uncertainty; P01 review |
| missing bib/graphic/include/cycle | C10/C11/C12 review issues with locations and suggestions |
| query/feature absent | limitation stated; never invented |

## 8. Self-check before finishing a case

```bash
python3 /skills/weekly-skill/scripts/precheck.py --json          # install + constants drift (<1 s)
python3 /skills/weekly-skill/scripts/self_test.py --json         # deterministic unit/integration suite
python3 /skills/weekly-skill/scripts/resource_guard.py --json    # ~3x example workload guard
python3 /skills/weekly-skill/scripts/result_check.py --json      # read-back of the current result
```

Checklist for the Agent after a case run:

- [ ] `result.json` exists with every declared `output_contract` field and `case_id`.
- [ ] `status` is one of `verified_compiled`, `verified_static`, `needs_review`,
      `insufficient_evidence`, `unable_to_judge`.
- [ ] `compile.status` matches reality; never claim a PDF when
      `compile.claims_compiled_pdf` is false.
- [ ] Every check status is `pass/review/abstain`; major findings are fixed or
      reported honestly; `suggested_fixes[]` consulted.
- [ ] `provenance` lists unit bindings with verified quotes; unsupported numbers
      are resolved or reported as abstentions.
- [ ] `change_records` explain copied/assembled/edited files.
- [ ] `abstentions[]` and `uncertainties[]` explain missing/conflicting items.
- [ ] every explicit `task_requirements` entry is `met`; unmet entries were
      completed from the supplied material (or honestly report why not).
- [ ] `repairs.records` were reviewed; nothing surprising was auto-edited (use
      `--no-repair` + manual edits if a repair is wrong).
- [ ] every table row matches its column spec, fixed widths fit the guard, and
      no table is scaled with `\resizebox`.
- [ ] `result_check.py` `verdict` is `pass` (or inspect every entry in `failed`).

## 9. Limitations (honest scope)

- This is a lightweight deterministic LaTeX structural analyzer, **not a full TeX macro expander**: it parses structure, commands, environments, braces,
  math delimiters, labels/refs/citations/bibliography/floats/includes and
  template class declarations; it does not expand macros, evaluate TeX
  conditions, or render layout.
- When no TeX engine is on PATH, verification is static only; no PDF is
  produced and no compilation success is claimed.
- Source locators are organiser-provided JSON pointers, file line ranges or
  `.bib` fields; there are no PDF page numbers in this package.
- Automatic provenance requires verbatim spans >= `min_provenance_match_chars`
  (CJK: `min_provenance_match_chars_cjk`); paraphrases/math-only blocks remain
  unmapped abstentions until a verified claim or `@source` marker is supplied.
- Tables are checked structurally, not rendered: tabular column count vs cells
  per row, numeric width sum vs `max_table_width_pt` (symbolic widths such as
  `\linewidth` are not summed), and `\resizebox` wrapping. Actual visual
  overflow/clipping is not measured.
- Math structure checks cover math-environment balancing, numbered equations
  with at most one label, and starred environments without `\label`; symbol
  semantics, superscript correctness, units and theorem environments are not
  judged automatically.
- PDF material extraction has no OCR: a scanned PDF or a font without a usable
  encoding yields no text and stays a graphic with a warning; PDF locators are
  line ranges in the extracted text (with `=== page N ===` markers), not
  original page coordinates. Tables/equations inside a PDF are plain text
  lines, not reconstructed structures.
- Deterministic repairs are intentionally conservative and only cover the rules
  listed in section 11; completeness of scientific prose, argument quality and
  sub-editing remain the Agent's job (guided by `task_requirements` and
  `suggested_fixes`).
- Official fixed cases, whiteboards, model A/B runs and official scores are
  provided by the platform and are not fabricated here.
- The bundled A/B (`scripts/ab_harness.py`, `examples/illustrative/ab.json`) is
  an illustrative deterministic scripted comparison, not a model run and not an
  official score.
- Template compliance checks the class declaration and supplied template
  files; journal-specific full layout rules are not exhaustively encoded.

## 10. Resources

| path | content |
|-|-|
| `resources/latex-policy.json` | single constant source: limits, statuses, check catalog, section/engine mappings, error rules, contract map, A/B rubric |
| `resources/protocol.md` | step-by-step method (inventory -> build -> analyze -> provenance -> compile -> read-back) |
| `resources/structural-checks.md` | C01–C15, P01, K01 definitions, repair rules, status semantics, finding shapes |
| `resources/failure-policy.md` | status ladder, failure table, abstention policy, compile-error classes |
| `scripts/texcore.py` | policy loader, attributed decision/basis, comment/mask helpers, brace/command parsing, BibTeX parser, input discovery, case hints |
| `scripts/tex_analyze.py` | LaTeX structural analyzer, 14 C-checks, table structure parser (`structural.tables`) and math structure parser (`structural.math`) |
| `scripts/tex_provenance.py` | source units (JSON pointers/line ranges/bib fields), verbatim auto-binding, explicit markers, claims ledger, number grounding, change diff, P01 |
| `scripts/tex_build.py` | copy input `.tex` tree or assemble from material (JSON/markdown/text/PDF-extracted) with `@source` markers; template class handling; copies supplied `.bib` and adds `\\bibliography`/`\\nocite{*}` when there is no in-text cite yet |
| `scripts/tex_complete.py` | safe deterministic repair pass (environments, template class, label/citation inference, fill required front matter/sections from material) + `task_requirements` checklist and C15 |
| `scripts/tex_pdf.py` | PDF text extraction for source material (`pdftotext` when present, else pure-Python text-layer reader; no OCR, honest warnings) |
| `scripts/tex_compile.py` | toolchain discovery/version probe, engine choice, bounded multi-pass compile, log parsing/error classes, primary/cascade, PDF magic check, K01 |
| `scripts/latex_pipeline.py` | one-command entry point writing all outputs and `result.json` |
| `scripts/result_check.py` | advisory read-back (schema, bases, measured counts, hashes, quote re-verification, compile honesty) |
| `scripts/precheck.py`, `self_test.py`, `resource_guard.py`, `ab_harness.py`, `validate_package.py` | fast install check, deterministic test suite, ~3x resource guard, illustrative same-input A/B, package audit + MANIFEST |
| `tests/fixtures.py`, `run_tests.py`, `case_shape_matrix.py`, `gap_matrix.py` | synthetic fixtures, CLI integration suite, 14-shape matrix, statement gap matrix |
| `examples/` | synthetic illustrative inputs/expected outputs (EX01 valid, EX02 defective), minimal example, illustrative A/B |
| `README.md`, `METHOD.md`, `SUBMISSION.md`, `VALIDATION.md` | usage, method/output contract, submission narrative, validation receipts |

## 11. Innovation (what a base agent does not get)

1. **Toolchain-honest compile state**: real engine detection + bounded
   multi-pass compile + `%PDF-` magic verification; when absent, an explicit
   `toolchain_unavailable` / `static_structural_only` report instead of a
   fabricated "compiled" claim.
2. **Quote-verified provenance with material coverage**: every unit mapped to
   a locator with a verbatim quote; explicit markers and a claims ledger are
   verified with the same rule; numbers are grounded in material/bib sources;
   unsupported numbers become abstentions.
3. **Root-cause error triage**: real `.log` parsing classifies missing
   package/class/font, undefined control sequence, math errors, runaway
   arguments and permission issues; the first error is primary and later errors
   are marked cascade so repair starts at the root cause.
4. **Deterministic completion + requirement checklist**: a safe repair pass
   (recorded, idempotent) closes environments, adopts the supplied template
   class, infers uniquely-matchable labels and citation keys, and fills missing
   required front matter/sections from the supplied material with verified
   `@source` markers; explicit task requirements become a met/unmet checklist
   (C15) driving the Agent's remaining edits instead of vague advice.
5. **Table and math structure diagnostics**: tabular cell count vs column spec,
   fixed-width overflow against the text-width guard, `\resizebox` scaling, and
   numbered-equation label hygiene — deterministic findings with file:line.
6. **PDF source material**: a supplied paper PDF is read as material (text
   layer, `pdftotext` or pure-Python), so provenance and assembly work without
   an external parser; no text layer is reported honestly, never guessed.
7. **Deterministic structural catalogue with attributed bases**: labels/refs/
   citations/bibliography/floats/includes/hierarchy/template checks plus
   suggested fixes with file:line; every check/decision/abstention carries
   `{field, offending_value, limit}` and is re-verified by read-back.
