# M02 synthetic development run

> Executed synthetic validation only. This is not organizer P01 and not a C01-C03 answer. The fixture deliberately uses `P99` IDs so it cannot be mistaken for the official `P01` case.

## Evidence boundary

The downloaded public snapshot contains `public-manifest.json`, common task/output instructions, and C01-C03 `input.json` descriptors. It does not contain the referenced P01 or fixed-case Word manuscripts. Therefore no official candidate text, binary verdict, benchmark, or score is claimed. No prepared P01/C01-C03 answer is present in this package.

## Input and configuration

`tests/selftest.py` creates temporary OOXML Word files with:

- `P99-1`: an empty emphasis phrase surrounded by an explicit null result and pilot-sample boundary;
- `P99-2`: three highlighted ordinal members declared as one `candidate_groups` item and used for method order;
- `P99-3`: a highlighted hedge in a table paragraph, attached to an association/confounding statement and citation;
- `P99-4`: a Chinese five-member ordinal group whose declared `label_on` is `first_member`, tested with the anchor present, with the anchor text differing, and with a declared member missing;
- one native editor comment.

The test invokes the package extractor with each synthetic case JSON, creates a structured result with one revise and two keep decisions, and runs strict validation. It also checks a positive SHA-256 match and a deliberate hash mismatch.

Local execution uses the Python 3 standard library only for fixture generation, extraction, and validation. This deterministic run uses no model inference, random sampling, or seed; it is not a DeepSeek Harness model run, and no official model version, parameter setting, benchmark, or score is claimed.

## Commands

```bash
python3 tests/selftest.py
python3 tests/validate_package.py
python3 -m py_compile scripts/*.py tests/*.py
```

## Observed results

- candidate IDs extracted in source order: `P99-1`, `P99-2`, `P99-3`;
- declared SHA-256 match: recorded as true; a wrong hash is rejected with exit code 3;
- grouped candidate mapping: 3 highlighted ordinal members → 1 output row;
- first-member group with only the first ordinal highlighted: mapped with `highlight_completeness: partial`, not expanded into five rows;
- anchor fallback: all declared members locate the group when the anchor text differs;
- missing declared member or empty member list: `needs_review`, not a guessed row;
- native comments, table paragraph, footnote text, and a tracked-insertion run: recovered;
- strict result validation: 0 errors, 0 warnings;
- regression gates: missing/duplicate candidate, source-order reversal, invalid order ID, wrong candidate locator, verdict mismatch, decision `needs_review`, duplicate locators, distant-only or one-character evidence, wrong-candidate outer evidence, forbidden rewrite key or sentence-like edit scope, missing source files, missing candidate inventory, invalid uncertainty type, and `needs_review` under `success` were detected;
- an extra unlabeled yellow highlight is recorded in `unassigned_highlights` and makes strict validation fail;
- `examples/synthetic_result.json` passes explicit `--structural-only` validation as a shape check;
- package/privacy validation: passed in this run;
- no persistent DOCX or other binary was placed in the package.

Run status: `success` for the synthetic checks above; all commands exited 0. This status applies only to the synthetic test, not to any official case.

Exact console output is reproducible with the commands above. This run checks execution and contract behavior, not hidden-case semantic accuracy.
