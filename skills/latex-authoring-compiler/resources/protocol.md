# Protocol — LaTeX manuscript revision with provenance and honest compilation

This Skill is deterministic and uses the Python standard library only. It never
runs network calls and never edits `/input`. All thresholds come from
`resources/latex-policy.json` (single constant source).

## 0. Inputs and runtime paths

| path | role |
|-|-|
| `/input/case.json` | case metadata: `case_id`, optional `required_fields`, `required_sections`, `output_contract` field names |
| `/input/task.md` | task constraints (trigger clauses such as "must include" are parsed for required fields/sections) |
| `/input/*.tex` | editable manuscript (single main file or multi-file with `\input`/`\include`/`\subfile`) |
| `/input/*.bib` | bibliography database(s) |
| `/input/*.cls`, `*.sty`, `*.bst` | optional template files (copied into the editable tree) |
| `/input/material.json`, `*.md`, `*.txt`, other `*.json` | source material for provenance binding |
| `/input/*.pdf` | source material when a text layer is extractable (line-range locators in the extracted text); otherwise kept as a graphic with a warning |
| `/input/*.{png,jpg,jpeg,pdf,eps,svg}` | graphics referenced by floats (resolved from input; not copied into the text tree) |
| `/app/work/` | work artefacts (`inventory.json`, `manuscript-build.json`, `claims-used.json`, `readback.json`, `compile/`) |
| `/app/output/` | deliverables (`result.json`, `summary.md`, `structural-report.json`, `provenance.json`, `compile-report.json`, `changes.json`, `manuscript/`) |

## 1. Inventory

`discover_input()` classifies every regular file under `/input` (UTF-8 text
read up to the policy budget; binary and unknown files are recorded and
skipped), parses `case.json` (`case_id`, `output_contract` field names),
reads `task.md`, and extracts declared requirements (`required_fields`,
`required_sections`, template class). If `case.json` is absent, `case_id`
falls back to the input directory name.

## 2. Build or preserve the editable manuscript

1. If `/app/output/manuscript/` already contains a `.tex` file, it is
   **preserved** (Agent edits are never overwritten). Re-run with
   `--refresh-manuscript` to rebuild from `/input`.
2. If `/input` has `.tex` files, all `.tex`, `.bib`, `.cls`, `.sty`, `.bst`
   text files are copied verbatim into `/app/output/manuscript/` preserving
   relative paths; each copy is recorded in `change_records`.
3. If `/input` has no `.tex` but has material, a minimal editable `main.tex`
   is assembled:
   - title/authors/abstract/keywords/sections/references are taken from
     `material.json` (or markdown headings/paragraphs),
   - each paragraph gets a provenance marker
     `% @source <locator> :: <verbatim quote>`,
   - default `\documentclass{article}` is recorded as an explicit
     `DEFAULT_DOCUMENTCLASS_USED` decision; a supplied `.cls` is used instead
     when present,
   - CJK content adds `\usepackage{ctex}` in the generated default preamble
     (recorded as `CJK_PACKAGE_ADDED`).

## 2b. Deterministic repair and completion

`tex_complete.repair_manuscript()` runs on the output manuscript tree before
analysis (default ON, disable with `--no-repair`). Only mechanically
determinable repairs are applied and every one is recorded:

- unclosed environment -> `\end{env}` inserted before the next section /
  bibliography / `\end{document}` boundary or at EOF (LIFO order);
- `\begin{document}` without `\end{document}` -> appended at EOF;
- supplied `.cls` class differs from `\documentclass` -> switched (options kept);
- `\ref` target casefold-identical to one declared label -> rewritten;
- `\ref{sec:slug}` with a unique unlabeled section whose title matches the slug
  -> `\label{sec:slug}` inserted after the heading;
- `\cite{key}` with a unique close `.bib` key (ratio >= 0.85) -> rewritten;
- missing required title/author/abstract/keywords/sections that exist in the
  supplied material -> inserted with `% @source <locator> :: <quote>` markers.

Anything ambiguous, or content that is not present in the supplied material,
is left untouched and reported in `repairs.skipped` / `suggested_fixes` /
`task_requirements`. The pass is idempotent (a second run changes nothing).

## 2c. Task requirement checklist (C15)

`tex_complete.evaluate_requirements()` reads `task.md` sentences and
`case.json` task/instruction strings, matches requirement cues
(must/include/contain/provide/add/write/... plus Chinese cues) with artifact
terms (equation/formula, table/tabular, figure, citation, bibliography,
bilingual) and field/section/file declarations. Each requirement becomes a
record in `result.json.task_requirements` with `status`
(met/unmet/not_applicable/unverifiable), `evidence` (measured counts),
`source_locator`, `source_quote`, `enforced_by` (C15, or C05/C06/C08/C09/C13
when that check already enforces it) and `remediation`. Unmet C15 requirements
raise a major C15 issue, a `suggested_fixes` entry and `needs_review`. The
Agent completes them from the supplied material (never invents values), then
re-runs the pipeline until every requirement is `met`.

## 3. Deterministic structural analysis

