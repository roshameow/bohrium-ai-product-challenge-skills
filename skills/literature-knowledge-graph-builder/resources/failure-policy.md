# Failure handling and abstention policy

**Golden rule: no fail-closed gate, no refusal path.** Every script exits 0; a
missing input, unreadable JSON, zero paragraphs, empty graph, unmatched query or
unverified claim produces an honest `status` + `decisions` + `abstentions` in
`result.json`, not a refusal. Abstention is an OUTPUT with a reason, never a
gate that stops the run.

## Status values (`kg-policy.json -> statuses`)

| status | when | what is still delivered |
|-|-|-|
| `answered` | >= 1 paragraph read, >= 1 node, >= 1 edge, and at least `min(min_queries_required, len(queries))` queries answered | full graph + queries + evidence |
| `partial` | nodes exist but no edges, or fewer queries answered than required | graph + queries + reasons |
| `insufficient_evidence` | paragraphs read but no grounded node could be built | inventory, decisions, abstentions, queries with reasons |
| `unable_to_judge` | input dir missing/empty/unparseable -> 0 readable paragraphs | result.json with `INPUT_DIR_MISSING` / `NO_PARAGRAPHS` decision and 3 queries reporting the gap |

`status_reason` always states the measured basis (counts), never a vague claim.

## Failure cases and exact handling

| case | handling | recorded as |
|-|-|-|
| input directory missing | inventory records `INPUT_DIR_MISSING`; status `unable_to_judge`; all output files still written | decision + status_reason |
| empty input directory | `NO_PARAGRAPHS`; status `unable_to_judge` | decision |
| case.json missing | `case_id` falls back to input dir name; status unaffected | `NO_CASE_JSON` decision |
| malformed JSON file | file skipped, remaining material parsed | `JSON_PARSE_ERROR` decision with file |
| binary / non-UTF-8 file | skipped as non-text | `inventory.skipped[]` |
| PDF without text layer | no paragraph text is read; status `unable_to_judge`; no OCR guess is invented | decision + limitation |
| claim quote not in declared paragraph | claim not asserted | abstention `unverified_quote:<reason>` + `QUOTE_UNVERIFIED`/added decision |
| claim label/endpoint not in its quote | claim not asserted | abstention `label_not_in_verified_quote` / `endpoint_not_in_verified_quote` |
| claim number not in quote | claim not asserted | abstention `number_not_in_quote` |
| relation type not declared | claim not asserted | abstention `unsupported_relation_type` |
| co-occurrence-only relation | never an edge | abstention `cooccurrence_only_no_relation_cue`; claim variant `COOCCURRENCE_NOT_EVIDENCE` |
| relation cue without both endpoints grounded | not asserted | abstention `relation_unresolved_no_endpoint` |
| same name, different conditions/values/type/generic term | not merged | non-merge + conflict record with reasons |
| "not reported" / "not measured" sentence | nothing filled in | abstention `not_reported_in_source` |
| claims file unreadable / bad JSON | auto extraction still runs | `CLAIMS_UNREADABLE` decision |
| query finds no node / edge / path | `insufficient_evidence` with undetermined list | query.status + status_reason |
| prior-graph edge endpoint missing | prior edge not carried | `PRIOR_EDGE_ENDPOINT_MISSING` decision |

## Attributed basis

Every decision record has `{code, field, offending_value, limit, note}`. Every
abstention has `{abstention_id, candidate, reason, field, offending_value,
limit, source_id, paragraph_id, quote, quote_verified, resolution_hint, origin}`.
Every uncertainty item has `{id, field, reason, basis}`.

## What this skill refuses to fabricate

- entities/relations not present in the supplied text;
- PDF page numbers when the package has no PDF pages (locators are paragraph IDs);
- numeric results from images, supplementary attachments or underlying clinical
  or experimental data (not provided; not inferred);
- metadata of paper B copied from paper A;
- cross-paper conclusions that combine different conditions, samples, model
  instances, datasets or reported values;
- official scores or benchmark numbers.
