# Pi review of the OpenCode candidate

The candidate was produced in isolated MacBook staging with `opencode-go/deepseek-v4.1-flash`, then reviewed and rerun by Pi before promotion.

## Accepted changes

- Expanded the catalog from seven to ten concepts so near-neighbours remain separate: pore volume/porosity, BET/general specific surface area, and paired/general adsorption isotherm.
- Strengthened stable-ID preservation, source deduplication by `work_id`, full before/after changes, C03 request coverage, source gaps, and deterministic regeneration tests.
- Improved scientific boundaries for approximate pore-width classes and non-unique hysteresis interpretation.
- Added strict package checks for evidence ownership, blank collected definitions/boundaries, fixture disclosure, text-only files, credential patterns, and manifest integrity.
- Preserved the explicit disclosure that the downloaded organizer manifest omitted every referenced `materials/` file.

## Pi corrections

- Case execution is deterministic Python, so final run logs record `model: null` and list OpenCode/Pi under authoring collaboration rather than claiming model inference during execution.
- Validation commands now refresh `MANIFEST.sha256` after case regeneration and before package audit.
- Added corruption tests that directly verify evidence-to-term mismatch and blank collected boundary fields are rejected.
- Replaced the pre-publication placeholder with the exact public Skill directory; anonymous access must be checked before submission.

## Remaining limits

- The included C01-C03 materials are disclosed submission-authored fixtures, not the omitted organizer materials.
- One source remains `access_failed` and contributes no evidence.
- No baseline Agent comparison was run, so no quality or efficiency gain is claimed.
- Short quotations were checked against public source text during fixture authoring; full papers are not redistributed.
