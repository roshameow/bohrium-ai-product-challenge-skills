# Protocol and eligibility criteria

## PICO / concept blocks

Sources, in order of precedence:

1. explicit case fields `population`, `intervention`/`exposure`, `comparator`,
   `outcome` (plus `*_synonyms`/`*_terms`/`*_keywords` enrichment);
2. `search_terms`/`keywords`/`concepts`/`controlled_vocabulary`/`mesh_terms`/
   `synonyms` as a single concept block;
3. the research question, segmented on stop-words and punctuation (up to four
   surviving phrases), each becoming one block.

Each block stores `block_id`, `role`, `label`, `terms`, `query_terms`, `intent`
and `source`. The source string shows the exact field or the phrase "question
segmentation", so the derivation is auditable. `terms` drive screening;
`query_terms` only broaden the executable query (parenthesised abbreviations and
`or`-separated alternatives) without silently relaxing eligibility.

## Search string

For one block: `("term 1" OR "term 2" OR ...)`; blocks are joined with `AND`.
The executable form is `TITLE-ABS-KEY(<boolean>)`; the plain Boolean string and
an optional comparator filter are also emitted. Databases are the case's declared
list, else the distinct `database` values of the records, else "none supplied".
The protocol records fields (`title`, `abstract`, `keywords`), date/language/
design limits, execution/search date, declared controlled vocabulary (or "none
declared"), per-block `intent`/`query_fragment` in `search.search_blocks`, and
`executed_against` (the supplied corpus snapshot, offline). A reusable copy is in
`templates/search-protocol.json`; a reusable criteria copy is in
`templates/eligibility-criteria.json`.

## Criteria compilation

Criteria are compiled **before** any record is screened and are stored in
`criteria.json`. Each criterion has: `criterion_id`, `kind`
(`requirement`/`exclusion`), `label`, `check`, `params`, `decisive`,
`unknown_action`, `stage`, `source`, `operationalisation`. The compiled object
is versioned before screening as `criteria-v1-<digest>` in
`protocol.eligibility.criteria_version` and `run_manifest.criteria_version`.
Every criterion cell and every final decision carries
`basis = {field, offending_value, limit}`.

### Declared criteria mode

When the case declares inclusion/exclusion criteria, they are operationalised:

| criterion text contains | check |
|---|---|
| a year range plus a time word | `date` with parsed bounds |
| a language word (English/Chinese/英文/中文) | `language` |
| a design word plus design context | `design` against detected design cues |
| anything else | `declared_prose`: its salient terms matched lexically |

The exact operationalisation sentence is stored on the criterion. A declared
exclusion criterion excludes only when its text is affirmatively matched.

### Derived criteria mode

When no criteria are declared:

- **C1 topic coverage** — title/abstract must cover all required PICO blocks
  (population, intervention, outcome when they exist); threshold = the number of
  required blocks. A title-only record is `pending`.
- **C2 outcome presence** — non-decisive; records an eligible outcome mention.
- **C3 design** — only when the case declares eligible designs.
- **C4 publication window** — only when a year window is declared.
- **C5 language** — only when language limits are declared.
- **M1 full text retrievable** — mechanical, full-text stage, applied only when
  the corpus contains at least one full text.
- **M2 non-research publication type** — mechanical; excludes only declared
  `editorial`/`erratum`/`retraction`/`expression_of_concern`/`news`/`paratext`.
  A missing publication type is never an exclusion.

### Precedence and conflicts

Checks run in a fixed order (publication type → date → language → design →
topic → terms → declared prose → full text). The first failing decisive gate
becomes the reported `exclusion_code`; every failing gate is still listed under
`failed_gates`, so display order never hides a second reason. If two criteria
contradict each other, the contradiction is recorded as a deviation rather than
silently resolved in favour of the convenient reading.

## Decision semantics

| kind | match | mismatch | unknown |
|---|---|---|---|
| `requirement` | passes | excludes if decisive | `pending` when `unknown_action=pending`, else pass |
| `exclusion` | excludes if decisive | condition absent | per `unknown_action` |

Exclusion codes: `off_topic`, `wrong_population`, `wrong_outcome`,
`wrong_design`, `outside_date`, `wrong_language`, `wrong_publication_type`,
`full_text_not_available`, `declared_exclusion`, `duplicate`.

"Insufficient information" is never an exclusion code; it becomes `pending`.

## Search term intent and provenance

Each block's `intent` states why the block exists (population restriction,
required intervention, optional comparator filter, required outcome, or a
question-segmentation concept). Every block records its `source` pointer so a
reviewer can see whether a term came from the case or from question segmentation.

## Dual review

`screening_workbook.json` supports one reviewer or two:
`reviewer_a_decision` / `reviewer_b_decision`. Agreement is applied and logged.
A disagreement is output as `pending` with a `divergence` marker and listed in
`run_manifest.dual_review` and `uncertainty.limitations` (never resolved
silently); filling `reviewer_decision` records the adjudicator's decision and
the prior divergence.
