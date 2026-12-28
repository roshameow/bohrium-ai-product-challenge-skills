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

## 6. Confidence basis (author-attested, not machine-proven)

- [ ] Every assertion has `confidence.level` from the controlled vocabulary and
      a non-empty `confidence.rationale` explaining evidence strength,
      consistency and scope limits — not a bare self-rating.
- [ ] `confidence.basis.directness` matches `epistemic_type`: direct quotes use
      `direct_report`; derived claims use `inference`; unresolved claims use
      `unresolved`.
- [ ] `evidence_strength` reflects the actually located quotes (single explicit
      quote, multiple consistent quotes, indirect/partial, premise-derived, or
      not located/assessed); `consistency` reflects conflicting evidence when a
      located contradicting quote exists; `scope` reflects verbatim qualifiers.
- [ ] Treat exported `confidence.audit.findings` as review hints only: the
      script does not prove semantic truth or confidence, and `machine_proven`
      stays `false`. Fix or explain flagged mismatches manually.
- [ ] If confidence was missing/invalid, confirm the conservative default
      (`low`/`unresolved`, `honest_partial: true`) and diagnostics are still
      visible; do not replace them with an unsupported high confidence.

## 7. Assertion-to-assertion relations

- [ ] Each relation uses a controlled type and the correct direction:
      `supports`/`refutes`/`refines` are directed `from → to`;
      `equivalent_or_duplicate` and `different_scope_or_population` are
      symmetric but still record `from`/`to`.
- [ ] `rationale` explains why the relation holds and why that direction (for
      `refines`: from is narrower/more specific than to; for `supports`/`refutes`:
      from is the established support/refutation side).
- [ ] Every `evidence_id` exists, belongs to an endpoint assertion, and is
      `located` in the requested source version. Never cite an unlocated or
      ambiguous quote as relation evidence.
- [ ] Negation or different dose/timepoint/population is not recorded as
      `equivalent_or_duplicate`; use `different_scope_or_population` or no
      relation.
- [ ] No self-loops or dangling endpoints; rejected relations are not treated
      as graph edges. `inference_premise` edges remain present alongside
      relation edges.

## 8. Semantic dedup / merge review

- [ ] Candidate clusters are treated as deterministic lexical/structural hints
      only (`candidate_only: true`, `auto_merge_applied: false`); similarity is
      not equivalence.
- [ ] Every candidate pair is reviewed and has a `dedup_decisions` record with
      non-empty rationale, existing member assertion IDs, and located member
      evidence IDs (or remains visible as an unreviewed hint/unresolved item).
- [ ] True duplicates (same proposition, polarity, qualifiers, version scope)
      may be `merged` with a representative inside the members and located
      evidence covering every member; members stay in the export with
      `merged_into` recorded.
- [ ] Negation and different dose/timepoint/population are kept or rejected as
      merge proposals, never merged; hunks with differing polarity or qualifier
      values must not be merged.
- [ ] No assertion is silently deleted; `assertions_kept_in_export` equals the
      input assertion count, and `merge_map` only lists valid merged decisions.
