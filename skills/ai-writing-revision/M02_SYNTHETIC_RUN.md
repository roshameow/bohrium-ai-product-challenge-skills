# M02-style synthetic run record

> This is a reproducible synthetic development run, not the organizer’s P01 public case and not a formal-case answer. The downloaded public dataset did not contain the declared P01 or C01–C03 Word files.

## Input

`tests/selftest.py` creates a temporary OOXML Word file containing:

- eight synthetic numbered paragraphs (`E01`–`E08`);
- one yellow-highlighted run;
- one native Word comment;
- one read-only context table;
- planned-work and pending-validation statements plus a protected quantity.

The temporary `.docx` is deleted when the test exits and is not part of the text-only submission.

## Configuration

- Python standard library only for extraction and fixture generation.
- Extractor: `scripts/extract_docx.py`.
- Validator: `scripts/validate_result.py --strict`.
- Expected coverage: E01–E08 in source order.
- This deterministic fixture uses no model inference or random sampling. A live agent run should record the Harness model/version and any seed or temperature exposed by the platform.

## Procedure

```bash
python tests/selftest.py
```

The test:

1. generates the temporary Word fixture;
2. extracts body text, the context table, highlight, comment, and stable locators;
3. verifies the target index;
4. creates a synthetic eight-target result with proposition-level fidelity checks;
5. validates the result against the extraction in strict mode;
6. mutates the result to confirm that a missing outer field, unknown locator, removed number, and removed pending-status signal are reported;
7. deletes the temporary directory.

## Observed result

Local execution completed successfully:

```text
paragraphs: 9
comments: 1
targets: E01, E02, E03, E04, E05, E06, E07, E08
validation errors: 0
validation warnings: 0
strict_valid: true
drift regressions: PASS
selftest: PASS
```

The table paragraph accounts for the ninth extracted paragraph. The test also confirms the yellow highlight and native comment author/text are retained, and that the validator reports the four negative mutations above instead of silently accepting them.

## Exceptions and limitations

- This run verifies extraction, source mapping, output structure, deterministic anchor checks, and four drift-warning triggers; it does not establish semantic rewrite quality on the unavailable organizer manuscripts.
- The public dataset contains only case metadata (`input.json`) and common instructions. It references Word files by path/hash but does not publish those files, so an honest P01/fixed-case run cannot be produced locally.
- No A/B benchmark score is claimed.
