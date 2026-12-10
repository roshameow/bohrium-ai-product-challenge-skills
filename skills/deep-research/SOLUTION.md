# Solution: Traceable Deep Research Skill

This package solves challenge `agent-f8fb8bda` with a reusable Skill rather than prepared fixed-case answers.

## Core chain

`input identity → dependent question graph → prospective retrieval/screening plan → source inventory → atomic evidence packets → claim ledger → conflict-aware bounded synthesis → contract audit`

Important design properties:

- reads actual files rather than trusting labels;
- distinguishes closed corpora from permitted supplementary search;
- separates studies from multiple reports;
- requires exact page/section/table/row locators and short verification quotations for key claims;
- maps support, opposition, and context to explicit claim IDs;
- separates facts, calculations, bounded inferences, proposals, and unknowns;
- treats conflicts and inaccessible evidence as visible results;
- preserves every original `output_contract` field and exact case ID;
- saves honest partial artifacts and logs failure recovery;
- avoids fabricated benchmark, novelty, completeness, and experiment claims.

## Package

See `README.md`, `SKILL.md`, `SUBMISSION.md`, and `VALIDATION.md`. The standard-library helper in `tools/research_audit.py` initializes contract-aware scaffolds and detects structural traceability errors.

Method choices are documented against PRISMA 2020, the Cochrane Handbook, SWiM, TARCiS, and GRADE boundaries in `REFERENCES.md`.

This submission includes a direct `GITHUB_URL.txt` link to the public Skill directory. Contest bonus eligibility still depends on an unauthenticated post-publication link check and platform verification.