# LaTeX authoring result - EX02

- **status**: `insufficient_evidence`
- **status_reason**: 2 critical abstention(s): missing_required_field:abstract, missing_required_section:Conclusion
- **manuscript**: `manuscript/manuscript.tex` (2 .tex file(s), documentclass `article`)
- **compile**: `toolchain_unavailable` (engine: none; verified_by: static_structural_only; claims_compiled_pdf: False)
- **provenance**: 6/6 units bound (coverage 1.0000); 0 explicit markers, 0 verified claims, 0 rejected claims, 3 unsupported numbers
- **changes recorded**: 4
- **abstentions**: 5 (2 critical); **uncertainties**: 16
- **task requirements**: 7 total, 5 met, 2 unmet
- **deterministic repairs applied**: 1 (close_unclosed_envs)

## Task requirements checklist

| id | kind | status | requirement | source |
|-|-|-|-|-|
| R01 | field:title | met | required field 'title' is present | case.json.required_fields |
| R02 | field:author | met | required field 'author' is present | case.json.required_fields |
| R03 | field:abstract | unmet | required field 'abstract' is present | case.json.required_fields |
| R04 | section:Introduction | met | required section 'Introduction' is present | case.json.required_sections |
| R05 | section:Methods | met | required section 'Methods' is present | case.json.required_sections |
| R06 | section:Conclusion | unmet | required section 'Conclusion' is present | case.json.required_sections |
| R07 | citations | met | Repair the defective LaTeX draft: resolve references and citations, fix floats and section hierarchy, and keep all values traceable to mater | case.json#/task |

## Remaining work to complete (unmet requirements)

- **R03** (field:abstract, enforced by C06): add the required field 'abstract' from the supplied material
- **R06** (section:Conclusion, enforced by C05): add the required section 'Conclusion' from the supplied material

## Deterministic repairs applied

- `manuscript.tex` close_unclosed_envs (line 13): inserted \end{itemize} to close an unclosed environment

## Structural checks

| check | name | status | major+ issues | observed |
|-|-|-|-|-|
| C01 | manuscript_present | pass | 0 | tex_files=1, main_file=manuscript.tex |
| C02 | document_structure | pass | 0 | documentclass=article, begin_document=True, end_document=True |
| C03 | environment_balance | pass | 0 | issues=0 |
| C04 | brace_and_math_balance | review | 1 | issues=1, math_environments=1, numbered_equations=1, labelled_equations=1 |
| C05 | section_hierarchy | review | 2 | sections=3, issues=1, family=article, top_level=1 |
| C06 | front_matter_required | review | 1 | title=True, author=True, abstract=False, keywords=False |
| C07 | labels_unique | review | 1 | labels=4, duplicates=['eq:dup'] |
| C08 | refs_resolved | review | 1 | refs=1, unresolved=['sec:missing'] |
| C09 | citations_resolved | review | 1 | citations=2, bib_keys=1, unresolved=['ghost2020'] |
| C10 | bibliography_valid | review | 1 | bib_entries=1, duplicates=0, missing_files=[], uncited_entries=0 |
| C11 | floats_valid | review | 5 | floats=2, figures=1, tables=1, tabular_blocks=1 |
| C12 | includes_resolved | pass | 0 | includes=0, tex_files=1, missing=0 |
| C13 | template_compliance | pass | 0 | template_class=None, documentclass=article, template_files=[], required_files=0 |
| C14 | placeholders_scan | review | 0 | placeholders=1 |
| C15 | task_requirements | pass | 0 | requirements=7, met=5, unmet=2, unmet_c15=0 |
| P01 | provenance_coverage | review | 1 | units_total=6, units_bound=6, coverage=1.0, material_bound_units=4 |
| K01 | compile_honesty | pass | 0 | status=toolchain_unavailable, available=False, engine=None, compiled=False |

## Suggested fixes (advisory, not applied silently)

- `manuscript.tex:10` undefined_ref -> use \ref{sec:intro}
- `manuscript.tex:17` undefined_citation -> add a .bib entry with key 'ghost2020' or correct the key
- `manuscript.tex:26` float_missing_label -> add \label{fig:<slug>} inside the figure
- `manuscript.tex:26` float_missing_caption -> add \caption{...} inside the figure
- `manuscript.tex:30` float_missing_label -> add \label{tab:<slug>} inside the table
- `manuscript.tex:30` float_missing_caption -> add \caption{...} inside the table
- `manuscript.tex:1` missing_required_section -> add a section matching 'Conclusion' or revise the task constraints
- `manuscript.tex:24` section_hierarchy -> insert the missing intermediate level or promote this heading
- `manuscript.tex:1` section_hierarchy -> fix the section hierarchy

## Abstentions (explicit, exit 0)

- [major] unsupported_number (provenance.numbers=77.7; limit number present in declared source material)
- [major] unsupported_number (provenance.numbers=1; limit number present in declared source material)
- [major] unsupported_number (provenance.numbers=1; limit number present in declared source material)
- [critical] missing_required_field:abstract (frontmatter.abstract=None; limit present)
- [critical] missing_required_section:Conclusion (sections.required=Conclusion; limit present)

## Artifacts

- `changes.json` (1890 bytes, sha256 7c40ebc43d31...)
- `compile-report.json` (1528 bytes, sha256 11b6d3e2b5ba...)
- `manuscript/` (2 file(s))
- `provenance.json` (9083 bytes, sha256 2eee3d9867be...)
- `result.json`
- `structural-report.json` (22863 bytes, sha256 f1ded3d3b53d...)
- `summary.md`

_All numbers above are measured from the written artefacts; no timestamps or model scores are recorded._
