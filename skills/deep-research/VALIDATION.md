# Local Validation Record

Validation date: 2026-12-10 (isolated staging copy)

## Scope

No official fixed cases, hidden answers, or evaluator traces were available in this staging copy. Checks cover package integrity, helper behavior on synthetic contracts, manifest consistency, and public-link preservation. They do not claim scientific accuracy, benchmark gain, or official-case completion.

## Executed checks

1. `python3 -m py_compile tools/research_audit.py` under Python 3.9.16: pass.
2. Initialized and audited a synthetic JSON Schema-shaped contract with `properties`, `required`, nested objects, and arrays: `errors: 0`, `warnings: 0`.
3. Initialized and audited a synthetic example-shaped contract; the scaffold retained `status`, nested `result`, `evidence`, `uncertainties`, and `case_id`: `errors: 0`, `warnings: 0`.
4. Exercised additional contract shapes: `{required, fields}`, a top-level field-to-schema map, `$ref`/`$defs`, and `allOf`. Each scaffold preserved the expected field paths.
5. Negative checks: removing the required `result` field, citing unknown `E99` from the report, duplicating an evidence ID, and malformed JSONL each produced a nonzero audit exit with a specific error.
6. Verified all package files are UTF-8 text, non-symlinks, each under 500 KB, total under 2 MB, and count under 50. There are no binary deliverables or generated caches.
7. Verified `MANIFEST.sha256` with `shasum -a 256 -c`; every listed file matched.
8. Preserved `GITHUB_URL.txt` byte-for-byte (SHA-256 `bf97035d46688279e57c0ccf3f6d710ac95a6879d7aba7cad65c2893de4f2a1d`). The public URL returned the package directory in an unauthenticated fetch on 2026-12-10.

## Final package measurements at validation

- Files: 12 (including this record and the manifest)
- Largest file: `tools/research_audit.py`, about 19 KB
- Total size: about 58 KB
- Binary deliverables: 0
- Symlinks: 0
- Generated `__pycache__`/`.pyc` files: 0

## Interpretation

The helper's structural checks behave as intended on synthetic inputs, including several plausible `output_contract` shapes. A zero-error audit does not establish source truth or domain validity; the runtime Agent must still read actual case materials and perform the evidence protocol.
