# latex-authoring-compiler

A deterministic, offline Skill package for LaTeX authoring and compilation
work: assemble or copy an editable `.tex` manuscript, apply a safe recorded
repair/complete pass, check structural requirements and explicit task
requirements, bind source provenance, record changes, and report compilation
honestly.

- **Skill entry point**: `SKILL.md` (YAML frontmatter + workflow + published
  constants + limitations).
- **Runtime**: Python 3.8+ **standard library only**; no pip install, no
  network, no model calls. 50 text files max, 500 KB per file, 2 MB total, no
  symlinks, no `.jsonl/.ndjson/.sha256/.xml`.
- **One-command use**: `python3 scripts/latex_pipeline.py --input /input
  --work /app/work --output /app/output --json` (always exits 0).

## What it does

1. **Inventory** `/input`: `case.json`, `task.md`, `.tex`, `.bib`, `.cls/.sty`,
   material JSON/markdown/text, PDFs (text extracted with `pdftotext` when
   present, else a pure-Python text-layer reader) and graphics.
2. **Build/preserve** `/app/output/manuscript/`: copies input `.tex` text files
   verbatim, or assembles `main.tex` from material (JSON/markdown/text/PDF) with
   `% @source <locator> :: <verbatim quote>` markers; copies supplied `.bib` and
   adds `\bibliography`/`\nocite{*}` when the assembly has no in-text cite yet;
   defines `\keywords` safely with `\providecommand`. Existing output edits are
   preserved between runs (`--refresh-manuscript` resets from input).
3. **Safe deterministic repair/complete** (default ON, `--no-repair` disables):
   closes unclosed environments before the next section/bibliography/or
   `\end{document}` boundary, appends a missing `\end{document}`, switches to a
   supplied template class, fixes casefold-identical `\ref` keys, infers a
   missing `\label` for a unique matching section, fixes `\cite` keys within a
   unique close bib match (ratio >= 0.85), and fills missing required
   title/author/abstract/keywords/sections **only** from supplied material with
   verified `% @source` markers. Every edit is a recorded `change_record`; the
   pass is idempotent.
4. **Structural checks** (17 checks, all with attributed bases): document
   structure, environments, braces/math delimiters + math-env labels, section
   hierarchy, front-matter fields, unique labels, refs, citations,
   bibliography, floats + tabular structure (cell count vs column spec, fixed
   width sum vs text-width guard, `\resizebox` scaling), includes, template
   class + required files, placeholders, explicit task requirements (C15),
   provenance coverage, compile honesty.
5. **Task requirement checklist**: explicit requirements in `task.md`/`case.json`
   (equation, table, figure, citations, bibliography, bilingual text, required
   field/section/file) get met/unmet status with evidence, source locator and
   concrete remediation; unmet items drive `suggested_fixes` and `needs_review`.
6. **Provenance**: binds every manuscript unit to a source locator with a
   verified verbatim quote (explicit `@source` marker, auto verbatim span, or
   Agent claims ledger). Flags numbers not present in material/bib sources.
7. **Honest compilation**: discovers `pdflatex`/`xelatex`/`lualatex`/`latexmk`/
   `tectonic`; if none exists, reports `toolchain_unavailable` /
   `static_structural_only` and never claims a PDF. If present, runs bounded
   passes, parses the real log, classifies errors, marks the first error
   primary and later errors cascade, and verifies `%PDF-` magic before saying
   `compiled`.
8. **Change records & read-back**: line-level diff against input; advisory
   `result_check.py` re-verifies schema, bases, measured counts, requirement
   records, artifact hashes, quote provenance and compile honesty.

## Quick start

```bash
python3 scripts/latex_pipeline.py --input /input --work /app/work --output /app/output --json
cat /app/output/summary.md
python3 scripts/result_check.py --input /input --work /app/work --output /app/output --json
python3 scripts/precheck.py --json        # fast package/constant check (< 1 s)
python3 scripts/self_test.py --json       # deterministic test suite
```

All entry points exit 0 (advisory). Read `status`, `status_reason`,
`compile.status` and `failed` instead of exit codes.

## Package layout

| path | role |
|-|-|
| `SKILL.md` | Skill definition, quick start, workflow, constants, exception table, limits |
| `METHOD.md` | detailed method and output contract |
| `SUBMISSION.md` | 好任务 / 好作品 / 好效果 |
| `VALIDATION.md` | validation gates and measured receipts |
| `resources/latex-policy.json` | single constant source (limits, checks, mappings, error rules, A/B rubric) |
| `resources/protocol.md` | step-by-step protocol (markers, claims, number grounding, compile) |
| `resources/structural-checks.md` | C01–C15, P01, K01 definitions |
| `resources/failure-policy.md` | status ladder, failure table, error classes |
| `scripts/` | `texcore`, `tex_analyze`, `tex_provenance`, `tex_build`, `tex_complete`, `tex_pdf`, `tex_compile`, `latex_pipeline`, `result_check`, `precheck`, `self_test`, `resource_guard`, `ab_harness`, `validate_package` |
| `tests/` | synthetic fixtures, CLI integration suite, 14-shape matrix, statement gap matrix |
| `examples/` | illustrative synthetic EX01/EX02 inputs + expected captures, minimal example, illustrative A/B |
| `GITHUB_URL.txt` | public repository directory for this Skill |
| `MANIFEST.txt` | sha256 + bytes of every package file (regenerated last) |

## Entry points

| command | purpose | exit |
|-|-|-|
| `python3 scripts/latex_pipeline.py --input /input --work /app/work --output /app/output [--claims FILE] [--refresh-manuscript] [--no-repair] [--json]` | full pipeline (auto-repair + checks + requirements + provenance + compile), writes all outputs | 0 |
| `python3 scripts/result_check.py --input /input --work /app/work --output /app/output [--json]` | advisory read-back | 0 |
| `python3 scripts/precheck.py [--skill-root DIR] [--json]` | fast install/constants/hygiene check | 0 |
| `python3 scripts/self_test.py [--json]` | deterministic unit + integration tests | 0 |
| `python3 scripts/resource_guard.py [--json]` | ~3x shipped-example workload guard | 0 |
| `python3 scripts/ab_harness.py [--out FILE] [--json]` | illustrative same-input A/B | 0 |
| `python3 scripts/validate_package.py [--write-manifest] [--json]` | package audit / regenerate MANIFEST | 0 |

## Limits

See `SKILL.md §9`: lightweight TeX structural analyzer (not a full macro
expander or renderer), static verification when no TeX engine exists, table/
math checks are structural (no visual overflow rendering), PDF material
extraction has no OCR (line-range locators in extracted text, not page
coordinates), automatic provenance requires verbatim spans >= 12 chars (8 CJK),
official cases/whiteboards/scores are platform-provided and not fabricated, and
the A/B in `examples/illustrative/ab.json` is a scripted synthetic comparison,
not a model run or official score.
