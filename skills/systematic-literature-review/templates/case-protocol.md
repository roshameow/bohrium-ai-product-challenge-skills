# Prospective systematic-review protocol template

> Reusable template. Fill from the supplied case and task before looking at
> screening decisions. Do not invent databases, dates, hit counts or results.

## 1. Question and PICO

| element | terms (with synonyms/abbreviations) | source |
|---|---|---|
| Population / object | | |
| Intervention / exposure | | |
| Comparator (optional) | | |
| Outcome | | |

## 2. Search strategy

- Database(s): 
- Fields: title, abstract, keywords
- Execution date: `YYYY-MM-DD`
- Limits: years `____–____`; language `____`; designs `____`
- Controlled vocabulary: 
- Query:
  `TITLE-ABS-KEY(("<population>") AND ("<intervention>") AND ("<outcome>"))`
- Comparator filter (optional, separate): `("<comparator>")`

Concept-block table:

| block | role | intent | query terms | screening terms |
|---|---|---|---|---|
| P1 | population | restrict the search to the declared population or object | | |
| I2 | intervention | require the intervention or exposure concept | | |
| C3 | comparator | optional comparator filter | | |
| O4 | outcome | require the declared outcome concept | | |

## 3. Eligibility criteria (fixed and versioned before screening)

Version: `criteria-v1-____`

| id | kind | rule | operationalisation | decisive | unknown → | stage |
|---|---|---|---|---|---|---|
| C1 | requirement | | | yes/no | pending/pass | title_abstract |
| M1 | requirement | full text retrievable from supplied corpus | material file present and readable | yes | exclude | full_text |
| M2 | exclusion | editorial/erratum/retraction/news | declared publication-type field only | yes | pass | title_abstract |

Precedence: publication type → date → language → design → topic coverage → terms → declared prose → full text. A decisive requirement mismatch excludes; a decisive unknown becomes `pending`; exclusion criteria require affirmative matching text. Contradictions are recorded as deviations, not silently resolved.

## 4. Screening log (one row per record, both stages)

| record | title/abstract decision | full-text decision | final | code | reason | criterion | locator |
|---|---|---|---|---|---|---|---|
| R001 | | | | | | | `file:line "excerpt"` |

`basis = {field, offending_value, limit}` is recorded for every decision and criterion cell.

## 5. PRISMA reconciliation

```
identified = duplicates_removed + screened
screened = excluded_title_abstract + full_text_assessed
full_text_assessed = full_text_not_retrieved + excluded_full_text + included + pending
```

## 6. Extraction table (included records only)

| record | design | sample size | follow-up | effect measures | key result | limitations | setting | funding | COI |
|---|---|---|---|---|---|---|---|---|---|
| R001 | | | | | | | | | |

Each cell is `reported` + locator, `not_reported` + note, or `unknown`. Never guess a missing cell.

## 7. Quality / risk-of-bias appraisal

Domains by design family (experimental / observational / modeling / review / other). Each domain is `low`, `high` or `unclear` (unreported = `unclear`, never `low`) with a basis and locator. Overall: `high` if any domain high; `unclear` if nearly all unclear; `some_concerns` if at least one unclear; else `low`. Weights: low 1.0, some_concerns 0.8, unclear 0.6, high 0.4. State how the overall rating constrains the conclusion.

## 8. Synthesis

- Outcome groups and verb directions (`increase` / `decrease` / `no_significant_difference` / `mixed` / `not_classified`)
- Direction claim only with ≥2 classifiable records and agreement ≥0.6; otherwise bounded wording
- Meta-analysis explicitly not performed when effect measures are incommensurable, with the reason recorded
- Conflict evidence matrix: outcome group × record × direction × quality × evidence locator
- Gap claims only from the extraction table (absence of **reporting**, not absence of effect)
- Boundary claim: finite supplied corpus; no global recall claimed

## 9. Bounded proposal and constraints

- Proposal(s) derived from recorded gaps/conflicts; `status: not_tested`
- Explicit constraints (case-declared + "not evaluated in this run" + "no effect size, feasibility or resource estimate claimed")
- `not_claimed`: global completeness, novelty, completed experiments

## 10. Uncertainty and change log

- Limitations, unresolved/pending records, not-reported fields, heterogeneity, refusals/boundary notices
- Criteria version, audited screening overrides, dual-review divergences, analyst overlay accepted/rejected counts
