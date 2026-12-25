# Method and output contract

This document describes how `latex_pipeline.py` works and what every output
byte means. All thresholds come from `resources/latex-policy.json`
(single constant source); every decision carries
`{field, offending_value, limit}`.

## 1. Inventory

`texcore.discover_input()` walks `/input` (regular files only, bounded by
`max_input_files`/`max_input_bytes`/`max_source_chars`), classifies each file as
`case`, `task`, `tex`, `bib`, `template`, `material`, `graphic`, `binary` or
`other`, and reads UTF-8 text (binary/unreadable files are recorded and
skipped). It parses `case.json` for `case_id` and `output_contract` field names
(schema/object/list/required/properties forms) and reads `task.md`.

Requirements are extracted conservatively:

- `required_fields`: `title`, `author` defaults; explicit
  `case.json.required_fields`; or task trigger clauses ("必须包含", "must
  include", ...) that mention abstract/keywords.
- `required_sections`: explicit `case.json.required_sections`; or trigger
  clauses naming Introduction/Methods/Results/Discussion/Conclusion.
- template class: explicit hint or a supplied `.cls`'s `\ProvidesClass`.

## 1b. PDF source material

If `/input` contains `.pdf` files, `tex_pdf.extract_text()` tries `pdftotext`
(poppler, `-layout -enc UTF-8`) when it is on PATH, else a small pure-Python
reader (indirect objects, FlateDecode content streams, `Tj`/`TJ` strings,
`Td/TD/T*/ET` newlines). A PDF whose extracted text is at least
`min_pdf_text_chars` and has an unmapped-glyph ratio <= 0.15 is classified as
`material`; the extracted text carries `=== page N ===` markers and provenance
locators are line ranges of that text. Otherwise the PDF stays a `graphic`
with an honest warning in `inventory.pdf_extractions` (no OCR is attempted).
Plain-text/PDF material with numbered or named headings ("Abstract",
"1 Introduction", "2 Methods", "3 Results", "4 Conclusion", "References", and
Chinese equivalents) is split into sections; the "Abstract" block becomes the
material abstract. Extraction method, pages, chars and unmapped ratio are
recorded in `result.json.evidence.pdf_extractions`.

## 2. Build or preserve the editable manuscript

`tex_build.build_manuscript()`:

- If `/app/output/manuscript` already has `.tex`, it is **preserved** (Agent
  edits are never overwritten) and the source map is restored from
  `/app/work/manuscript-build.json`.
- Else if `/input` has `.tex`, all `.tex/.bib/.cls/.sty/.bst` files are copied
  verbatim preserving relative paths; each copy is a `copied` change record.
- Else if material exists, `main.tex` is assembled: title/authors/abstract/
  keywords/sections from `material.json` (or markdown `#` headings), references
  turned into `references.bib` when a reference list is supplied, every
  paragraph preceded by `% @source <locator> :: <quote>`. A supplied `.cls`
  is used as documentclass and copied; otherwise `article` is used and recorded
  as `DEFAULT_DOCUMENTCLASS_USED`. CJK content in the default article adds
  `\usepackage{ctex}` and records `CJK_PACKAGE_ADDED`.
- `--refresh-manuscript` clears the output tree and rebuilds from `/input`.

## 2c. Deterministic repair and completion (`tex_complete.py`)

Before analysis, `repair_manuscript()` applies only safe, mechanically
determinable repairs to the output tree (default ON; `--no-repair` disables;
idempotent) and records each as a `change_record` (`kind: repaired`) plus
`result.json.repairs`:

| rule | condition | edit |
|-|-|-|
| `close_unclosed_envs` | `\begin{env}` open when a section/bibliography/`\end{document}` boundary (or EOF) is reached | insert `\end{env}` lines (LIFO) at that boundary |
| `append_end_document` | `\begin{document}` without `\end{document}` | append `\end{document}` at EOF |
| `switch_documentclass` | a supplied `.cls` `\ProvidesClass` differs from `\documentclass` | switch class, keep options |
| `define_keywords_command` | `\keywords{...}` is used but no `\providecommand`/`\newcommand`/`\def` (or template) defines it | insert a `\providecommand{\keywords}` definition before `\begin{document}` (no-op if a class/package already defines it) |
| `fix_ref_case` | `\ref` target casefold-identical to exactly one declared label | rewrite the target |
| `infer_section_label` | `\ref{sec:slug}` and exactly one unlabeled section whose title matches the slug | insert `\label{sec:slug}` after the heading |
| `fix_citation_key` | `\cite` key within ratio >= 0.85 of exactly one `.bib` key | rewrite the key |
| `fill_title/author/abstract/keywords_from_material` | required field missing and supplied material has it | insert it with a verified `% @source` marker |
| `fill_required_section_from_material` | required section missing and a matching material section exists | insert `\section{...}` + paragraphs with `% @source` markers at canonical position |

Anything ambiguous or absent from the material is never edited; it stays in
`repairs.skipped`, `suggested_fixes`, `task_requirements` and abstentions.

## 2d. Task requirement checklist (`tex_complete.evaluate_requirements`)

Sentences in `task.md` and `case.json` task strings are matched for requirement
cues (must/include/contain/provide/add/write/ensure/... and Chinese cues) plus
artifact terms (equation/formula, table/tabular, figure, citation, bibliography,
bilingual), field declarations (abstract/keywords), canonical section names and
`\ref`/`\cite` resolver clauses. Declared `required_fields`,
`required_sections` and `required_files` are included too. Each entry in
`result.json.task_requirements` has `requirement_id, kind, requirement,
source_locator, source_quote, status (met|unmet|not_applicable|unverifiable),
evidence, enforced_by, severity, remediation`. Entries already enforced by
C05/C06/C08/C09/C13 are marked with `enforced_by` and not double-counted; the
rest are enforced by check C15: unmet items become major C15 issues, suggested
fixes, and `needs_review`.

## 3. Structural analysis

`tex_analyze.analyze()` expands `\input`/`\include`/`\subfile` in order (with
cycle/missing detection), strips comments (preserving line numbers), masks
verbatim bodies, and extracts:

- preamble: documentclass/options, packages, `\title`, `\author`, `\date`,
  abstract environment, keywords command/environment;
- section tree and levels from `section_commands`;
- labels, ref commands (`\ref`, `\eqref`, `\autoref`, `\cref`, ...), citation
  commands (including optional args), `.bib` entries (nested-brace parser) and
  inline `\bibitem`s, bibliography references;
- floats (`figure`/`table` and starred) with placement, caption, label,
  graphics, tabular/resizebox flags; graphics resolution against manuscript
  tree and input root;
- placeholders (TODO/FIXME/XXX/empty cite/ref), include records, per-file
  environment stacks, brace and math delimiter balance.

It also parses tabular blocks (declared column count from the column spec,
cells per row including `\multicolumn` spans, numeric `p{}/m{}/b{}` width sum
against `max_table_width_pt`, `\resizebox` wrapping, enclosing table float) into
`structural.tables`, and math environments (numbered/starred, labels, inline and
display counts) into `structural.math`.

Then it evaluates the 17 checks defined in `resources/structural-checks.md`
(C01–C15, P01, K01).
Findings are advisory: `suggested_fixes[]` proposes concrete repairs with
file:line and basis, but no automatic edit is made to the manuscript.

## 4. Provenance and change records

`tex_provenance.build_provenance()` builds source units:

- JSON strings with JSON-pointer locators (`rel#/path/index`);
- text/markdown/tex paragraphs with line-range locators (`rel#Lx-Ly`);
- `.bib` field values with field locators (`rel#key.field`).

For each manuscript unit (headings, blank-line-delimited paragraph/equation/
float blocks):

1. explicit `% @source <locator> :: <quote>` markers are verified verbatim in
   the declared locator (invalid marker -> `marker_rejected:*` abstention);
2. otherwise the longest common normalised substring with a source unit is
   found via n-gram index + `difflib.SequenceMatcher`; a binding is accepted
   only if the quote (after whitespace normalisation) is at least
   `min_provenance_match_chars` (or `_cjk`) and re-verifies in the locator;
3. a verified Agent claims ledger (`work/latex-claims.json` or `--claims`)
   adds verified bindings; invalid claims are rejected (`claim_rejected:*`).

Bindings are sorted so material/bib sources come before the input draft.
`material_coverage` is `units with a verified material/bib binding / units`;
`effective_coverage` uses it when material sources exist. Numbers in body/float
units must occur in a material/bib quote or source text, else they enter
`unsupported_numbers[]` and an `unsupported_number` abstention.

`change_records` are produced by diffing each output text file against its
input original with `difflib.SequenceMatcher` on lines (added/removed/modified
with line ranges), in addition to file-level copied/assembled/created records.

## 5. Compilation and reproducibility

`tex_compile.compile_manuscript()`:

- probes `pdflatex`, `xelatex`, `lualatex`, `latexmk`, `tectonic`,
  `bibtex`, `biber` with `shutil.which` and `--version`;
- chooses an engine from package/CJK hints (`fontspec`, `xeCJK`, `ctex`,
  `polyglossia`, `luatexja`; CJK text) then policy preference order;
- if none: `toolchain_unavailable`, `verified_by=static_structural_only`,
  `compiled=false`, `claims_compiled_pdf=false`;
- if present: copies the manuscript tree and graphics into
  `work/compile/`, runs up to `max_compile_passes` passes within per-pass
  `compile_timeout_s` and total `compile_total_budget_s`, runs `bibtex`/`biber`
  after pass 1 when citations and the tool exist, parses the real log:
  - errors from `file:line: message` and `! message` + `l.N` forms; first error
    primary, later ones cascade;
  - classes from `compile_error_rules` (missing_package, missing_class,
    missing_font, undefined_control_sequence, math_error, runaway_argument,
    missing_file, citation_undefined, reference_undefined, permission_denied);
  - warnings (undefined refs/citations, package warnings, missing packages/
    fonts), package versions (`Package: name version`), documentclass;
- `compiled` requires final return code 0, no parsed errors, no timeout, and a
  PDF whose header is `%PDF-`; the PDF stays in `work/compile/` (output source
  tree stays text-only).

`reproducibility` records engine, version, command shape, passes, bibliography
tool, documentclass, packages from the log, platform and log sha256.

## 6. Output contract and status

`result.json` always contains all `result_required_fields` plus every field
declared by `output_contract` (mapped via `contract_field_map` and keyword
fallbacks; unmatched names still get a summary pointer and a
`CONTRACT_FIELD_UNMAPPED` decision). `measured` counts are computed from the
written arrays, not hard-coded. `artifacts` records bytes/sha256 for every
output file (except `result.json` itself, marked `self: true`).

Status ladder: `unable_to_judge` -> `insufficient_evidence` (critical
abstentions) -> `needs_review` (major findings, including unmet C15 task
requirements, or compile_failed) -> `verified_compiled` (compiled) ->
`verified_static` (all checks pass, toolchain_unavailable/not_attempted). Missing elements are exported as
abstentions; the entry point always exits 0.

`result_check.py` re-verifies: required fields, status/case_id, attributed
bases on decisions/checks/abstentions, well-formed change records, well-formed
`task_requirements` and `repairs` records, measured == real arrays (including
requirements/repairs), artifact bytes/sha256, manuscript existence, provenance
quotes re-checked against freshly parsed input, compile honesty rules,
structural report mirror, contract fields and check-catalog presence. It returns a
`verdict` (`pass`/`review`) and `failed[]`, always exit 0.

## 7. The analyzer is not a full TeX macro expander

Structural analysis is deliberately lightweight and deterministic: it does not
execute TeX macros, expand `\newcommand`, evaluate conditionals, resolve
bibliography styles, or measure rendered layout. When no TeX engine exists the
result explicitly says `static_structural_only`; when an engine exists the real
compile log is the authority for build success. This boundary is stated in
`SKILL.md` and `SUBMISSION.md`.

## Determinism

No timestamps, durations or random values are written into `result.json` or
artefacts. Resource-guard wall/RSS numbers live only in the separate
validation receipt. Two runs on the same input and toolchain state produce
byte-identical `result.json` (checked by `self_test.py`).
