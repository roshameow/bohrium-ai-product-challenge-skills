# Translation protocol and decision tables

This resource expands `SKILL.md`. It supplies process rules, not case facts or prepared answers.

## 1. Source-unit taxonomy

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

A source unit may cross pages only when the rendered paper clearly shows one continuous paragraph. Record all pages in its locator.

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

## 3. Coreference ledger

For each ambiguous pronoun or noun phrase, record:

- segment ID and exact source phrase;
- candidate antecedent(s);
- selected antecedent and source evidence;
- whether the target language can preserve ambiguity;
- confidence and unresolved note.

Do not silently resolve source ambiguity. If target grammar forces a choice without adequate evidence, use a neutral construction or mark uncertainty.

## 4. Negation and scope checklist

Inspect every occurrence of:

- not, no, neither, without, fail to, lack;
- only, except, unless, at least, at most;
- all, each, every, some, several, few, most;
- may, might, could, can, should, likely, unlikely;
- if, when, under, given, conditional on;
- however, although, despite, whereas, rather than.

Check which predicate and clause the operator governs. Literal word presence is insufficient.

## 5. Citation attachment

A citation is preserved only when it remains attached to the same proposition. Validate:

1. exact marker or author-year string;
2. same sentence/clause support relation;
3. no movement that makes the citation appear to support an adjacent claim;
4. grouped citations remain grouped unless source structure clearly distinguishes them;
5. quotation boundaries and speaker/source attribution remain intact.

## 6. Terminology decisions

Use one of four statuses:

- `locked`: use the chosen target term for every listed occurrence;
- `provisional`: use consistently but flag for review;
- `retain_source`: preserve source spelling, optionally explain once if authorized;
- `unresolved`: do not force a translation; record alternatives and impact.

A term may legitimately have different translations only when the source uses distinct senses. Document sense-specific entries rather than allowing uncontrolled variation.

## 7. Long-document continuity state

Carry this state between batches:

- current section and rhetorical function;
- glossary version;
- abbreviation definitions already introduced;
- entities and pronoun antecedents;
- open cross-page sentence/paragraph;
- equations/figures/tables currently discussed;
- unresolved terminology or extraction issues;
- last translated source sentence and next source sentence.

Batch boundaries must follow semantic units, not token limits alone.

## 8. Protected-token boundaries

The helper protects common literal invariants: numbers and common SI/compound units, statistic values/ranges/units, equations/LaTeX, inline/fenced code, numeric citation contents, citation years, cross-reference identifiers, equation numbers, and URLs/DOIs. A statistic's symbol and operator remain translatable (`p = 0.03` → `P值 = 0.03`). It trims sentence punctuation from a URL/DOI, leaves a `doi:` label translatable, permits citation bracket/adjacent-grouping changes, and protects only the year of an author-year citation. It may miss unusual notation, a unit outside its finite list, or a nonstandard identifier. Before translation:

- inspect every protected token in context;
- add missed formulas, identifiers, gene/protein labels, or exact quotations manually;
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

Each uncertainty needs affected segment IDs, evidence, impact, and the action required for resolution.

## 10. Coverage gate

A range is complete only when:

- every frozen source ID is present exactly once in result order;
- all in-scope headings, paragraphs, captions, table text, equations/labels, footnotes, and references required by the case are represented;
- no segment is `partial` or `untranslated`;
- all five checks are pass/not_applicable;
- page and batch boundaries have been reviewed;
- exclusions are explicitly authorized by scope.

Do not calculate completeness from word count alone.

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

- last completed segment;
- affected page/section;
- unresolved source image or phrase;
- alternatives considered;
- glossary state;
- exact next action (rerender page, inspect equation, consult domain terminology, or clarify scope).
