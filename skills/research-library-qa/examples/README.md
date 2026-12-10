# Synthetic example

Everything in this directory is invented for interface and regression testing. It is not an organizer case, formal answer, scientific result, or benchmark score.

- `case.example.json` declares five synthetic questions and an output contract.
- `synthetic-library/` contains current/historical texts, an exact copy, aliases, administrative version notes, CSV data, and conflicting event records.
- `answers.example.json` illustrates atomic claims, exact quote checks, a no-evidence refusal, and a scan refusal.
- `conflicts.example.json` illustrates candidate-specific adjudication.
- `SCAN_FIXTURE.md` explains why the scan placeholder is generated only at test runtime.

Run `python3 tests/run_tests.py`; it copies this library to a temporary input tree and adds a scan marker, unreadable file, unsupported binary, symlink, and deep path before running the full index/retrieve/assemble/validate/manifest flow.
