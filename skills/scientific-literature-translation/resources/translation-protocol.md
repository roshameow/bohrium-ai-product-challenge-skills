# Translation protocol and decision tables

This resource expands `SKILL.md`. It supplies process rules, not case facts or prepared answers.

## 1. Source-unit taxonomy and reading order

| Kind | Unit boundary | Translation rule |
|---|---|---|
| title | full title/subtitle | preserve claim strength; do not add novelty or significance |
| heading | one heading | keep hierarchy and numbering |
| paragraph | semantic paragraph | preserve one-to-one ID even if target syntax changes |
| caption | complete figure/table caption | preserve panel labels, abbreviations, and citation/reference relation |
| table_cell | logical cell or header | preserve row/column meaning; do not turn labels into claims |
| equation | equation plus label/definition | preserve symbols and numbering; translate explanatory text only |
| footnote | one note | keep attachment to its source marker |
| reference | one bibliography entry | follow case rule; never invent metadata |

Reading order is part of the evidence, not a formatting preference:

- extract from the actual source; render only pages whose order or symbols are doubtful;
- a paragraph may cross a page or column only when the rendered page clearly shows one continuous paragraph, and both locators must be recorded;
- split paragraphs that extraction merged, but do not split a sentence because a column or page ends;
- never duplicate a segment to cover two columns; assign it once, in the order a human reads it;
- before translation, count segments by kind/page and compare against the source so a missing page or column is visible.

## 2. Relation-preservation matrix

| Source relation | Preserve as | Forbidden shift |
|---|---|---|
| associated/correlated with | association | causes, determines, drives |
| may/could/suggests | bounded possibility | proves, establishes, demonstrates |
| not all / only some | limited quantifier | none / all |
| unless / only when / under X | condition | unconditional statement |
| despite / although | concession | simple conjunction or causation |
| relative to named baseline | same comparison | absolute increase/decrease |
| participant reported | self-report | independently observed fact |
| proposed/planned | future or proposal | completed method/result |
| example/simulation | example/simulation | empirical observation |
| no significant difference | null statistical finding | equivalence or identical effect |

Claim-strength ladder (do not move a claim up or down without source warrant):

`may < suggest/associated < predict < cause < demonstrate/prove`

A hedge, attribution, or limitation is part of the claim. Removing it strengthens the paper's conclusion.

## 3. Coreference and entity ledger

For each ambiguous pronoun or noun phrase, record:

- segment ID and exact source phrase;
- candidate antecedent(s);
- selected antecedent and source evidence;
- whether the target language can preserve ambiguity;
- confidence and unresolved note.

Also carry named entities, abbreviations, and recurring methodological labels across batches. Define an abbreviation at its first source definition and use the same expansion/short form thereafter. Do not silently resolve source ambiguity; if grammar forces a choice without evidence, use a neutral construction or mark uncertainty.

## 4. Negation, modality, and scope

Inspect every occurrence of:

- not, no, neither, without, fail to, lack;
- only, except, unless, at least, at most;
- all, each, every, some, several, few, most;
- may, might, could, can, should, likely, unlikely;
- if, when, under, given, conditional on;
- however, although, despite, whereas, rather than.

Check which predicate and clause the operator governs. Literal word presence is insufficient. In Chinese, be especially careful with 并非/未/无/仅/至少/至多/除非/在……条件下 and with scope over a list or comparison.

## 5. Citation attachment

A citation is preserved only when it remains attached to the same proposition. Validate:

1. exact marker or author-year string;
2. same sentence/clause support relation;
3. no movement that makes the citation appear to support an adjacent claim;
4. grouped citations remain grouped unless source structure clearly distinguishes them;
5. quotation boundaries and speaker/source attribution remain intact.

Do not merge two claims with different citations, and do not move a citation across a sentence boundary to make the target read more smoothly.

## 6. Terminology decisions and backfill

Use one of four statuses:

- `locked`: use the chosen target term for every listed occurrence;
- `provisional`: use consistently but flag for review;
- `retain_source`: preserve source spelling, optionally explain once if authorized;
- `unresolved`: do not force a translation; record alternatives and impact.

Maintain occurrences across the whole requested scope, not just the current batch:

| Location | What to verify |
|---|---|
| title | key term and claim strength |
| abstract | same term, abbreviation definition, and result wording |
| body | every occurrence, including methods and discussion |
| captions/tables | same term and panel labels |
| conclusion | same term and no strength drift |

