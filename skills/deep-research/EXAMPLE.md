# Minimal Invocation Example (Synthetic Only)

**This is an interface demonstration, not an answer to any official case.**

## Synthetic input

A case asks: “Within the three supplied reports, assess whether coating A reduces corrosion of alloy X in seawater compared with no coating, identify conflicting evidence, and propose one bounded next experiment.” The corpus is closed.

## Invocation

1. Load this Skill.
2. Read `/input/case.json`, `/input/task.md`, and all three reports.
3. Optionally initialize:

```bash
python3 /skills/weekly-skill/tools/research_audit.py init \
  --case /input/case.json --task /input/task.md \
  --work /app/work --output /app/output
```

4. Execute the protocol and audit the final files.

## Illustrative decomposition

- `SQ1`: How do reports define coating A, alloy X, seawater conditions, and corrosion outcome?
- `SQ2`: What direct comparative findings are reported?
- `SQ3`: Can differences in salinity, exposure time, coating thickness, or outcome measurement explain conflict?
- `SQ4`: What evidence limitation remains, and what experiment would discriminate between explanations?

Dependency: `SQ3` depends on extraction from `SQ1–SQ2`; `SQ4` depends on the unresolved part of `SQ3`.

## Illustrative evidence packet

```json
{"evidence_id":"E01","claim_id":["C01"],"subquestion_id":"SQ2","study_id":"S01","source_id":"R01","source_type":"supplied_full_text","epistemic_class":"source_fact","design":"controlled immersion test","population_or_system":"alloy X coupons","comparison":"coating A vs uncoated","outcome":"mass loss at 30 days","effect_or_finding":"lower mass loss with coating A","locator":"PDF p. 6; Results; Table 2, rows 3-4","quote":"[short exact source wording would appear here]","limitations":"single salinity and one batch","relevance":"direct","direction":"supports","confidence":"moderate"}
```

The placeholder quote above must be replaced with actual source text in a real run.

## Illustrative bounded synthesis

> In the supplied closed corpus, coating A is associated with lower 30-day corrosion under the conditions used in R01, but R02 reports no advantage at a different salinity and thickness `[C01; E01, E04]`. The conflict is partially explained by non-equivalent conditions; the corpus does not isolate which factor is causal `[C02; E05, E06]`. A factorial experiment varying salinity and coating thickness while holding alloy batch and measurement constant is therefore a **proposal**, not an established result `[C03]`.

## Illustrative uncertainty

- Corpus-limited: no claim of global literature completeness.
- Conflict: salinity and coating thickness change together across reports.
- Measurement: electrochemical and mass-loss outcomes are not assumed equivalent.
- Proposal: feasibility is bounded by the stated equipment and time constraints.

## Audit

```bash
python3 /skills/weekly-skill/tools/research_audit.py audit \
  --case /input/case.json --result /app/output/result.json \
  --evidence /app/output/evidence_matrix.jsonl \
  --report /app/output/report.md
```

Warnings prompt manual review; a zero-error audit does not certify scientific truth.