# Audit decision rules

This file is normative for `source-bound-citation-fact-auditor`. Apply labels from evidence, not intuition.

## 1. Dispositions

| Disposition | Use when | Do not use when |
|---|---|---|
| `confirmed_problem` | Supplied/authoritative evidence directly establishes a mismatch, contradiction, incorrect value, invalid inference, or applicable requirement violation. | The source is unavailable or the manuscript merely omits a detail. |
| `probable_problem` | Evidence strongly indicates a problem but one material premise remains indirect or uncertain. State that premise. | The uncertainty is so large that no directional judgment is defensible. |
| `reporting_omission` | Information necessary to evaluate/reproduce a stated method or result is absent from the complete in-scope material. | Only an excerpt was supplied or evidence shows the method was not performed. |
| `needs_verification` | A check is material but cannot be completed because source text, version, raw value, policy, or extraction is unavailable/ambiguous. | A direct contradiction is already documented. |
| `advisory` | Optional improvement, transparency enhancement, or stylistic/organizational suggestion not required to make the claim correct. | A substantive correctness or reproducibility defect exists. |
| `no_issue` | The defined check was completed and the evidence supports consistency/compliance. Put these in `checks_passed`, not the problems list. | No meaningful check was performed. |

## 2. Citation-support labels

Apply these to one atomic claim against the cited source(s).

### `fully_supported`

All material components of the claim are supported: object/population, exposure/intervention, comparator, outcome, evidence type, direction, magnitude (if stated), uncertainty, timeframe/context, and modal/causal strength. Minor wording differences do not matter.

### `partially_supported`

At least one material component is supported and at least one is absent, narrower, materially different, or stronger than the source. List matched and unmatched components. Typical examples:

- source reports association; manuscript says causation;
- source population is one subgroup; manuscript generalizes to all populations;
- direction matches but precise magnitude does not;
- source supports one clause of a compound sentence only.

### `not_supported`

The source does not provide evidence for the atomic claim, even though it may discuss the same topic. Topic overlap is insufficient.

### `contradicted`

The source provides evidence incompatible with the manuscript claim (opposite direction, different value that cannot be rounding, explicit negative result versus positive claim, etc.).

### `not_verifiable`

The source or relevant part cannot be accessed/resolved, extraction is too uncertain, or the cited item is ambiguous. This is not a negative semantic verdict.

## 3. Finding types

Use one primary type; add secondary categories when useful.

- `citation_mismatch`
- `source_identity_error`
- `source_status_risk`
- `factual_error`
- `internal_inconsistency`
- `numerical_error`
- `method_design_problem`
- `method_reporting_gap`
- `statistical_inconsistency`
- `statistical_reporting_gap`
- `interpretation_overreach`
- `argument_gap`
- `norm_noncompliance`
- `norm_reporting_gap`
- `verification_limit`

Do not label a formatting preference as a factual error.

## 4. Severity

Severity measures likely impact on the paper's scientific validity or responsible use, not how easy the edit is.

| Severity | Criteria | Examples |
|---|---|---|
| `critical` | Invalidates or reverses a central conclusion; creates serious ethical/safety risk; relies centrally on retracted/fabricated evidence without qualification; or makes the work unusable until resolved. | Main endpoint copied with opposite sign; core conclusion rests on a confirmed retracted source and no independent evidence; nonexistent ethical approval number presented as fact. |
| `major` | Materially changes an important claim, method interpretation, effect, or reproducibility; likely requires substantive revision but not necessarily rejection. | Causal claim from cross-sectional association; central citation supports only a narrower population; inconsistent primary sample size affecting analysis. |
| `moderate` | Localized substantive problem that can mislead but does not overturn the central result. | Incorrect secondary percentage; missing uncertainty for a key secondary estimate; source version mismatch with a changed value. |
| `minor` | Small, bounded correctness/traceability issue with low impact on interpretation. | One bibliographic year typo when identity is otherwise unambiguous; harmless rounding discrepancy. |
| `advisory` | Optional improvement with no established defect. | Add a persistent identifier; improve transparency beyond applicable requirements. |

### Severity constraints

- Inaccessible evidence alone is usually `needs_verification`, not `critical`.
- A retraction signal is not automatically a critical manuscript defect. Confirm status, determine whether the claim depends on the retracted work, and assess independent support.
- Reporting omissions are not proof of misconduct or method failure.
- Use `critical` sparingly and explain the direct consequence.

## 5. Confidence and verification state

### Confidence

- `high`: direct exact evidence, reliable extraction, resolved identity/version, little interpretive ambiguity.
- `medium`: evidence is adequate but one non-central ambiguity remains.
- `low`: evidence is indirect, OCR-dependent, incomplete, or version identity is uncertain.

### Verification state

- `verified`: every material premise of the finding was checked against direct evidence.
- `partially_verified`: finding is useful but one premise remains indirect/unavailable.
- `unverified`: item is a queue for follow-up, not a defect determination.

A low-confidence item cannot be stronger than `probable_problem` unless the direct evidence itself establishes the problem and confidence is low only for a non-material detail.

## 6. Evidence sufficiency

Every substantive problem finding requires:

1. exact manuscript quote/cell and locator;
2. exact comparison evidence and locator, or an explicit explanation of why no comparison source exists;
3. resolved source identity/version, when relevant;
4. a reasoning bridge that names the mismatch;
5. a calibrated disposition, severity, confidence and verification state;
6. a minimal repair and any evidence needed.

For a citation-support verdict, metadata-only evidence is insufficient. For a source-status finding, semantic article text may be unnecessary if an authoritative update notice directly establishes status.

## 7. Numerical checks

- Preserve original units and transformations.
- State formula and all inputs.
- Distinguish exact mismatch from permitted rounding.
- Percentages require a stated denominator.
- Do not derive participant-level claims from aggregate data.
- Do not recompute inferential tests without necessary data/assumptions.
- A P value does not establish effect size, importance, causality, or absence of effect.

## 8. Method and norm checks

- Check against the actual design, article type, case requirements, stated journal policy or named reporting standard.
- If only an excerpt is supplied, do not claim a disclosure is absent from the whole article.
- Missing description is a reporting gap; evidence that the procedure was omitted is a design problem.
- Normative standards can support recommendations, but they do not retroactively prove that a manuscript violated a journal requirement unless applicability is established.

## 9. Revision actions

Choose the smallest defensible action:

- `narrow_claim`
- `correct_value`
- `replace_citation`
- `add_citation`
- `remove_claim`
- `add_reporting`
- `separate_exploratory_analysis`
- `add_limitation`
- `author_verify`
- `no_change`

Only provide replacement prose when the evidence supports every word. Otherwise provide an instruction plus the missing evidence needed.

## 10. Coverage accounting

For each requested facet report one of:

- `complete`: all in-scope items checked with direct evidence;
- `partial`: useful checking completed but some sources/items unavailable;
- `not_assessed`: no defensible check possible, with reason.

Required facets:

1. factual claims;
2. citation support/source status;
3. method design/reporting;
4. statistical reporting/consistency;
5. argument chain;
6. academic/research-integrity norms.

Do not infer completeness from the number of findings. Coverage comes from the claim ledger and check log.