Backfill procedure after the full draft:

1. collect the source terms and their chosen targets;
2. search translated title, abstract, body, captions, and conclusion for competing renderings;
3. choose one target per sense, replace earlier variants, and update `occurrence_ids`;
4. record the decision and affected segments in `change_record`;
5. keep genuinely distinct senses as separate entries rather than forcing one rendering.

A term may legitimately have different translations only when the source uses distinct senses. Document sense-specific entries rather than allowing uncontrolled variation.

## 7. Long-document continuity state

Carry a compact continuity card between batches:

- current section and rhetorical function;
- glossary version;
- abbreviation definitions already introduced;
- entities and pronoun antecedents;
- open cross-page sentence/paragraph;
- equations/figures/tables currently discussed;
- active claims, conditions, and comparison baselines;
- unresolved terminology or extraction issues;
- last translated source sentence and next source sentence.

Batch boundaries must follow semantic units, not token limits alone. At every page, column, section, and batch boundary, compare the last two source sentences before the boundary with the first two after it. Confirm that nothing is omitted, repeated, or reassigned to the wrong segment.

## 8. Protected-token boundaries

The helper protects common literal invariants: numbers and common SI/compound units, statistic values/ranges/units, equations/LaTeX, inline/fenced code, numeric citation contents, citation years, cross-reference identifiers, equation numbers, and URLs/DOIs. A statistic's symbol and operator remain translatable (`p = 0.03` → `P值 = 0.03`). It trims sentence punctuation from a URL/DOI, leaves a `doi:` label translatable, permits citation bracket/adjacent-grouping changes, and protects only the year of an author-year citation. It may miss unusual notation, a unit outside its finite list, or a nonstandard identifier. Before translation:

- inspect every protected token in context;
- note missed formulas, identifiers, gene/protein labels, or exact quotations and preserve them by direct comparison;
- never treat placeholder survival as proof that its semantic attachment is correct;
- after restoration, verify each literal token occurs once in the correct segment and clause.

Literal comparison is intentionally narrower than "same meaning". It accepts Unicode NFKC forms (for example full-width digits, `℃`, and micro signs), dash/minus and range separators (`1–3`/`1至3`/`1~3`), superscript/subscript versus caret notation, thousands separators, and insignificant spacing. It still requires the same digit sequence and unit spelling. Code and URL/DOI tokens are compared exactly. It does not accept translated unit words, reordered citation groups, or changed identifiers, and it cannot verify that a surviving literal modifies the same clause.

## 9. Uncertainty taxonomy

Use structured uncertainties for:

- `source_unreadable`
- `reading_order_uncertain`
- `formula_or_table_ambiguous`
- `terminology_unresolved`
- `coreference_ambiguous`
- `source_truncated`
- `source_conflict`
- `scope_ambiguous`
- `tool_failure`

Each uncertainty needs affected segment IDs, evidence, impact, and the action required for resolution. Marking a guess as "uncertain" does not make it a translation; leave unreadable text unguessed.

## 10. Coverage and readable-output gate

A range is complete only when:

- every frozen source ID is present exactly once in result order;
- all in-scope headings, paragraphs, captions, table text, equations/labels, footnotes, and references required by the case are represented;
- no segment is `partial` or `untranslated`;
- all five checks are pass/not_applicable;
- page and batch boundaries have been reviewed;
- exclusions are explicitly authorized by scope;
- `bilingual.md` contains the same segments in readable order, with every untranslated item marked.

Do not calculate completeness from word count alone. A machine JSON that is complete but unreadable is not the only deliverable; a readable file that silently omits paragraphs is not complete.

## 11. Quality without embellishment

Good scientific translation may restructure syntax but must not:

- explain an undefined term unless the source does;
- replace a cautious source with a confident target statement;
- make implicit causality explicit;
- add transition logic absent from the source;
- merge separate claims with different citations;
- omit repeated wording when the repetition changes subject, condition, or evidence;
- normalize conflicting source statements into one coherent story.

## 12. Human handoff

A partial result should let a reviewer continue immediately. Include:

- last completed segment and next segment;
- affected page/section and locator;
- unresolved source image or phrase;
- alternatives considered;
- glossary/backfill state;
- exact next action (rerender page, inspect equation, consult domain terminology, or clarify scope).

The `bilingual.md` file should show the completed and incomplete ranges plainly, with the same segment IDs used in `result.json`.
