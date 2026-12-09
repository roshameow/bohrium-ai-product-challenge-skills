# Method: Evidence Packet and Claim Ledger Protocol

## Purpose

This protocol converts a complex research request into a reproducible chain:

`input identity → question graph → prospective plan → source inventory → screening → atomic evidence packets → claim ledger → bounded synthesis → audit`

It is designed for small-to-medium, heterogeneous source sets where exact traceability matters more than pretending that every task is a formal meta-analysis.

## 1. Question graph

A good decomposition is not a keyword list. Each subquestion must have:

- an answerable object;
- required evidence type;
- extraction fields;
- dependencies;
- a stopping condition;
- a role in the final decision.

Example dependency graph:

```text
SQ1 definitions/scope ─┬─> SQ2 direct effects ─┬─> SQ5 conclusion
                       ├─> SQ3 mechanisms/moderators ┤
                       └─> SQ4 harms/constraints ────┘
```

Parallelize only branches without unmet dependencies.

## 2. Retrieval plan

For each subquestion, prepare query families rather than one long query:

1. identity: names, acronyms, identifiers;
2. concept synonyms;
3. mechanism/process terms;
4. outcome/measurement terms;
5. design/source-type terms;
6. exclusions only when a recurring false positive is demonstrated.

Log the exact query, source/tool, date, filters, hit count, and eligible additions. Refinements should change one facet at a time so the effect is interpretable.

### Stopping conditions

Stop when one declared condition is met:

- the provided closed corpus is exhausted;
- all required evidence classes have at least one eligible record and two successive refinements add none;
- citation chaining reaches no new eligible studies;
- a stated time/tool budget is reached;
- the task's own stop condition is met.

A stop condition bounds the claim; it does not prove global completeness.

## 3. Screening accounting

Use one primary exclusion reason at full text, selected from a case-adapted controlled list such as:

- wrong object/population/system;
- wrong intervention/exposure/mechanism;
- wrong comparator;
- wrong outcome;
- wrong setting/time window;
- ineligible design/source type;
- duplicate report;
- inaccessible full text;
- insufficient information for the requested field.

Keep inaccessible records separate from scientific exclusions. Link multiple reports of one study through `study_id` to prevent double counting.

## 4. Atomic evidence packets

One packet supports one bounded proposition. Split a source passage if it contains different outcomes, populations, time points, or directions.

Required packet properties:

- stable evidence, source, report, and study IDs;
- subquestion and claim linkage;
- evidence provenance (`supplied_full_text`, `external_primary`, `official_standard`, etc.);
- exact locator and short quotation/table cell;
- extracted comparison and finding;
- limitations and relevance;
- direction relative to the claim;
- transparent confidence.

Exact quotations are verification anchors, not substitutes for interpretation. Respect quotation limits and do not reproduce unnecessary copyrighted text.

## 5. Claim ledger

A final claim is admissible only if it has:

- bounded wording;
- at least one linked evidence packet or an explicit `unknown`/`proposal` class;
- scope and exceptions;
- confidence with reasons;
- opposing/contextual evidence when present.

Suggested confidence logic:

| Level | Practical meaning |
|---|---|
| High | Direct full-text evidence, exact locator, design fit, no major unresolved contradiction for the bounded claim |
| Moderate | Useful direct evidence with one important limitation or partially explained inconsistency |
| Low | Indirect, small, methodologically limited, abstract-only, or substantially inconsistent evidence |
| Insufficient | No usable direct evidence, inaccessible support, or contradiction cannot be resolved |

These are workflow labels. Do not call them formal GRADE ratings.

## 6. Conflict adjudication

For each conflict, compare:

- whether the studies ask the same question;
- population/system and setting;
- intervention/exposure implementation;
- comparator;
- outcome definition and measurement;
- time point/dose;
- design and controls;
- sample/information size and precision;
- missingness and selective reporting;
- independence (same dataset or genuinely distinct evidence);
- plausible moderators and alternative explanations.

Possible outcomes are `explained_by_scope`, `explained_by_method`, `partially_explained`, or `unresolved`. “Mixed literature” without this comparison is not a synthesis.

## 7. Bounded gap taxonomy

Use only these forms:

- **Observed retrieval gap:** “Within sources X, dates Y, and queries Z, no eligible evidence addressed …”
- **Evidence limitation:** “Included sources did not measure/report …”
- **Proposal:** “A future study could test … under constraints …”

Avoid “no research exists,” “first-ever,” or “novel” unless a dedicated, sufficiently broad novelty search supports it—and still state the search boundary.

## 8. Change control

When the protocol changes, log:

- timestamp;
- changed field;
- old and new rule;
- reason;
- records/claims affected;
- whether conclusions changed.

Silent post-hoc eligibility changes are prohibited.

## 9. Minimum audit metrics

Report counts rather than invented quality scores:

- sources/records discovered, screened, included, excluded, inaccessible;
- unique studies versus reports;
- key claims with at least one exact locator / all key claims;
- evidence packets with full text versus abstract/metadata only;
- unresolved conflicts;
- subquestions complete, partial, or blocked;
- searches/refinements and the stopping reason.

These descriptive metrics support auditability; they are not benchmark results.