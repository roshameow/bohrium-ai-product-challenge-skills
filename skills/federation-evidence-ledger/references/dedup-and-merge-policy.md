# Deduplication and merge policy

## Exact identity

Normalize DOI, PMID, PMCID and arXiv identifiers separately. A shared valid persistent identifier is sufficient for automatic clustering unless another persistent identifier conflicts. Conflicting DOI/PMID/PMCID/arXiv values block automatic merge and create a manual-review pair.

Do not merge because two source URLs, internal record IDs or citation strings look alike.

## Fuzzy candidates

The pair report exposes:

- normalized title sequence/token similarity;
- author-family overlap;
- year difference/agreement;
- normalized venue similarity;
- persistent identifier relation/conflicts;
- weighted score, threshold and rule.

Fuzzy evidence may auto-merge only when title, overlapping authors, exact year, compatible venue and the composite threshold all satisfy the published rule. Probable but incomplete evidence becomes `manual_review`; lower support is `distinct`. Similar title with no corroborating author/year/identifier evidence never auto-merges.

The executable writes the active numerical weights and thresholds into every `substantive_result.json`; those runtime values are authoritative for that version.

## Manual review

A review item must show both record IDs, source IDs, source pointers, component scores, identifier conflicts, decision and reason. Reviewing a pair requires checking actual source material; a reviewer decision is not assumed by the Skill.

## Field merge

For each automatically clustered field:

1. collect non-empty candidates with source ID and pointer;
2. normalize only for comparison, not for erasing original values;
3. rank by support count, declared source priority, completeness and stable input order;
4. keep the winner, rule and all alternatives;
5. set state `conflicting` when normalized candidates materially disagree.

Authors use normalized family/given/display identities but preserve source candidate lists. Missing data never defeats an actual value. An unsupported field remains `not_applicable`; an explicitly unknown value remains `unknown`.

## Versions and notices

Preprint/final, correction, update and retraction records are not silently collapsed by relation alone. Source-provided relations and flags remain visible even when bibliographic records share an identifier. The Skill does not independently verify current retraction status.
