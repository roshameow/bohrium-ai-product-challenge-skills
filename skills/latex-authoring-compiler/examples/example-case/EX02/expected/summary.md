# LaTeX authoring result - EX02

- **status**: `insufficient_evidence`
- **status_reason**: 2 critical abstention(s): missing_required_field:abstract, missing_required_section:Conclusion
- **manuscript**: `manuscript/manuscript.tex` (2 .tex file(s), documentclass `article`)
- **compile**: `toolchain_unavailable` (engine: none; verified_by: static_structural_only; claims_compiled_pdf: False)
- **provenance**: 6/6 units bound (coverage 1.0000); 0 explicit markers, 0 verified claims, 0 rejected claims, 3 unsupported numbers
- **changes recorded**: 2
- **abstentions**: 5 (2 critical); **uncertainties**: 17

## Structural checks

| check | name | status | major+ issues | observed |
|-|-|-|-|-|
| C01 | manuscript_present | pass | 0 | tex_files=1, main_file=manuscript.tex |
| C02 | document_structure | pass | 0 | documentclass=article, begin_document=True, end_document=True |
| C03 | environment_balance | review | 1 | issues=1 |
| C04 | brace_and_math_balance | review | 1 | issues=1 |
| C05 | section_hierarchy | review | 2 | sections=3, issues=1, family=article, top_level=1 |
| C06 | front_matter_required | review | 1 | title=True, author=True, abstract=False, keywords=False |
| C07 | labels_unique | review | 1 | labels=4, duplicates=['eq:dup'] |
| C08 | refs_resolved | review | 1 | refs=1, unresolved=['sec:missing'] |
| C09 | citations_resolved | review | 1 | citations=2, bib_keys=1, unresolved=['ghost2020'] |
| C10 | bibliography_valid | review | 1 | bib_entries=1, duplicates=0, missing_files=[], uncited_entries=0 |
| C11 | floats_valid | review | 5 | floats=2, figures=1, tables=1, missing_graphics=1 |
| C12 | includes_resolved | pass | 0 | includes=0, tex_files=1, missing=0 |
| C13 | template_compliance | pass | 0 | template_class=None, documentclass=article, template_files=[] |
| C14 | placeholders_scan | review | 0 | placeholders=1 |
| P01 | provenance_coverage | review | 1 | units_total=6, units_bound=6, coverage=1.0, material_bound_units=4 |
| K01 | compile_honesty | pass | 0 | status=toolchain_unavailable, available=False, engine=None, compiled=False |

## Suggested fixes (advisory, not applied silently)

- `manuscript.tex:10` undefined_ref -> use \ref{sec:intro}
- `manuscript.tex:16` undefined_citation -> add a .bib entry with key 'ghost2020' or correct the key
- `manuscript.tex:25` float_missing_label -> add \label{fig:<slug>} inside the figure
- `manuscript.tex:25` float_missing_caption -> add \caption{...} inside the figure
- `manuscript.tex:29` float_missing_label -> add \label{tab:<slug>} inside the table
- `manuscript.tex:29` float_missing_caption -> add \caption{...} inside the table
- `manuscript.tex:1` missing_required_section -> add a section matching 'Conclusion' or revise the task constraints
- `manuscript.tex:23` section_hierarchy -> insert the missing intermediate level or promote this heading
- `manuscript.tex:1` section_hierarchy -> fix the section hierarchy

## Abstentions (explicit, exit 0)

- [major] unsupported_number (provenance.numbers=77.7; limit number present in declared source material)
- [major] unsupported_number (provenance.numbers=1; limit number present in declared source material)
- [major] unsupported_number (provenance.numbers=1; limit number present in declared source material)
- [critical] missing_required_field:abstract (frontmatter.abstract=None; limit present)
- [critical] missing_required_section:Conclusion (sections.required=Conclusion; limit present)

## Artifacts

- `changes.json` (996 bytes, sha256 3b3ed26a53d3...)
- `compile-report.json` (1528 bytes, sha256 11b6d3e2b5ba...)
- `manuscript/` (2 file(s))
- `provenance.json` (8189 bytes, sha256 011d057a88bf...)
- `result.json`
- `structural-report.json` (21782 bytes, sha256 e5fcb5f00947...)
- `summary.md`

_All numbers above are measured from the written artefacts; no timestamps or model scores are recorded._
