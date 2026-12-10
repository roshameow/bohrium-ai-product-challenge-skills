# Traceable Deep Research Skill

Submission package for challenge `agent-f8fb8bda`.

## Files

- `SKILL.md` — loadable Skill and complete runtime protocol.
- `METHOD.md` — question graph, screening, evidence packet, claim ledger, conflict, and gap methods.
- `OUTPUT_SPEC.md` — artifact formats and output-contract adaptation.
- `EXAMPLE.md` — synthetic-only minimum invocation.
- `REFERENCES.md` — method sources and boundaries.
- `SUBMISSION.md` — required reviewer-facing description.
- `SOLUTION.md` — solution overview and core chain.
- `VALIDATION.md` — local validation record.
- `MANIFEST.sha256` — SHA-256 hashes for package files.
- `GITHUB_URL.txt` — public repository location.
- `tools/research_audit.py` — standard-library initializer and structural audit.

## Install

Copy this directory as `/skills/weekly-skill`. No third-party Python packages are required by the helper.

## Run

The evaluator supplies the real case and materials. The Agent reads those files, follows `SKILL.md`, and writes actual results under `/app/output`. Do not treat the synthetic example as case evidence.

Optional helper commands are documented in `SKILL.md`. The actual case's `output_contract` always takes precedence over the recommended shapes.

## Limits

The structural audit catches missing fields, invalid JSONL, duplicate evidence IDs, and unresolved evidence references. It cannot verify scientific truth, domain validity, or formal risk of bias. Those remain part of the Agent's evidence reading and synthesis.