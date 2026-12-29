---
name: source-bound-citation-fact-auditor
description: Audit supplied scholarly manuscripts and their sources for citation support, factual and numerical consistency, method design, statistical reporting, argument validity, source/version status, and research-integrity disclosures. Use when the user asks for citation checking, fact checking, peer-review-style quality control, evidence verification, or a source-bound research audit. Produce traceable findings with exact source locators, calibrated severity, revision actions, explicit uncertainty, and machine-readable output; do not use for general prose polishing or unsupported topic summaries.
---

# Source-bound citation and fact audit

## Purpose

Turn a research-quality review into a reproducible evidence audit. A valid audit does **not** merely notice that a citation is present. It decomposes the manuscript claim, compares every material component with the cited source, checks source identity and status, and records an evidence chain another reviewer can follow.

The original supplied files are authoritative. Case labels, filenames, metadata services, web snippets, and this Skill are navigation aids, not substitutes for the source text.

## Start with the decisive evidence

Use the requested schema and language. Give the reviewer the issue list first, not a narrative about the audit. For each item show **location → literal claim → source and short passage → verdict on the specific mismatch → impact/severity → smallest defensible replacement**. If the material supports the main statement but not a modifier, preserve the supported part. Explain why each major issue changes the interpretation. Do not force a finding in every category.

Example: “Cooling reached 15% at every site [R1].” If R1 instead says “Cooling reached 5% at one site”, flag the magnitude as contradicted only when the metric, comparator and time match. “Every site” is unsupported, not necessarily false. Revise to “At the reported site, cooling reached 5% [R1].” If only the bibliography is available, neither number is verified: name the missing passage. If a correction changes 5% to 7%, cite both versions and the affected item; do not silently swap one for the other. Preserve separate scope and magnitude decisions, but do not multiply severity for the same underlying problem.

## Required deliverables

For every case, create `/app/output/result.json` and, unless the case contract forbids extra files:

- `/app/output/review_report.md` — human-readable report;
- `/app/output/evidence/source_register.json` — source identity, role, version, hash, access and extraction quality;
- `/app/output/evidence/claim_ledger.json` — atomic claims and audit disposition;
- `/app/output/evidence/audit_log.jsonl` — ordered actions, commands/tool calls, failures and fallbacks;
- `/app/output/evidence/locator_map.md` — how locators map to the supplied files;
- `/app/output/change_log.md` — created/changed artifacts and limitations.

`result.json` must preserve all fields required by the case's `output_contract`. At minimum it must contain the outer fields `case_id`, `result`, `evidence`, `status`, and `uncertainties`. Follow `output-contract.md` in this Skill directory.

## Non-negotiable rules

1. **Inspect actual inputs.** Read `/input/case.json`, `/input/task.md` or `task.md`, and every referenced local file. Do not infer content from a filename or domain label.
2. **No planted-defect assumption.** A case may contain no defect in a requested facet. Report checked passes and unassessed areas; never force a finding.
3. **No source, no verdict.** A citation-support verdict requires the cited source text or an explicitly stated access limitation. Metadata alone can verify identity/status, not semantic support.
4. **Quote before judging.** Every substantive finding must include the manuscript quote and the source/data/method evidence used to judge it, each with a reproducible locator.
5. **Atomic claims.** Split sentences containing multiple factual propositions. A citation may fully support one component and fail another.
6. **Calibrated language.** Distinguish confirmed error, probable problem, evidence insufficiency, reporting omission, and optional recommendation.
7. **Do not invent.** Never fabricate pages, quotes, DOI status, study methods, statistics, software execution, web access, or a missing disclosure.
8. **Separate layers.** Keep manuscript statement, source evidence, inference, verdict, severity and revision action in distinct fields.
9. **Minimal repair.** Recommend the smallest defensible change: narrow the statement, move/replace/add a citation, correct a number, add missing reporting, or mark an item for author verification.
10. **Record failures.** Extraction errors, inaccessible sources, OCR uncertainty, ambiguous references and conflicting versions belong in the output, not only in hidden reasoning.
11. **Avoid double counting.** One underlying defect gets one primary finding with secondary categories, not duplicate findings.
12. **Protect private material.** Do not upload local unpublished text to external services unless the case explicitly permits it. Prefer local extraction and identifier-only metadata queries.

## Phase 0 — Read the contract and save an honest checkpoint

1. Read the case JSON and task instructions before opening the scientific files.
2. Extract and record:
   - `case_id` exactly as supplied;
   - required review facets and excluded work;
   - required output fields/artifacts;
   - source/access constraints;
   - expected language;
   - any manuscript sections or claims explicitly in scope.
