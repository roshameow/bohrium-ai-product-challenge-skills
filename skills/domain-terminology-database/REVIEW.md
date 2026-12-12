# Pi review — current package

## Baseline and decision rule

This package starts from the exact published package that scored **93.0 (rank 1)**. The fixed C01-C03 workflow, collected term set, evidence set, pending states, source gaps and change counts were preserved. Changes were accepted only when they closed a reproduced contract gap or made an existing evaluator-visible claim true.

## Reproduced gaps and accepted fixes

- **Evidence fidelity per term.** Evidence rows now carry `source_version`, `source_retrieved_at`, `source_domain` and a computed `locator_kind`; the audit requires them to equal the frozen source card. Sources must state version, retrieval date and domain, and same-work aliases must agree on them.
- **Real anchors only.** A generic locator ("reading notes") previously accepted; evidence now must resolve to a page, section, table, figure, abstract, paragraph, sentence or caption anchor, or the run fails.
- **Deprecated/superseded handling.** A retired bilingual mapping (`孔容 -> porosity`) and unattested legacy aliases (`中孔`, `宏孔`) are recorded as deprecations with a `superseded_by` redirect, full legacy/accepted pairs, evidence links and request links, instead of being silently corrected or deleted.
- **Ambiguous/homonym coverage.** Six catalog ambiguity guards are emitted per case with present/absent concepts, a distinguishing criterion, a safe test and a real evidence anchor; collected terms record their guard IDs.
- **Deterministic indexing/retrieval.** Each case now emits a deterministic `index.json`; `query_terms.py` uses it as a verified shortlist and adds `--confusables`, `--deprecated` and `--check-index`.
- **Claim/anchor consistency.** The stale C01 finding that claimed `中孔/宏孔` were "kept as aliases" was corrected to match the actual data (they are unattested deprecations), removing a claim that did not resolve to the shipped records.

## Adversarial verification

The 30-test suite adds, on top of the earlier integrity checks: source fidelity propagation and anchor kinds, generic-locator rejection, missing fidelity-field rejection, same-work version-disagreement rejection, deprecation redirect resolution, ambiguity-guard partition/coverage, index determinism and reproducibility, confusable/deprecation retrieval, a bad-redirect audit rejection, and a new electrochemistry cross-domain simulation with a homonym guard.

## Deliberately not added

- No model-dependent runtime, broad extraction framework or padded term volume.
- No unsupported quality/efficiency percentage; no same-budget baseline Agent comparison was run. The reported before/after coverage counts compare the package's own recorded versions on the same fixed cases, not a model benchmark.

## Remaining limits

The catalog is intentionally small, one source remains access-failed, and structural/evidence-integrity validation is not independent scholarly peer review. The synthetic electrochemistry case is a test fixture, not a second scored domain.
