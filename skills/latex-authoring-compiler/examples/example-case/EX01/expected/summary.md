# LaTeX authoring result - EX01

- **status**: `verified_static`
- **status_reason**: all structural checks pass; compile=toolchain_unavailable so the manuscript is verified statically only (no PDF claimed)
- **manuscript**: `manuscript/manuscript.tex` (2 .tex file(s), documentclass `article`)
- **compile**: `toolchain_unavailable` (engine: none; verified_by: static_structural_only; claims_compiled_pdf: False)
- **provenance**: 9/9 units bound (coverage 1.0000); 0 explicit markers, 0 verified claims, 0 rejected claims, 0 unsupported numbers
- **changes recorded**: 4
- **abstentions**: 0 (0 critical); **uncertainties**: 0
- **task requirements**: 8 total, 8 met, 0 unmet
- **deterministic repairs applied**: 1 (define_keywords_command)

## Task requirements checklist

| id | kind | status | requirement | source |
|-|-|-|-|-|
| R01 | field:title | met | required field 'title' is present | case.json.required_fields |
| R02 | field:author | met | required field 'author' is present | case.json.required_fields |
| R03 | field:abstract | met | required field 'abstract' is present | case.json.required_fields |
| R04 | field:keywords | met | required field 'keywords' is present | case.json.required_fields |
| R05 | section:Introduction | met | required section 'Introduction' is present | case.json.required_sections |
| R06 | section:Methods | met | required section 'Methods' is present | case.json.required_sections |
| R07 | section:Results | met | required section 'Results' is present | case.json.required_sections |
| R08 | section:Conclusion | met | required section 'Conclusion' is present | case.json.required_sections |

## Deterministic repairs applied

- `manuscript.tex` define_keywords_command (line 7): defined \keywords with \providecommand so the used command compiles in any class

## Structural checks

| check | name | status | major+ issues | observed |
|-|-|-|-|-|
| C01 | manuscript_present | pass | 0 | tex_files=1, main_file=manuscript.tex |
| C02 | document_structure | pass | 0 | documentclass=article, begin_document=True, end_document=True |
| C03 | environment_balance | pass | 0 | issues=0 |
| C04 | brace_and_math_balance | pass | 0 | issues=0, math_environments=1, numbered_equations=1, labelled_equations=1 |
| C05 | section_hierarchy | pass | 0 | sections=4, issues=0, family=article, top_level=1 |
| C06 | front_matter_required | pass | 0 | title=True, author=True, abstract=True, keywords=True |
| C07 | labels_unique | pass | 0 | labels=7, duplicates=[] |
| C08 | refs_resolved | pass | 0 | refs=2, unresolved=[] |
| C09 | citations_resolved | pass | 0 | citations=2, bib_keys=2, unresolved=[] |
| C10 | bibliography_valid | pass | 0 | bib_entries=2, duplicates=0, missing_files=[], uncited_entries=0 |
| C11 | floats_valid | pass | 0 | floats=2, figures=1, tables=1, tabular_blocks=1 |
| C12 | includes_resolved | pass | 0 | includes=0, tex_files=1, missing=0 |
| C13 | template_compliance | pass | 0 | template_class=None, documentclass=article, template_files=[], required_files=0 |
| C14 | placeholders_scan | pass | 0 | placeholders=0 |
| C15 | task_requirements | pass | 0 | requirements=8, met=8, unmet=0, unmet_c15=0 |
| P01 | provenance_coverage | pass | 0 | units_total=9, units_bound=9, coverage=1.0, material_bound_units=9 |
| K01 | compile_honesty | pass | 0 | status=toolchain_unavailable, available=False, engine=None, compiled=False |

## Artifacts

- `changes.json` (1981 bytes, sha256 5874c82defbe...)
- `compile-report.json` (1528 bytes, sha256 11b6d3e2b5ba...)
- `manuscript/` (2 file(s))
- `provenance.json` (14007 bytes, sha256 ac3743f3dcbf...)
- `result.json`
- `structural-report.json` (12775 bytes, sha256 f69ca185ceb8...)
- `summary.md`

_All numbers above are measured from the written artefacts; no timestamps or model scores are recorded._
