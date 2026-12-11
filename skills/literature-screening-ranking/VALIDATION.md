# Validation record

Validation date: 2026-12-11. Scope: local synthetic workflow and package integrity only. No official fixed case, baseline comparison, or benchmark score is claimed. Attempt-5 candidate delta is intentionally limited to making allowed `not_applicable` values obey the same declared `unknown_action` as unresolved hard criteria.

## Commands

From the challenge directory:

```bash
PYTHONDONTWRITEBYTECODE=1 python3 outputs/tests/self_test.py
PYTHONDONTWRITEBYTECODE=1 python3 outputs/tests/validate_package.py
PYTHONDONTWRITEBYTECODE=1 python3 outputs/scripts/case_tool.py --help
PYTHONDONTWRITEBYTECODE=1 python3 outputs/scripts/screening_pipeline.py --help
```

## Verified behavior

`self_test.py` passed the following executable checks:

1. End-to-end five-record synthetic run writes result, substantive result, screening table, ranked list, and validation report.
2. Contract-shaped result has the correct case ID and allowed `success` status; record-level pending uncertainty does not falsely imply runtime failure.
3. Counts reconcile to 5 records: 3 include, 1 pending, 1 exclude.
4. DOI URL and `doi:` forms create one identifier family.
5. The supported final/journal record is selected as canonical through declared version priority.
6. Canonical reading list has contiguous review ranks and expected deterministic order.
7. `case_tool.py validate` accepts the result JSON.
8. `case_tool.py coverage` confirms every source pointer appears exactly once.
9. `screening_pipeline.py init` creates five workbook rows.
10. A workbook missing one source row is rejected with exit 2.
11. A fabricated evidence excerpt not present at its pointer is rejected with exit 2.
12. A pending row without explicit uncertainty is rejected with exit 2.
13. Two otherwise tied records retain stable input order.
14. A custom required contract field is not guessed: the run exits 2 while preserving `substantive_result.json` and a failing validation report for manual mapping.
15. An explicit operational `run_issues` entry produces partial status and appears in top-level uncertainties.
16. Repeated malformed identifier values such as `N/A` are preserved and reported but do not trigger an automatic duplicate merge.
17. A nested contract requirement under `result` is validated; an invalid generated result is saved as `result.invalid.json` and the run fails.
18. Unsupported contract keywords such as `$ref` fail closed rather than being silently ignored.
19. A bare/extreme version-priority score is rejected.
20. Abstract evidence is rejected when a criterion permits only structured evidence.
21. A malformed non-object candidate is forced to pending even when exclusion unknowns normally pass.
22. arXiv `v1`/`v2` identifiers are grouped into one work family while source records remain separate.
23. `not_applicable` on a requirement with `unknown_action=pending` derives pending rather than silently including the record.
24. `not_applicable` on an exclusion criterion with `unknown_action=pending` also derives pending.
25. An affirmative-only exclusion with `unknown_action=pass` may still use an allowed `not_applicable` value without creating false uncertainty.

Observed output:

```text
self_test: PASS (positive workflow + coverage + contract + 16 edge/negative checks)
```

## Package validation

`tests/validate_package.py` checks dynamically rather than relying on this snapshot. An earlier passing run returned:

```json
{
  "valid": true,
  "errors": [],
  "files": 16,
  "bytes": 128621,
  "limits": {
    "max_files": 50,
    "max_file_bytes": 512000,
    "max_total_bytes": 2097152
  }
}
```

It also verifies:

- UTF-8 readability and allowed text extensions;
- no symbolic links;
- no file over 500 KB and total below 2 MB;
- valid Skill frontmatter and required invocation details;
- required scripts, references, examples, and tests exist;
- Python sources compile in memory;
- the end-to-end self-test passes without leaving bytecode in the package;
- no common credential-shaped strings are present.

## Known limits

- The official three fixed cases and their exact runtime contracts were not present in this local challenge directory, so formal-case correctness, recall, ranking gain, time savings, and score improvement are unverified.
- Exact excerpt validation covers evidence available through JSON Pointers. Binary full-text evidence still requires the runtime's actual PDF/OCR tools and an honest file/page/section locator in the final result.
- The script intentionally does not automate semantic relevance from keywords; the Agent supplies criterion-level judgments, while the program checks evidence linkage, derives gates, and enforces deterministic structure.
- This public release includes a challenge-specific `GITHUB_URL.txt`; the link must still be verified from an unauthenticated browser after publication.