`tex_analyze.analyze()` parses the manuscript tree and expands
`\input`/`\include`/`\subfile` in document order. It extracts documentclass,
packages, title/author/abstract/keywords, section hierarchy, labels,
references, citation commands, `.bib` entries, floats and captions,
`\includegraphics` targets, placeholders and template files, plus table
structure (`structural.tables`) and math environments (`structural.math`).
Checks C01–C15 are defined in `resources/structural-checks.md`; every check and issue carries
an attributed basis `{field, offending_value, limit}`. Findings never abort the
run; they are reported in `structural-report.json`, `result.json` and
`summary.md`, and mechanical suggestions appear in `suggested_fixes[]`
(not applied silently).

## 4. Provenance binding

Source units are built from the supplied material:

- JSON strings -> JSON-pointer locators (`material.json#/sections/0/paragraphs/1`);
- text/markdown/tex paragraphs -> line-range locators (`notes.md#L3-L7`);
- `.bib` fields -> field locators (`references.bib#key.title`);
- PDF-extracted text -> line-range locators (`paper.pdf#L12-L18`), where the
  text has `=== page N ===` markers; extraction method/pages/chars are recorded
  in `evidence.pdf_extractions`.

Each manuscript unit (heading, paragraph block, equation block, float block)
is bound in two possible ways:

1. **Explicit marker** (highest priority):
   `% @source <locator> :: <quote>` immediately before the unit. The quote must
   be a verbatim (whitespace-normalised) substring of the declared source unit
   and respect `min_quote_chars`/`max_quote_chars`. Invalid markers are
   rejected with an abstention (`marker_rejected:*`).
2. **Automatic verbatim span**: the longest common normalized substring
   between the unit's plain text and a source unit must be at least
   `min_provenance_match_chars` (or `min_provenance_match_chars_cjk` for CJK).
   Matched quotes are re-verified as verbatim substrings of the source unit.

Bindings from material/bib sources are sorted before bindings from the input
draft. `coverage` counts any verified source binding; `material_coverage`
counts only material/bib bindings, and is the effective coverage when material
sources exist.

**Claims ledger (optional, Agent-authored)**: write
`/app/work/latex-claims.json`:

```json
{"claims": [
  {"unit_id": "U003",
   "locator": "material.json#/sections/1/paragraphs/0",
   "quote": "exact short quote copied from that source unit"}
]}
```

or pass `--claims <path>`. `unit_id` may be omitted if `text` appears in the
target unit. Every claim is verified independently; failures become
`claim_rejected:*` abstentions and `CLAIM_REJECTED` decisions, never silent
edges.

**Numbers**: numeric tokens in headings are ignored; every number in a body or
float unit must appear in a verified material/bib binding quote or anywhere in
the material/bib source text, otherwise it is recorded in
`unsupported_numbers[]` and as an `unsupported_number` abstention. When no
material/bib source exists, grounding falls back to all supplied sources and
the limitation is stated.

**Change records**: output files are diffed against their input originals
(`difflib.SequenceMatcher`), recording added/removed/modified blocks with line
ranges and basis; assembled files record created/assembled records.

## 5. Honest compilation

`tex_compile.compile_manuscript()` probes `pdflatex`, `xelatex`, `lualatex`,
`latexmk`, `tectonic` (and `bibtex`/`biber`) via `shutil.which` plus
`--version`. Engine choice prefers a package/CJK hint (e.g. `fontspec`, `ctex`,
CJK text -> `xelatex`) then the policy preference order.

- If no engine exists: `compile.status = toolchain_unavailable`,
  `verified_by = static_structural_only`, `compiled = false`,
  `claims_compiled_pdf = false`. The result is `verified_static` when all
  structural checks pass. No PDF is produced or claimed.
- If an engine exists: the manuscript tree is copied to
  `/app/work/compile/` (with graphics from `/input`), compiled for up to
  `max_compile_passes` passes within `compile_timeout_s` per pass and
  `compile_total_budget_s` total; `bibtex`/`biber` runs when citations exist
  and the tool is available. `compiled` is true only when the final return
  code is 0, no errors were parsed and the produced file starts with `%PDF-`.
  The PDF stays in `/app/work/compile/` (output source tree remains text only).
- Errors from the real log are classified with `compile_error_rules`
  (missing package/class/font, undefined control sequence, math error, runaway
  argument, missing file, permission denied, undefined citation/reference).
  The first error is marked `primary: true`; later errors are marked
  `cascade: true` with `cascade_of` so report fixing starts at the root cause.

## 6. Read-back and status

`result_check.check_result()` re-verifies the written artefacts: schema,
attributed bases, measured counts equal arrays, artifact hashes, fresh
re-verification of provenance quotes against `/input`, and compile-honesty
rules. It is advisory: `verdict` is `pass` or `review` and exit code is 0.

Status ladder (first match wins):

1. `unable_to_judge` — input missing/empty, or no `.tex` and nothing to assemble;
2. `insufficient_evidence` — at least one critical abstention (missing
   required field/section, missing manuscript);
3. `needs_review` — at least one major finding, or `compile_failed`;
4. `verified_compiled` — all checks pass and a real TeX run produced a
   magic-verified PDF;
5. `verified_static` — all checks pass and compile is `toolchain_unavailable`
   or `not_attempted`.

## 7. Determinism

The scripts do not write timestamps, durations or random values into
`result.json`/artefacts (resource-guard measurements are separate evidence).
Two runs on the same input with the same toolchain state produce byte-identical
`result.json`. Compile pass results record return code and parsed counts, not
wall-clock durations.
