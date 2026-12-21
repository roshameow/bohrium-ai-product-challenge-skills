# Validation

## What is machine-verified here

`tests/run_tests.py` (98 checks = unit + end-to-end + statement deliverable +
a 29-case synthetic matrix) proves the mechanics on explicitly synthetic fixtures:

| Area | Checks |
|---|---|
| Changepoints | sustained rise produces an up inflection; a multi-year ramp is collapsed to one changepoint with a span; a single-year spike yields no inflection at all and is a fluctuation; a flat series has none |
| Year basis | sensitivity is computed for every declared basis; a declared basis is honoured strictly and a record with only an online year is undated under printed; a basis that changes the inflection set sets `basis_changes_conclusion` |
| Missing years | undated records are retained and reported, not dropped |
| Evidence | exact text verifies; a fabricated excerpt fails; binary keeps a `locator_only` verdict and is disclosed; a path escape is rejected; a JSON pointer verifies; binary-only evidence cannot support a merge or gap |
| Gaps | a scope-bounded, time-spanning gap is accepted; too-few-records, resolved, scope-less and evidence-less gaps are rejected; accepted gaps declare non-global absence |
| Contract | `additionalProperties=false` keeps only declared keys; string status maps to the state; arrays are coerced; a summary is synthesized; a nested object contract is mapped by subfield name; an unmappable required field is reported, not invented |
| Contract forms | flat / fields-dict / field-list / json-schema / array-schema / checklist-fields / checklist-prose are all classified; an array-schema contract exposes item properties; a checklist of field entries exposes names |
| case_id discovery | a nested `case_id` is found with its pointer; record ids inside a corpus are never mistaken for the case id; a top-level `sample_id` is accepted |
| Dates and merges | multiple years, fuzzy periods and day/month order are detected as ambiguous; substring/token-overlap/acronym synonym pairs are surfaced as `merge_candidates`, never auto-merged |
| Trend gate and refusals | one year and two adjacent years cannot support a trend; three years can; the default shape exposes machine-readable `refusals` |
| Duplicates | same title/year is grouped and reported without dropping records |
| Topic aliases | an evidenced alias canonicalises topics and merges counts; an unevidenced alias is rejected with candidates surfaced |
| Case-shape matrix | 29 synthetic cases: exact contract keys, honest status/refusals, no crash, CJK preserved, large corpus fully counted |
| Evolution | an unevidenced authored merge is rejected; an evidenced one survives |
| Representatives | every phase gets representatives; coverage lists observed topics |
| End to end | prepare/finalize/validate pass on the shipped example; the four products are present; `result.json` keeps the exact keys and `case_id`; a second finalize is byte-identical |
| Synthesis statement | `statement`/`synthesis`/`review_statement`/`narrative` map to a non-empty bounded synthesis statement; gap/relation statements carry exact evidence and record ids; default shape exposes `synthesis_statement` and `statements`; partial status and refusals remain visible; 120-record resource test is deterministic and bounded |
| Negative path | a fabricated excerpt makes `validate` fail and is reported |
| Robustness | empty records, records without evidence and a malformed `case.json` fail closed without a traceback |

`tests/validate_package.py` independently enforces the packaging limits
(<= 50 UTF-8 text files, <= 500 KB each, <= 2 MB total, no symlinks, no
bytecode), valid JSON/JSONL, SKILL.md frontmatter, Python compilation, a clean
behaviour-suite run and the absence of credential-shaped strings and personal
absolute paths.

## What was verified during authoring (receipts in the repository)

- Package audit and behaviour suite on this machine.
- The same package copied to a second machine, re-run there, and hash-compared.
- `playground trace validate` on the converted real session trace.
- `playground submit --dry-run` against the exact package.

Exact commands and outputs are recorded in `evidence/` next to this package's
submission (test log, package audit, trace validation, dry-run receipt).

## What is NOT verified

- The three official cases and their scoring whiteboards are not available at
  authoring time, so no claim is made about a specific score.
- Excerpt verification for PDFs is necessarily `locator_only` unless the Agent
  pastes text extracted from the real PDF; the honest verdict is recorded.
- The synthesis statement is a deterministic composition of the derived products; it is not an additional independent result and inherits their limitations.
- The changepoint and fluctuation thresholds are defensible defaults, not a
  domain-tuned statistical model; they are recorded in the run manifest for
  replay and can be overridden per case via `policy`.

## Reproducing the checks

```bash
python3 tests/run_tests.py
python3 tests/validate_package.py
```
