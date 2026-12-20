# Method

## Why a provenance-first, run-gated pipeline

Reproduction is cheap to fake and expensive to get right. The two failure modes
that matter are (a) reporting a repository default, or a remembered value, as the
paper's parameter, and (b) reporting a number that is merely close as a
successful reproduction. This Skill closes both with two gates:

1. **A parameter, tolerance or claimed value does not enter the result unless its
   evidence resolves to an exact excerpt** in a supplied material or a pointer in
   `case.json`. A fabricated or stale excerpt fails validation.
2. **A comparison does not enter the result unless the candidate actually ran**
   and the metric resolved from its output. "Close" is graded only inside a
   declared tolerance.

## Pipeline

```
inspect   contract + materials + candidate Python functions (ast) + environment
prepare   scaffold spec.json, list what needs authoring, write an honest scaffold
author    (Agent) parameters/metrics/attributions, cross-checks and sweeps with evidence
run       subprocess per method -> metrics, logs, module sha256, environment; sweeps over a declared grid
finalize  tolerance grading, margin + sensitivity, attribution gating, cross-method
          checks, convergence orders, contract adaptation, replay + change records, REPORT.md
validate  recompute comparisons, re-grade the factor-1.0 sensitivity row, resolve
          every evidence pointer, check the shape
```

## Provenance model

Each parameter carries a value, a `source_kind` from a controlled vocabulary and
one or more evidence entries. Conflicts between the paper and code defaults are
kept, not resolved silently. Unresolved parameters are first-class gaps. See
`references/parameter-provenance-rules.md`.

## Material reading and declared provenance

A supplied material is either read or it is not, and the result says which.
Text materials are matched excerpt-by-excerpt; a **PDF paper is read page by
page** by the bounded standard-library extractor in `scripts/numerics.py`, so an
evidence pointer can carry a real `page` number and the excerpt is verified
against the text of that page. An encrypted, scanned or CID-encoded PDF that the
extractor cannot read keeps the previous `locator_only` verdict with the reading
error attached -- it is never reported `missing`, and no conclusion is invented
from unread text. See `references/material-reading-and-provenance.md`.

Alongside the run facts, the case's own declaration of a material is carried
through rather than dropped: `version`, `license`, `url`/`source_url`, `commit`,
a declared `sha256` (compared with the observed hash) and
`requires_application`. It appears in the `materials` checklist rows, in
`sources`, in the `material_provenance` field and in the
`material_provenance.json` artifact, together with observed facts (`format`,
`bytes`, `sha256`, `pages`, `page_text_chars`, per-page heads, `imports`).
Declared dependencies are reconciled with the environment snapshot and with the
imports observed by `ast` in the candidate modules into the `dependencies`
field; an import that is neither declared nor standard-library is listed rather
than silently absent.

## Running model

Candidate code is imported **by file path** in a fresh subprocess with
`importlib.util.spec_from_file_location`. Seeds are set before the call. The
return value is reduced by deterministic reducers (`references/reducer-reference.md`).
stdout, stderr, the traceback tail and wall time are captured. A candidate that
raises, times out or is missing becomes a recorded `not_run`/`timeout`, never a
crash of the report. numpy is used only if already importable and is never a
requirement.

## Comparison and attribution model

`references/tolerance-and-attribution-rules.md` defines the verdict taxonomy
(`within_tolerance`, `explained_deviation`, `unexplained_deviation`,
`no_reference`, `no_tolerance_declared`, `not_measured`, `not_run`) and the rule
that an attribution explains a deviation **only** when its cause is controlled
and its evidence resolves. This is what separates an honest "explained by a
second-order scheme" from a hand-wave.

Every graded comparison also carries:

- a `tolerance_margin` (`limit / graded deviation`), so "inside tolerance" has a
distance attached (`references/tolerance-sensitivity.md`);
- a deterministic re-grading on a multiplicative tolerance grid, whose factor
  `1.0` row must reproduce the declared verdict (checked by `validate`);
- a `classification` and a one-line `classification_basis` citing the tolerance,
margin or resolving attribution.

When a case supplies more than one plausible implementation,
`references/multiple-methods-and-convergence.md` defines the cross-method check
(direct agreement between implementations) and the convergence study (observed
order from the log-log slope of the error over a parameter grid).

## Contract adaptation

`references/contract-adaptation.md` and `OUTPUT_CONTRACT.md` describe how the
engine maps its substantive result onto whatever `output_contract` the case
declares, preserving `case_id`, required fields, types and
`additionalProperties` rules, and recording (not silently hiding) a required
field that cannot be sourced as a gap in `uncertainty.completeness`.

## What is new relative to a base Agent

- a provenance gate that makes "which value is the paper's?" auditable per
  parameter, including unit conversions, instead of a prose choice;
- page-anchored reading of a supplied PDF paper: a locator can be a real page
  number and the excerpt is verified against that page, while an unreadable PDF
  stays an honest locator instead of a fabricated citation;
- declared material provenance (version, licence, repository, commit, checksum,
  "available on request") and dependency reconciliation, so "the case declares
  v1.2.0 under MIT" is a recorded fact rather than free text that is dropped;
- a tolerance gate that makes "did it reproduce?" a graded verdict, with a
  margin and a sensitivity study rather than a bare pass/fail;
- an evidence-gated deviation ledger that refuses unsourced explanations and
  states the basis of each classification;
- a cross-method check that runs a second plausible implementation and grades
  the two against each other, not only against the paper;
- a convergence study that measures the observed order instead of repeating the
  paper's order as a fact, and refuses to call a growing error an order-p match;
- exact output-contract adaptation, including real JSON Schemas behind
  `$ref`/`$defs` and `fields`/required-only/list contract shapes, plus an ordered
  `change_records` decision log;
- broadened attribution matching: an exact `method_id` + `metric_id` key, a
  metric-wide cause or a method-wide cause is attached instead of being misfiled
  as an orphan. The status is `complete` for any produced answer, with every
  open item listed in `uncertainty.completeness.gaps`.
