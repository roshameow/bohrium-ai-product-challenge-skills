# Decision, deduplication, and ranking rules

Generic procedure only; not a prepared answer to a formal case.

## Evidence hierarchy

Use the most specific supplied evidence available:

1. supplied full text or structured study fields;
2. abstract;
3. explicit title plus reliable metadata;
4. export/source label;
5. third-party or synthetic screening opinion.

Lower-level evidence cannot override contrary higher-level paper evidence. Title-only evidence supports only what the title explicitly states. Opinions are provenance, not paper facts.

## Criterion semantics

| kind | match | mismatch | unknown | not_applicable |
|---|---|---|---|---|
| requirement | passes | excludes when decisive | follows `unknown_action` | follows `unknown_action` |
| exclusion | excludes when decisive | condition absent | follows `unknown_action` | follows `unknown_action` |
| preference | rank credit | no credit | no credit | no credit |

Every match/mismatch needs an exact excerpt and locator. Every unknown needs the missing fact. `not_applicable` means the criterion truly does not apply to that evidence role, not “not checked”; for a hard criterion it remains pending whenever `unknown_action=pending`.

## Decision boundaries

- **Include:** no decisive exclusion and no pending hard gate.
- **Pending:** decisive unknown, policy conflict, unresolved evidence conflict, or malformed/missing decisive material.
- **Exclude:** affirmative supplied evidence triggers a decisive exclusion or contradicts a decisive requirement.

Missing information is never itself proof of mismatch. Confidence exposes evidence strength but cannot change the gate.

## Duplicate/version rules

| Evidence | Action |
|---|---|
| Same valid DOI/PMID/arXiv | automatic identifier family; inspect version/status |
| Same normalized title + compatible authors/year | probable warning; manually verify |
| Similar title only | do not merge |
| Preprint/final | same family only with supported relation; preserve both records |
| Protocol/results, correction/article, commentary/target, secondary/primary report | related, not duplicate by default |
| Conflicting identifiers/authors/years | keep separate or pending |

A canonical member is a reading-list representative, not erasure. Every source record keeps its own disposition, evidence, uncertainty, and cluster membership.

## Evidence roles

- `core_direct`: directly answers the target question in the required evidence role.
- `core_partial`: directly relevant but misses a non-hard component.
- `supporting_method`: method, assay, dataset, or protocol support.
- `background_context`: context, synthesis, or framing rather than direct target evidence.
- `unclear`: supplied evidence cannot establish the role.

The question determines role priority. Reviews and original studies have no universal ordering.

## Stable ranking

Default lexicographic key:

1. include, pending, exclude;
2. configured role order;
3. hard requirement matches descending;
4. explicit preference matches descending;
5. evidence specificity descending;
6. supported version priority descending;
7. original input index ascending.

Use the case's rule when it differs. Citation count, prestige, recency, and peer-review status are not generic relevance features. If a numeric score is required, expose integer components and still use the tuple for ties.

## Uncertainty and conflict

Separate:

- **missing:** field or source absent;
- **ambiguous:** supplied wording supports more than one reading;
- **conflicting metadata:** supplied fields disagree;
- **policy conflict:** criteria clauses disagree;
- **opinion conflict:** labels/reviewers disagree;
- **access failure:** named material cannot be read.

State the exact fact needed to resolve each item. Do not collapse these categories into a generic low confidence.

## Audit language

Prefer:

- “Among the 9 supplied records…”
- “The abstract explicitly states…”
- “This remains pending because the supplied fields do not identify…”
- “Records 2 and 7 share normalized DOI … and form one identifier family.”
- “The supplied opinions conflict; the paper evidence supports…”

Avoid:

- “This is all literature on the topic.”
- “Experts agreed” without actual human provenance.
- “Definitely irrelevant” from keyword absence.
- “Duplicate” from title similarity alone.
