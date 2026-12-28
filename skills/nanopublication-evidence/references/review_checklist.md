# Agent Review Checklist (Manual Semantic Checks)

The scripts enforce structure and exact location. They do **not** verify
meaning. The reading Agent must check each item against the actual quoted span
and the surrounding blocks before marking an assertion `supported`.

## 1. Atomicity and relation fields

- [ ] The claim is one proposition that can be true or false; compound
      statements are split into separate assertions (or marked partial).
- [ ] `subject`, `predicate`, optional `object` and `polarity` match the
      source's direction (A reduced B vs B reduced A; higher vs lower;
      treatment vs control; subject vs comparator).
- [ ] Hedges (`may`, `suggest`, `associated with`, `only when`, `no`) are
      preserved with matching `polarity`/`claim_type`/qualifiers.
- [ ] Causal/mechanistic wording is not stronger than the source; correlation
      and speculation are not exported as established causation.

## 2. Evidence minimal sufficiency

- [ ] The quote is the smallest span that still carries the claim's subject,
      relation, direction, value and negation; it is not a clipped fragment
      that reverses meaning.
- [ ] The quote comes from the requested `source_id` **and** `version`.
- [ ] For tables/captions/footnotes, the quote includes enough header/row
      wording to identify the cell; row/column/unit scope is not silently
      merged from another row.
- [ ] Repeated text in several blocks is disambiguated by reading all
      occurrences before choosing a locator.
- [ ] Numbers, units, denominators, percentages and sample sizes in the claim
      match the located quote/qualifiers; any conversion is explained as
      inference, not presented as a quote.

## 3. Qualifiers and scope

- [ ] Timepoint, dose, temperature, sample/population, subgroup, comparator,
      assay condition and scope are listed and quoted verbatim.
- [ ] Absence of a qualifier in the claim/source is stated explicitly
      (`qualifiers: []` plus rationale), never filled by assumption.
- [ ] Limitations (`not tested above ...`, `only in ...`) remain limitations
      and are not promoted to general findings.

## 4. Location vs support vs inference

- [ ] `located` is treated only as "the exact string exists once here".
- [ ] `support.relation` and `rationale` separately justify semantic
      support/contradiction/partial support; rationale cites the quoted
      wording, not the author's belief.
- [ ] Derived statements use `epistemic_type: "inference"` with existing
      premise IDs and located supporting quotes; the claim text does not
      pretend the source states the inference verbatim.
- [ ] Contradicted claims use `role: "contradicting"`, relation
      `contradicted`; they are never counted as support.

## 5. Sources, metadata and uncertainty

- [ ] Only metadata present in input is recorded; missing title/authors/year/
      DOI/URL remain missing and are mentioned in unresolved/uncertainty.
- [ ] Version conflicts (v1 vs v2), ambiguous locations, locator mismatches
      and absent evidence are listed in `unresolved` with what is needed to
      resolve them.
- [ ] No fabricated quotes, sources, identifiers, scores, A/B claims or
      platform results; synthetic fixtures are labelled synthetic.
- [ ] The final `status` honestly reflects unresolved/failed items
      (`partial`/`failed` are acceptable and preferred over false success).
