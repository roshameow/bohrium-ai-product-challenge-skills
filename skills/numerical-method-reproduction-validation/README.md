# numerical-method-reproduction-validation

A standalone, standard-library-only Skill for **running and validating numerical
methods from research papers**. Given a case that supplies a paper (or
materials), one or more candidate implementations, declared metrics and
tolerances, it produces a checkable reproduction record:

- a **parameter table with provenance** (paper / appendix / case / code default /
  inferred / assumed / missing, each with a resolving evidence excerpt, unit and
  any stated-to-run unit conversion); a **PDF paper is read page by page** by a
  bounded standard-library extractor, so a locator can be `page N` and the excerpt
  is verified against the text of that page;
- an **actual run** of each candidate method in an isolated subprocess, with the
  module hash, seeds, wall time, captured stdout/stderr and captured errors;
- an **environment snapshot** (python, platform, cpu count, best-effort
  scientific package versions) compared with the paper's own claims, plus a
  machine-readable **replay record** (engine version, exact commands, material
  and module hashes, seeds, timeouts);
- a **tolerance comparison** that grades each `(method, metric)` pair, with a
  **margin** and a deterministic **sensitivity study** of how fragile the
  verdict is;
- a **cross-method check** that grades two plausible implementations against each
  other, and a **convergence study** that measures the observed order over a
  step-size/step-count grid;
- a **deviation ledger** separating `explained_deviation` from
  `unexplained_deviation`, with the evidence that supports each explanation and
  the basis of each classification;
- the case's **exact output contract** in `result.json` -- whether it declares
  `properties`, a `fields` list, a required-only JSON Schema, a `$ref`/`$defs`
  schema or a bare list of field names -- with an honest `uncertainty.completeness`
  gap list and explicit refusals when evidence is missing (an open item never
  downgrades a produced answer), and an ordered `change_records` decision log;
- the **declared provenance of every material** (version, licence, repository
  URL, commit, checksum, "available on request") carried into `materials`,
  `sources`, `material_provenance.json` and the `material_provenance` field, plus
  a `dependencies` record that reconciles the case's declared dependencies with
  the environment snapshot and the candidate imports observed by `ast`.

It never fabricates a parameter, value, environment fact or cause, and never
calls a number "reproduced" without a declared tolerance.

## Install

Copy this directory to `/skills/weekly-skill` (the platform path) or run it in
place. No installation, no network, no third-party dependency is required; the
candidate code is invoked in a separate subprocess so a heavy or broken candidate
cannot affect the report.

## Quick start

```bash
python3 scripts/numerics.py inspect  --input examples/synthetic-numerics --out /tmp/inspect.json
python3 scripts/numerics.py prepare  --input examples/synthetic-numerics --work /tmp/work --output /tmp/out
cp examples/synthetic-numerics/spec.json /tmp/work/spec.json   # authored (or edit the scaffold)
python3 scripts/numerics.py run      --input examples/synthetic-numerics --work /tmp/work --output /tmp/out
python3 scripts/numerics.py finalize --input examples/synthetic-numerics --work /tmp/work --output /tmp/out
python3 scripts/numerics.py validate --input examples/synthetic-numerics --work /tmp/work --output /tmp/out
```

See `examples/minimal-example.md` and `examples/synthetic-numerics/EXAMPLE.md`.

## Layout

```
SKILL.md                       Agent-facing instructions and runtime contract
README.md                      this file
METHOD.md                      method, provenance and attribution approach
OUTPUT_CONTRACT.md             spec.json schema and contract field synonyms
VALIDATION.md                  what is tested and what remains unverified
SUBMISSION.md                  good-task / good-work / good-effect summary
GITHUB_URL.txt                 public link + in-package path
scripts/numerics.py            engine + CLI (stdlib only)
scripts/run_probe.py           isolated candidate runner (stdlib only)
tests/run_tests.py             deterministic behaviour suite (182 checks)
tests/case_shape_matrix.py     32 synthetic case shapes
tests/validate_package.py      packaging limits and hygiene checks
references/                    provenance, tolerance, sensitivity, methods,
                               convergence, replay, contract, failure, env,
                               reducers, material reading and provenance
examples/                      clearly-labelled synthetic example
```

## Tests

```bash
python3 tests/run_tests.py          # 182 behaviour checks
python3 tests/case_shape_matrix.py  # 32 case shapes
python3 tests/validate_package.py
```

## Scope and limits

- The Skill reproduces and validates the **candidate methods supplied with a
  case**. It does not run the original authors' full pipeline, access private
  repositories, or reproduce a full public benchmark.
- PDFs and other binary materials are recorded by locator when the bounded
  page extractor cannot read them (encrypted, scanned or CID-encoded text); a
  read PDF yields page-anchored, machine-verified excerpts, an unreadable one
  keeps a verified locator and reports the reading error instead of inventing
  content.
- Environment snapshots rely on `importlib.metadata`; a package that is present
  but not metadata-visible is reported `null`, never guessed.
- Attribution quality depends on the evidence the materials contain; an
  unsourced cause is never accepted as an explanation.
