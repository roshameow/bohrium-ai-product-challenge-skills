# Pi review — attempt-2 candidate

## Baseline and decision rule

This candidate starts from the exact public package that scored **87.0 (rank 1)**. The fixed C01-C03 workflow, result counts and evidence set were preserved. Changes were accepted only when they closed a reproduced contract failure or made an existing evaluator-visible claim true.

## Reproduced gaps and accepted fixes

- **Domain guard and reusable configuration:** a relabeled molecular-biology case previously emitted porous-material terms. The runner now rejects domain/subfield/scope mismatch and accepts explicit `domain_config` plus `catalog` paths for a genuinely separate domain.
- **No silent omissions:** unknown build topics and unmatched legacy rows previously disappeared. They now remain in `pending.json` with deterministic pending IDs and reasons.
- **Evidence integrity:** a non-empty fabricated quote previously passed structural audit. Evidence quote, locator, work ID, origin source and SHA-256 must now equal the frozen readable source excerpt.
- **Same-work source merging:** excerpts that exist only on an alternate entry are merged without losing their `origin_source_id`; conflicting same-ID excerpts fail.
- **Identity and provenance:** all generated database files share a deterministic `run_id`; terms record catalog/library lineage and ID redirects; run logs record catalog/domain/input hashes and the disposition of incoming legacy evidence.
- **Bilingual fidelity:** every collected catalog term now carries `definition_zh` and `definition_en`. Unsupported aliases were removed rather than retained by plausibility.
- **Retrieval UX:** `scripts/query_terms.py` supports normalized lookup by ID, Chinese/English expression, topic or alias and can display exact evidence locators.
- **Delivery consistency:** the previously advertised but absent `templates/README.md` is now present.

## Adversarial verification

The 19-test suite includes fixed-case regeneration plus: domain mismatch rejection, unknown-topic pending behavior, unmatched legacy preservation, non-empty fabricated quote rejection, deterministic run IDs, retrieval with evidence, and an isolated gene-editing build that uses a separate catalog and an excerpt available only through a same-work alternate source.

## Deliberately not added

- No model-dependent runtime, broad extraction framework or extra term volume.
- No unsupported quality/efficiency percentage; no same-budget baseline Agent comparison was run.
- No claim that the disclosed fixtures are the organizer's omitted materials.

## Remaining limits

The catalog is still intentionally small, one source remains access-failed, and structural/evidence-integrity validation is not independent scholarly peer review. Human-revision layering remains documented but the shipped results are unedited raw deterministic outputs.
