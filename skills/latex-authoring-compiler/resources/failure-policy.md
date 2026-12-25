# Failure policy and status semantics

Missing material and missing required elements are **outputs**, not refusals:
every entry point is advisory and exits 0. A failure is recorded as a status,
an attributed decision, and (where appropriate) an abstention with
`{field, offending_value, limit}`.

## Status values (`result.json.status`)

| status | meaning | when |
|-|-|-|
| `unable_to_judge` | nothing readable to judge | `/input` missing/empty, or no `.tex` and no material to assemble, or internal pipeline error |
| `insufficient_evidence` | required element or evidence missing | at least one critical abstention (missing required field/section/manuscript) |
| `needs_review` | artefact exists but major findings remain | major/critical structural finding, unsupported number making P01 review, or compile_failed |
| `verified_compiled` | all checks pass and a real TeX engine produced a magic-verified PDF | compile.status=compiled |
| `verified_static` | all checks pass; no TeX engine available | compile.status=toolchain_unavailable or not_attempted |

Compile status (`result.json.compile.status`) is one of `compiled`,
`compile_failed`, `toolchain_unavailable`, `not_attempted`. A PDF is claimed
only when `compiled=true`, `claims_compiled_pdf=true` and the file starts with
`%PDF-`.

## Failure cases

| situation | behaviour | recorded as |
|-|-|-|
| `/input` missing or empty | completes, writes result/summary, status unable_to_judge | `C01` abstain, decision `STATUS_ASSIGNED` |
| malformed JSON / binary file in input | skipped with warning, remaining material still parsed | `inventory.warnings`, `skipped` |
| no `.tex` and no structured material | cannot assemble; status unable_to_judge | `NO_TEX_OR_MATERIAL` decision |
| no `.tex` but material present | assembles `manuscript/main.tex` with `% @source` markers | `MANUSCRIPT_ASSEMBLED` |
| required field missing | abstention with severity critical when explicitly required by case/template/task | `missing_required_field:<field>` |
| required section missing | abstention (critical) + C05 review issue | `missing_required_section:<name>` |
| `.cls` template mismatch | C13 review issue with expected class | basis `template.class` |
| missing `.bib` file / duplicate key / missing fields | C10 review issues; compilation not attempted if no engine | basis `bibliography.*` |
| undefined `\ref` / `\cite` | C08/C09 review with closest match suggestions | basis `refs.target` / `citations.key` |
| missing graphic or include or include cycle | C11/C12 review issues | basis `float.graphic` / `includes.*` |
| environment/brace/math imbalance | C03/C04 review issues with file:line | basis `environments` / `balance` |
| placeholder TODO/FIXME | C14 minor finding (does not change status) | basis `placeholders` |
| invalid or unreadable claims ledger | claims ignored, auto provenance still used | `CLAIMS_UNREADABLE` decision (`claim_rejected:*` for bad quotes) |
| invalid `@source` marker | marker rejected; auto matching may still bind the unit | abstention `marker_rejected:*` |
| number not present in material/bib | abstention + uncertainty; P01 review | `unsupported_number` |
| provenance coverage below threshold | P01 review issue with measured coverage | basis `provenance.coverage` |
| no source material at all | P01 abstain with reason; grounding falls back to supplied sources | `no_source_material` / `provenance_unmapped` |
| no TeX engine on PATH | compile.status=toolchain_unavailable, verified_by=static_structural_only; no PDF claimed | `TOOLCHAIN_UNAVAILABLE` decision, K01 pass |
| TeX engine returns nonzero | compile.status=compile_failed; log parsed; first error primary, later errors cascade | `COMPILE_FAILED` decision, K01 review |
| missing package (`File 'x.sty' not found`) | classified `missing_package` in compile report | error class + first-error root cause |
| missing class (`x.cls` not found) | classified `missing_class` | error class |
| missing font | classified `missing_font` | error class |
| undefined control sequence / math error / runaway argument | classified per policy rules; cascade errors marked `cascade: true` | error classes |
| permission denied | classified `permission_denied` | error class |
| compile timeout / total budget | timed_out=true, final status compile_failed, no PDF claim | `COMPILE_FAILED` decision |
| invalid/corrupt output from engine | PDF magic check fails -> compiled=false | K01 consistency |
| PDF input has no text layer / unmapped glyphs / too little text | kept as graphic; warning recorded; never guessed | `evidence.pdf_extractions` entry with `ok=false`, warning |
| safe repair ambiguous or not present in material | left untouched | `repairs.skipped`, `suggested_fixes`, abstentions |
| deterministic repair applied | recorded change; line diff also recorded | `change_records` (`kind: repaired`) + `repairs.records` |
| `\keywords` used without a definition | `\providecommand{\keywords}` inserted before `\begin{document}` (no-op if already defined) | rule `define_keywords_command` |
| explicit task requirement unmet | C15 review issue (major) + remediation; status needs_review | `C15` + `task_requirements[]` (`status: unmet`) |
| tabular row wider than column spec / fixed widths over guard | C11 major finding with line | basis `table.row_too_wide` / `table.table_width_overflow` |
| table wrapped in `\resizebox` | C11 minor finding | basis `table.resizebox_scaling` |
| numbered math environment multiple labels / `\label` in starred math | C04 minor finding | basis `math.labels` / `math.label` |

## Abstention records

Each abstention has `{abstention_id, candidate, reason, field,
offending_value, limit, severity, location, resolution_hint, basis}`. Severity
`critical` drives `insufficient_evidence`; `major`/`minor` remain visible in
`abstentions[]` and `uncertainties[]` without blocking. Abstention is never a
refusal gate: the pipeline always writes `result.json` and exits 0.
