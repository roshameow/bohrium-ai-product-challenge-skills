# Validation

## What is verified

`tests/run_tests.py` (182 checks, runs offline, writes only in a temp dir):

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
  `timeout`, and the comparison is `not_run`; `run` still exits 0 because the
  failure is reported as data, not as a toolchain error.
- **End-to-end** on the bundled synthetic example: `inspect -> prepare -> run ->
  finalize -> validate` all exit 0; `result.json` preserves `case_id`, populates
  every required field, emits no field outside `additionalProperties=false`, and
  contains no `NaN`/`Infinity`; re-running `finalize` is byte-identical; the
  expected verdicts (`within_tolerance`, `explained_deviation`,
  `unexplained_deviation`) are produced.
- **Contract adaptation edge case**: an unmappable nested required field is
  reported under `_unmapped_required` and as a gap; it no longer rewrites the
  emitted `status`; the default shape is used when no contract exists. A
  contract that declares no status still gets the runtime-required `status`.
- **Failure policy**: malformed `case.json` exits 2 and still leaves a partial
  artefact (there is no spec to answer from); a missing `case.json` is
  tolerated; a case with no comparison and no successful run reports `refused`.
- **Validate exits 0 whenever it wrote its report**: `valid: false`, the error
  list, evidence failures and attribution failures are the signal; a produced
  artefact is described, not rejected with a non-zero exit.
- **Spec validation**: flags a missing `invoke.module`, warns on an unknown
  `source_kind` and an unknown attribution `cause`, a unit change without a
  conversion note, an unknown tolerance kind, an empty sweep grid, an unknown
  cross-check target and a malformed tolerance-factor grid, and requires a
  non-empty method list.
- **Rigor extensions**: `tolerance_margin` (`limit / graded deviation`, including
  the zero-deviation and exact cases) and the sensitivity grid (factor 1.0
  reproduces the verdict; the first passing factor is reported); the cross-method
  check (`within_tolerance`, `method_deviation`, `not_computable`); the log-log
  slope; convergence order match and convention selection; and the replay record
  (engine version, commands, module hashes, repeats).
- **Material discovery**: `ast`-based discovery of candidate functions, classes,
  imports and docstrings.
- **Contract shapes (attempt 3)**: `fields`-as-a-list, required-only JSON Schema,
  `$ref` + `$defs` unwrapping, a bare list of field names and a list of
  `{"name": ...}` objects all emit exactly their declared keys; a non-schema
  contract never raises.
- **Attribution breadth (attempt 3)**: a metric-wide attribution (no `method_id`)
  and a method-wide attribution (no `metric_id`) both explain their comparisons
  and are not misfiled as orphans.
- **Convergence trend (attempt 3)**: an error that grows with the swept
  parameter is `order_match: false` (divergence), an exactly-zero error is
  `order_match: null`, and a decaying error is unchanged.
- **Change records (attempt 3)**: the default shape carries an ordered
  `change_records` log with declared entries first and a closing validated step;
  the `change_records` contract synonym maps.
- **Material edges (attempt 3)**: zero-byte and malformed-JSON materials are
  inventoried and degraded to text; an over-size material is `locator_only`.
- **Page-anchored reading and declared provenance (attempt 5)**: a PDF built at
  test time with FlateDecode content streams is read page by page (literal
  strings with escaped parentheses included); an excerpt is resolved to the real
  page that carries it with `level: exact`, `page` and `pages` recorded; an
  excerpt that is not in the extracted text stays a verified `locator_only`
  (never a false failure); a plain text material still resolves exactly; a case
  that declares a material `version` / `license` / `url` / `requires_application`
  has those carried into the checklist and the source inventory; a non-PDF source
  gains no `pages` field; a declared `>=3.9` dependency is reconciled with the
  observed interpreter; and the `material_provenance.json` artifact carries the
  page count, extractability and per-page heads.

`tests/case_shape_matrix.py` (32 synthetic shapes, offline, temp dir only)
exercises the case *shapes* rather than the logic: missing parameters,
contradictory paper/code values, unit conversions and missing conversion notes,
tolerance edges (`claimed == 0`, `absolute_or_relative`), raising/missing/timing-
out candidates, two valid implementations, cross-method disagreement, materials
with no runnable code, convergence order mismatch, short and truncated sweeps,
the default shape without a contract, a strict contract with an unmappable
required field, malformed `case.json`, binary materials, and deterministic
re-finalize with sweeps. Attempt 3 adds non-convergent and exactly-converged
sweeps, four more contract shapes (`fields` list, required-only, `$ref`/`$defs`,
bare name list), metric-wide attribution, over-size / zero-byte / malformed-JSON
materials, a metric unit mismatch and the change-record log. See
`references/case-shape-matrix.md`.

`tests/validate_package.py` additionally enforces, on the shipped package:

- at most 50 UTF-8 text files, 500 KB each and 2 MB in total;
- every file is valid UTF-8 with an allowed text suffix, JSON/JSONL parses;
- no symlinks, no bytecode/`__pycache__`;
- `SKILL.md` has valid YAML frontmatter with a usable name and description and
  documents the required commands and paths;
- every Python source compiles;
- the behaviour suite and the case-shape matrix pass without modifying the
  package file set;
- no credential-shaped string or personal absolute path is present.

## What remains unverified

- The **official comparison** against a base Agent is produced by the platform on
  the fixed cases; no such score is claimed here.
- The **real cases** were not available at build time. The bundled example is
  synthetic and clearly labelled; it exercises the interface and the verdict
  branches, not any particular paper.
- PDF and other binary materials are read page by page when the bounded
  extractor can decode them; an encrypted, scanned or CID-encoded PDF is still
  handled by locator only and the reading error is reported instead of content
  being invented. The extractor is not a full PDF renderer: unsupported filters,
  embedded-font CMaps and image-only pages are outside its scope.
- Environment snapshots depend on `importlib.metadata` visibility; a present but
  metadata-invisible package is reported `null`.
- The `adapter` invoke mode (Agent-written wrapper around awkward candidate APIs)
  is implemented and unit-covered indirectly but not exercised by a shipped
  example.
