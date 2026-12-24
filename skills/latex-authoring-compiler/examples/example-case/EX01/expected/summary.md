# LaTeX authoring result - EX01

- **status**: `verified_static`
- **status_reason**: all structural checks pass; compile=toolchain_unavailable so the manuscript is verified statically only (no PDF claimed)
- **manuscript**: `manuscript/manuscript.tex` (2 .tex file(s), documentclass `article`)
- **compile**: `toolchain_unavailable` (engine: none; verified_by: static_structural_only; claims_compiled_pdf: False)
- **provenance**: 9/9 units bound (coverage 1.0000); 0 explicit markers, 0 verified claims, 0 rejected claims, 0 unsupported numbers
- **changes recorded**: 2
- **abstentions**: 0 (0 critical); **uncertainties**: 0

## Structural checks

| check | name | status | major+ issues | observed |
|-|-|-|-|-|
| C01 | manuscript_present | pass | 0 | tex_files=1, main_file=manuscript.tex |
| C02 | document_structure | pass | 0 | documentclass=article, begin_document=True, end_document=True |
| C03 | environment_balance | pass | 0 | issues=0 |
| C04 | brace_and_math_balance | pass | 0 | issues=0 |
| C05 | section_hierarchy | pass | 0 | sections=4, issues=0, family=article, top_level=1 |
| C06 | front_matter_required | pass | 0 | title=True, author=True, abstract=True, keywords=True |
| C07 | labels_unique | pass | 0 | labels=7, duplicates=[] |
| C08 | refs_resolved | pass | 0 | refs=2, unresolved=[] |
| C09 | citations_resolved | pass | 0 | citations=2, bib_keys=2, unresolved=[] |
| C10 | bibliography_valid | pass | 0 | bib_entries=2, duplicates=0, missing_files=[], uncited_entries=0 |
| C11 | floats_valid | pass | 0 | floats=2, figures=1, tables=1, missing_graphics=0 |
| C12 | includes_resolved | pass | 0 | includes=0, tex_files=1, missing=0 |
| C13 | template_compliance | pass | 0 | template_class=None, documentclass=article, template_files=[] |
| C14 | placeholders_scan | pass | 0 | placeholders=0 |
| P01 | provenance_coverage | pass | 0 | units_total=9, units_bound=9, coverage=1.0, material_bound_units=9 |
| K01 | compile_honesty | pass | 0 | status=toolchain_unavailable, available=False, engine=None, compiled=False |

## Artifacts

- `changes.json` (998 bytes, sha256 854efcbdd184...)
- `compile-report.json` (1528 bytes, sha256 11b6d3e2b5ba...)
- `manuscript/` (2 file(s))
- `provenance.json` (13024 bytes, sha256 7610f19ca4ad...)
- `result.json`
- `structural-report.json` (11293 bytes, sha256 bb6ec6aff1ad...)
- `summary.md`

_All numbers above are measured from the written artefacts; no timestamps or model scores are recorded._
