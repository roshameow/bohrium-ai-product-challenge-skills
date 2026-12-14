# Case-shape matrix

`tests/case_shape_matrix.py` builds 22 synthetic input shapes, runs `assess` on
each, asserts a specific outcome and then runs `validate` on the produced result.
No organizer case is used.

| # | Shape | What it exercises | Asserted outcome |
|---|---|---|---|
| 1 | `md_name_type` | Markdown corpus, name→type contract | matrix + evidence present, `status` coerced to a string, contract shape `name_type_map` |
| 2 | `inline_json_schema` | documents inline in `case.json`, JSON-schema contract | array/object fields mapped, `prior_art_comparison` filled |
| 3 | `pdf_only` | four PDFs with a FlateDecode text layer | all four read, `file_type = pdf`, evidence locators valid |
| 4 | `docx_html` | DOCX (OOXML) + HTML + text | DOCX/HTML parsed, heading becomes a section heading |
| 5 | `tabular_records` | CSV/TSV corpus + two structured records | records counted, CSV rendered as field rows |
| 6 | `json_docs_list_contract` | JSON array of documents, list-of-specs contract | three JSON sources, contract shape `list_of_specs` |
| 7 | `chinese_case` | Chinese idea, claims, corpus and contract field names | CJK bigram retrieval, claims assessed, Chinese fields mapped |
| 8 | `empty_input` | empty input directory | `status = refused`, novelty `refused`, reason recorded |
| 9 | `thin_corpus` | one source | novelty `undetermined`, `status = partial`, `corpus_sufficient = false` |
| 10 | `absolute_claim` | "first … nobody has ever" | verdict `undetermined`, `absolute_novelty_refused = ["C1"]` |
| 11 | `nested_schema_status` | contract under `schema`, status as string | nested schema unwrapped, status string is the state |
| 12 | `free_text_contract` | contract as a prose string | field names parsed from text |
| 13 | `spec_override` | Agent-authored `spec.json` | spec claims/premises used, status `complete` |
| 14 | `malformed_files` | broken JSON, binary junk, empty file | exceptions recorded, honest `partial`/`refused` |
| 15 | `duplicate_sources` | three identical sources + one other | all indexed, identical sha1, no crash |
| 16 | `offtopic_only` | four unrelated sources | distant sources excluded with reason, novelty `undetermined` |
| 17 | `no_contract` | no contract declared | documented default shape, all 19 canonical fields |
| 18 | `optional_contract` | contract with only optional fields | unmapped optional field does not force partial |
| 19 | `unmappable_required` | required field with no possible source | field null, listed unmapped, `status = partial` |
| 20 | `long_corpus` | 12 sources × 6 sections | evidence rows produced, usable status, locators valid |
| 21 | `task_md_idea` | case.json has no idea; the question lives in task.md | question derived, pointer `task.md:case_question` |
| 22 | `required_list_contract` | contract as `required` list + `types` map | required fields mapped, typed array filled |

Every shape also asserts: `assess` exits 0, `result.json` exists, `case_id` is a
string, `status_detail` is an object, and `validate` passes (contract compliance
+ exact evidence quotes at their offsets).

## Declared-content case

`tests/run_tests.py` additionally runs a case shaped like the task's own fixed
cases — 9 sources, 10 declared evidence records, a prospective search/screening
protocol, grouped constraints (`data`/`compute`/`experimental_conditions`/
`time_window`/`personnel`/`assumptions`) and a 10-field contract — and asserts
that the declared content is delivered: every record located, every declared
query applied with per-query coverage, typed premises, all six content classes
present and the epistemic split total. Reproduce it with
`python3 tests/run_tests.py --dump-fixture /tmp/spec-case`
(see `examples/declared-shape-example.md`).
