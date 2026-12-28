# Minimal Call Examples (Synthetic Demo)

> **Important:** the fixture in this directory is a **synthetic toy paper**
> (`synthetic: true`) for demonstrating commands and regression tests. It is
> not a real scientific paper, not an official platform case, and the output
> below is an illustrative **synthetic example**, not a benchmark score or
> hidden-case answer. Confidence, assertion relations and dedup decisions in
> the example are synthetic author-attested data, not machine-proven facts.

Set `SKILL_DIR=/skills/weekly-skill` (the installed directory; use the local
package root instead when trying this copy). Commands can run from any working
directory; input `/input/case.json`, work `/app/work`, output `/app/output`.

## 1. Prepare the actual case input

```bash
python3 -B "$SKILL_DIR/scripts/case_prepare.py" \
  --case "$SKILL_DIR/examples/synthetic_case.json" \
  --out work/case_index.json
```

Illustrative output (synthetic fixture):

```text
case_id=SYNTHETIC-NANO-001 sources=2 blocks=16 warnings=0
```

For the official run, use:

```bash
python3 -B "$SKILL_DIR/scripts/case_prepare.py" --case /input/case.json --out /app/work/case_index.json
```

Exit code `3` means ingestion problem (e.g. `no_text_layer`); do not invent
text. Read `work/case_index.json` for the actual blocks and output contract,
then author `work/assertions.json` (see `references/field_dictionary.md`,
including `confidence`, `assertion_relations` and `dedup_decisions`).

## 2. Inspect deterministic dedup candidate hints (optional, hints only)

```bash
python3 -B "$SKILL_DIR/scripts/dedup_candidates.py" \
  --draft work/assertions.json --out work/dedup_candidates.json
```

Illustrative output on the synthetic draft:

```text
dedup_candidates: clusters=2 pairs=9 auto_merge_applied=false requires_agent_review=true
```

Candidate clusters are lexical/structural hints only. They never auto-merge or
delete assertions; negations and different-dose pairs can appear as candidates
and must be reviewed by the Agent, then recorded in `dedup_decisions`
(`kept` / `merged` / `rejected`) with rationale and located evidence.

## 3. Validate and export

```bash
python3 -B "$SKILL_DIR/scripts/review_export.py" \
  --case-index work/case_index.json \
  --draft "$SKILL_DIR/examples/synthetic_assertions_20.json" \
  --out work/demo_out
```

Illustrative output on the 20 synthetic assertions (example only):

```text
case_id=SYNTHETIC-NANO-001 status=partial assertions=20 evidence_located=19/22 unresolved=4 issues=3 fatal=0
relations valid=6/6 confidence authored=20/20 dedup candidates=2 decisions=8 merged=1 unreviewed_pairs=0
```

The `partial` status is intentional: the synthetic example includes one
cross-version quote, one repeated/ambiguous quote and one wrong locator hint.
They are exported with diagnostics and left unresolved instead of being
silently accepted. Files written: `result.json`, `nanopub.json`, `nanopub.trig`,
`assertions.csv`, `evidence.csv`, `relations.csv`, `dedup_decisions.csv`,
`dedup_candidates.csv`.

`nanopub.trig` is the deterministic W3C RDF 1.1 TriG serialization of the same
local graph: four named graphs `sub:Head`, `sub:assertion`, `sub:provenance`,
`sub:pubinfo` under `<urn:nanopub:local:<sha256-id>>#...`, using the public
`np:` nanopublication namespace plus `prov:`/`dct:`/`oa:` and local `npev:`
terms. It is **local/unpublished** (no DOI/registration/signature claim) and
byte-identical on repeated export. A quick stdlib structural check (no external
RDF parser is needed for the package self-check):

```bash
python3 -c "import sys; sys.path.insert(0,'$SKILL_DIR/scripts'); import rdf_trig; \
print(rdf_trig.lint_trig(open('work/demo_out/nanopub.trig',encoding='utf-8').read()))"
```

Expected output on the synthetic demo: `[]` (no lint problems). For real RDF
parsing/SPARQL use any W3C TriG parser (e.g. rdflib `Dataset().parse(..., format='trig')`
or Jena `riot --validate`); see `references/field_dictionary.md` §7.

Synthetic example contents: 20 assertions with authored confidence and basis
(13 high, 4 moderate, 3 low), 6 valid controlled relations covering
`supports`, `refutes`, `equivalent_or_duplicate`, `refines`,
`different_scope_or_population` plus 4 preserved `inference_premise` edges,
and 8 dedup decisions (`kept`=4, `merged`=1 true duplicate a05/a19,
`rejected`=3 including negation/duplicate-role rejections) covering all 9
candidate pairs. The merged member `a19` stays in the export with
`dedup.merged_into = "a05"`; no assertion is deleted.

## 4. Local self-check

```bash
python3 -B "$SKILL_DIR/scripts/selfcheck.py" --workdir work/selfcheck
```

Observed summary for this package version (synthetic/regression only):

```text
selfcheck: 176 passed, 0 failed; workdir=...
```

## 5. Mini binding test set

`examples/mini_suite.json` contains 9 synthetic binding-only cases (unique,
ambiguous, locator-disambiguated, wrong locator, cross-version, missing
version/source, blank quote, numeric drift). `scripts/selfcheck.py` runs all
of them against `bind.py`; they assert location status only, not semantic
support. This is a small synthetic test set, not the platform's fixed cases.
