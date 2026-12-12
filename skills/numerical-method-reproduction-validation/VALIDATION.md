# Validation

## What is verified

`tests/run_tests.py` (94 checks, runs offline, writes only in a temp dir):

- **Contract discovery / coercion**: top-level and nested contract keys, required
  extraction, type coercion (`string`/`array`/`object`/`number`), nested object
  adaptation by normalised name.
- **Evidence resolution**: exact excerpt match, missing excerpt, missing file,
  unresolved pointer, and path-escaping rejection.
- **Probe reducers**: `identity`, `abs_max`, `l2`, `count`, `last`,
  `loglog_slope`, `diff_max_abs`; a raising candidate is data, not a crash; a
  missing module is `missing_module`.
- **Comparison logic**: `within_tolerance`, `no_tolerance_declared`,
  `not_measured`, `not_run`, `no_reference`, and the unattributed-metric case.
- **Attribution gating**: a sourced attribution yields `explained_deviation`; an
  attribution whose evidence does not resolve leaves the deviation
  `unexplained_deviation` and is recorded as a failure.
- **Timeout**: a candidate that sleeps past `timeout_seconds` is recorded as
  `timeout`, and the comparison is `not_run`; the run exits non-zero.
- **End-to-end** on the bundled synthetic example: `inspect -> prepare -> run ->
  finalize -> validate` all exit 0; `result.json` preserves `case_id`, populates
  every required field, emits no field outside `additionalProperties=false`, and
  contains no `NaN`/`Infinity`; re-running `finalize` is byte-identical; the
  expected verdicts (`within_tolerance`, `explained_deviation`,
  `unexplained_deviation`) are produced.
- **Contract adaptation edge case**: an unmappable nested required field is
  reported under `_unmapped_required` and forces the emitted `status` to
  `partial`; the default shape is used when no contract exists.
- **Failure policy**: malformed `case.json` exits 2 and still leaves a partial
  result; a missing `case.json` is tolerated; a case with no comparable metric
  refuses.
- **Spec validation**: flags a missing `invoke.module`, warns on an unknown
  `source_kind` and an unknown attribution `cause`, and requires a non-empty
  method list.
- **Material discovery**: `ast`-based discovery of candidate functions, classes,
  imports and docstrings.

`tests/validate_package.py` additionally enforces, on the shipped package:

- at most 50 UTF-8 text files, 500 KB each and 2 MB in total;
- every file is valid UTF-8 with an allowed text suffix, JSON/JSONL parses;
- no symlinks, no bytecode/`__pycache__`;
- `SKILL.md` has valid YAML frontmatter with a usable name and description and
  documents the required commands and paths;
- every Python source compiles;
- the behaviour suite passes without modifying the package file set;
- no credential-shaped string or personal absolute path is present.

## What remains unverified

- The **official comparison** against a base Agent is produced by the platform on
  the fixed cases; no such score is claimed here.
- The **real cases** were not available at build time. The bundled example is
  synthetic and clearly labelled; it exercises the interface and the verdict
  branches, not any particular paper.
- PDF and other binary materials are handled by locator only; their excerpts are
  not machine-verified (`locator_only`).
- Environment snapshots depend on `importlib.metadata` visibility; a present but
  metadata-invisible package is reported `null`.
- The `adapter` invoke mode (Agent-written wrapper around awkward candidate APIs)
  is implemented and unit-covered indirectly but not exercised by a shipped
  example.