3. Create `/app/work` and `/app/output/evidence`.
4. Write an early valid `/app/output/result.json` with the correct `case_id`, `status: "partial"`, an empty findings list, and a note that inspection is in progress. Improve it incrementally.
5. Inventory all input files recursively. Record relative path, byte size and SHA-256 when hashing is available. Never alter the originals.

If instructions conflict, follow the most specific case instruction, preserve all original output-contract fields, and document the conflict.

## Phase 1 — Build a reliable text and locator layer

### Preferred extraction order

Use installed local tools and preserve page boundaries:

- searchable PDF: `pdftotext -layout` or the provided PDF text tool;
- scanned PDF: render pages, OCR only the needed pages, and mark OCR-derived quotes;
- DOCX: use an installed document parser or inspect `word/document.xml`; preserve headings, tables, notes and reference numbering;
- HTML/XML/LaTeX/plain text: parse directly while preserving section and line boundaries;
- tables/figures: inspect captions and rendered pages; use the actual table cells or figure labels, not nearby prose alone.

Create a line-numbered working copy for each text source. A locator should be stable and human-checkable, for example:

- `manuscript.pdf p. 7, Results, paragraph 2, lines 14–18`;
- `supplement.docx Table S3, row "Control", column "n"`;
- `source_R12.pdf p. 4, §2.3, paragraph 1`;
- `dataset.csv row 18, columns group,n,mean,sd`.

When printed page numbers differ from PDF page indices, record both. For OCR, include page, bounding region if available, and `extraction_quality: "ocr"`. Do not quote uncertain OCR as exact without visual confirmation.

### Source register

Assign stable IDs:

- manuscript and supplements: `M1`, `M2`, ...;
- cited or external sources: `R1`, `R2`, ...;
- data/code/registry records: `D1`, `D2`, ...;
- policies/reporting standards: `P1`, `P2`, ... .

For each source record:

```json
{
  "source_id": "R1",
  "role": "cited_source",
  "title": "...",
  "authors": ["..."],
  "year": 2024,
  "identifier": {"doi": "10...."},
  "local_path": "/input/...",
  "sha256": "...",
  "version": "version_of_record|preprint|accepted_manuscript|unknown",
  "publication_status": "current|corrected|retracted|expression_of_concern|unknown",
  "status_evidence": [{"locator": "...", "quote": "..."}],
  "accessed_at": "ISO-8601 timestamp if external",
  "text_extraction": "native|ocr|metadata_only|unavailable",
  "limitations": []
}
```

Do not label a work retracted or corrected from a search snippet. Confirm through the publisher notice, Crossmark/Crossref update metadata, PubMed/NLM record when applicable, or another authoritative record and save the exact evidence.

### Optional local replay (native text)

For repeatable source checks keep the native UTF-8 snapshots under one selected directory. Supply the exact raw byte hash plus a relative `local_path` per snapshot. For extracted documents, keep the original file identity and locator separately: snapshot equality is not original-file verification. Use `L12` or `L12-L14`, or `p3:L8-L9` on a form-feed separated snapshot, counting from 1. Keep the manuscript locator identical between its ledger record and finding. Preserve human-readable section/table context in the locator map. Use JSON arrays for both registers. No network access is needed.

## Phase 2 — Build an atomic claim ledger

Extract every in-scope checkable manuscript claim. Prioritize claims that are:

- linked to a citation;
- numerical, comparative or statistical;
- causal, universal, exclusive, superlative, first/only or novelty claims;
- central to the abstract, results or conclusion;
- dependent on method validity;
- repeated across abstract, body, table, figure or supplement;
- about publication status, ethics, registration, data or code availability.

For a compound sentence, create one ledger item per proposition. Preserve the complete sentence as context but audit each proposition separately.

Each ledger item should contain:

```json
{
  "claim_id": "C001",
  "manuscript_source_id": "M1",
  "locator": "...",
  "context_quote": "complete sentence or table cell",
  "atomic_claim": "one checkable proposition",
  "claim_type": "citation|fact|number|method|statistics|logic|norm",
  "cited_source_ids": ["R1"],
  "qualifiers": {
    "population": "...",
    "exposure_or_intervention": "...",
    "comparator": "...",
    "outcome": "...",
    "direction": "...",
    "magnitude": "...",
    "time": "...",
    "context": "...",
    "modality": "association|cause|possibility|certainty"
  }
}
```

Track all in-scope claims, not only the ones that become findings. This supports completeness and prevents cherry-picking.

## Phase 3 — Run the six-facet audit

Use `audit-rules.md` for exact labels and severity.

### A. Citation support and source identity

For each atomic cited claim:

