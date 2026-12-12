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
prepare   scaffold spec.json, list what needs authoring, write an honest partial
author    (Agent) parameters/metrics/attributions with evidence
run       subprocess per method -> metrics, logs, module sha256, environment
finalize  tolerance grading, attribution gating, contract adaptation, REPORT.md
validate  recompute comparisons, resolve every evidence pointer, check the shape
```

## Provenance model

Each parameter carries a value, a `source_kind` from a controlled vocabulary and
one or more evidence entries. Conflicts between the paper and code defaults are
kept, not resolved silently. Unresolved parameters are first-class gaps. See
`references/parameter-provenance-rules.md`.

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

## Contract adaptation

`references/contract-adaptation.md` and `OUTPUT_CONTRACT.md` describe how the
engine maps its substantive result onto whatever `output_contract` the case
declares, preserving `case_id`, required fields, types and
`additionalProperties` rules, and forcing `partial` when a required field cannot
be sourced.

## What is new relative to a base Agent

- a provenance gate that makes "which value is the paper's?" auditable per
  parameter, instead of a prose choice;
- a tolerance gate that makes "did it reproduce?" a graded verdict;
- an evidence-gated deviation ledger that refuses unsourced explanations;
- an environment snapshot tied to each run and compared with the paper's claims;
- exact output-contract adaptation with honest `partial`/`refused` status.