1. Resolve the exact cited item. Check author/year/title/identifier and disambiguate similarly named works.
2. Identify the source version and any correction, expression of concern, withdrawal or retraction.
3. Locate the strongest relevant source passage, table or figure. An abstract may be enough only if the claim is itself limited to what the abstract reports.
4. Compare these dimensions independently:
   - population/object;
   - intervention/exposure;
   - comparator;
   - outcome;
   - study design and evidence type;
   - direction;
   - magnitude/number;
   - uncertainty;
   - timeframe/context;
   - causal or modal strength.
5. Assign exactly one support label:
   - `fully_supported`;
   - `partially_supported`;
   - `not_supported`;
   - `contradicted`;
   - `not_verifiable`.
6. State which components match and which do not. Citation presence alone is never evidence of support.

A review article citing a primary study can support a broad background statement, but a precise number or method claim should be checked against the primary source when available. A source's own citation does not automatically transfer support to the manuscript.

### B. Factual and numerical consistency

Check:

- abstract/body/table/figure/supplement agreement;
- sample sizes, group counts, exclusions and denominators;
- units, scales, dates, identifiers and version numbers;
- totals, percentages and rounding;
- sign/direction and category labels;
- copied values against the cited source or supplied data;
- whether a fact is current for the relevant cutoff date.

Use calculations when the necessary data are supplied. Record formula, inputs, units and output. Do not reconstruct unavailable raw data or claim a recomputation you did not perform.

Classify an internal mismatch separately from an externally false claim. If two supplied sources conflict, report the conflict and version/date context rather than choosing silently.

### C. Method and design adequacy

Judge methods against the study's own claims and design, not a generic checklist. Check as applicable:

- sampling frame, inclusion/exclusion and unit of analysis;
- comparator/control and randomization/blinding;
- exposure, intervention and outcome operationalization;
- temporal ordering for causal claims;
- replication, independence and leakage;
- preprocessing, missing data and exclusions;
- validation design and performance metric definition;
- protocol deviations and prespecified versus exploratory analyses;
- enough detail to reproduce the reported result.

A missing detail is a `reporting_omission` unless evidence shows the procedure was not done. Do not convert absent reporting into a confirmed methodological failure.

### D. Statistical reporting and interpretation

Check only what the design and supplied evidence permit:

- consistency of `n`, degrees of freedom and test statistics;
- effect estimate, uncertainty interval and exact/threshold P value;
- test/model name and assumptions;
- multiple testing or model selection when material;
- handling of missing data and repeated measures;
- difference between within-group significance and between-group difference;
- statistical versus practical/clinical significance;
- association versus causation;
- subgroup and exploratory analysis labeling;
- consistency of tables, figures and prose.

Recompute simple statistics only with sufficient inputs and show the computation. If inputs are insufficient, state the exact missing values. Do not infer fraud or data fabrication from a reporting inconsistency.

### E. Argument-chain validity

Represent important conclusions as:

`premise(s) -> method/linking assumption -> intermediate inference -> conclusion`.

Look for:

- missing premise or comparator;
- causal leap from observational association;
- ecological or cross-level inference;
- generalization beyond population, setting or timeframe;
- conclusion stronger than results;
- circular reasoning;
- mutually inconsistent claims;
- selective use of evidence.

Quote both the evidence-bearing statement and the overreaching conclusion. Explain the missing link; do not merely call it "overstated."

### F. Academic and research-integrity norms

Check only requirements relevant to the case, article type, stated journal/policy or supplied task:

- ethics approval and consent;
- trial/study registration and protocol;
- funding and conflicts of interest;
- author contributions and authorship information;
- data/code/material availability;
- permissions and attribution;
- duplicate/redundant publication;
- corrections, expressions of concern or retractions.

Absence in an excerpt is not proof of absence in the full article. If the full location was not supplied, use `not_verifiable`, not `noncompliant`. Treat optional transparency improvements as `advisory`, not confirmed defects.

## Phase 4 — Convert evidence into findings

Create one finding per distinct problem. Required finding fields:

```json
{
  "finding_id": "F001",
  "primary_category": "citation_support",
  "secondary_categories": ["logic"],
  "finding_type": "citation_mismatch",
  "disposition": "confirmed_problem",
  "severity": "major",
  "title": "Concise, specific description",
  "claim_ids": ["C001"],
  "manuscript_evidence": [{
    "source_id": "M1",
    "locator": "...",
    "quote": "...",
    "extraction_quality": "native"
  }],
  "comparison_evidence": [{
    "source_id": "R1",
    "locator": "...",
    "quote": "...",
    "access": "local_file|publisher|metadata_api",
    "accessed_at": "..."
  }],
  "citation_support": {
    "label": "partially_supported",
    "matched_components": ["population", "direction"],
    "unmatched_components": ["causal strength", "magnitude"]
  },
  "reasoning": "Why the quoted evidence warrants this disposition and no stronger one.",
  "revision": {
    "action": "narrow_claim|correct_value|replace_citation|add_citation|add_reporting|author_verify|no_change",
    "minimal_change": "Specific repair instruction",
    "replacement_text": "Only when a defensible local rewrite is possible",
    "evidence_needed": []
  },
  "confidence": "high|medium|low",
  "verification_state": "verified|partially_verified|unverified"
}
```

If the source is unavailable, do not populate a semantic support label from guesswork. Use `disposition: "needs_verification"`, `verification_state: "unverified"`, explain attempted access, and specify the evidence needed.

### Passes and unassessed items

Also record:

- `checks_passed`: source-bound checks with locators and a short basis;
- `not_assessed`: requested or relevant checks that could not be completed, with reason and required evidence.

A clean audit with zero findings is valid only if the claim ledger and checked passes show adequate coverage.

## Phase 5 — Synthesize without overclaiming

The executive summary must report:

- materials and versions actually reviewed;
- counts by disposition and severity;
- highest-priority repairs;
- coverage by the six required facets;
- sources unavailable or metadata-only;
- important uncertainties;
- whether conclusions are safe to use after the identified repairs.

Do not use an aggregate score unless the case explicitly defines one. Never invent benchmark performance, precision/recall or time savings.

## Phase 6 — Write artifacts and validate

1. Write `review_report.md` in this order:
   - scope and source inventory;
   - executive summary;
   - findings table;
   - detailed findings with evidence blocks;
   - checked passes;
   - unassessed items and uncertainties;
   - methods and reproducibility notes.
2. Write the evidence artifacts and final `result.json`.
3. If the case uses the default structure in `output-contract.md`, run:

```bash
python3 /skills/weekly-skill/check_result.py /app/output/result.json
# Only if the native-text replay profile above applies:
python3 -B /skills/weekly-skill/replay_sources.py /app/output/result.json --root /app/work/snapshots > /app/work/replay.json
```

If the installed path differs, run the copy next to this `SKILL.md`. If the case supplies a materially different schema, validate against that schema instead and do **not** distort required fields merely to satisfy the bundled default checker.
4. Confirm all referenced artifact paths exist, JSON files parse, finding IDs and claim IDs are unique, every substantive finding has a manuscript locator and evidence, and no temporary/credential files are present.
5. Set final status:
   - `success` — all required facets and deliverables completed;
   - `partial` — useful audit completed but at least one required source/facet/deliverable is missing;
   - `unable_to_determine` — inputs are insufficient for a defensible audit;
   - `failed` — execution failed before a useful review was produced.
6. Never set `success` merely because files were written.

Read `issues` before signing off. A failed match is a request to revisit the exact original, not evidence that the author fabricated a claim. Do not guess a replacement locator or alter the source to get a pass. Route scans, ambiguous passages, nontextual evidence and unsupported formats to manual review. If still unresolved, state what could not be checked and narrow the verdict. A successful replay only locates supplied passages; now check meaning, authority and currency separately.

## Failure and recovery matrix

| Condition | Required response |
|---|---|
| Cited source absent | Search only if allowed; otherwise mark `not_verifiable`, record attempts and request the source. |
| Paywall or permission failure | Use supplied text/metadata only; do not infer semantic support from metadata. |
| Scanned/garbled PDF | Render and OCR targeted pages; visually verify quoted text; lower confidence if unresolved. |
| Ambiguous reference | Record candidate identities and do not choose without matching evidence. |
| Preprint and version of record differ | Register both versions, compare the relevant claim, and cite the version actually used. |
| Correction/retraction signal | Confirm with authoritative notice/status metadata and treat downstream claim reliability separately. |
| Conflicting sources | Preserve both, describe scope/version differences, and mark the claim disputed or unresolved. |
| Missing raw data | Check reporting/internal consistency only; do not claim independent statistical validation. |
| Tool/network failure | Continue with local evidence, log the failure, and downgrade status/coverage honestly. |
| Case/output ambiguity | Preserve required fields, add explicit assumptions, and avoid destructive reinterpretation. |

## Final self-check

Before finishing, answer all of these with evidence:

- Did I inspect the actual full supplied material rather than trust labels?
- Can every finding be traced to an exact manuscript quote and locator?
- For citation verdicts, did I quote the cited source itself?
- Did I split compound claims and test scope, direction, magnitude and modality?
- Did I distinguish absence of reporting from proof of methodological failure?
- Did I distinguish internal inconsistency, external falsehood and unverifiability?
- Did I check source version/status without relying on snippets?
- Are severity and confidence justified by impact and evidence, not rhetoric?
- Did I include checked passes and unassessed items, avoiding a forced-defect audit?
- Does `result.json` satisfy the case contract and pass `check_result.py`?
- Are all limitations, failed accesses and extraction uncertainties explicit?
