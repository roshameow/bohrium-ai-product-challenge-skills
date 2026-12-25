# Minimal example (synthetic, illustrative)

Everything here is **synthetic** and marked as such. It is not an organizer case,
not a formal test case, and the output excerpt is **illustrative only** — it is
not an official answer and not a benchmark result. The numbers below come from
running the shipped engine on `examples/synthetic-review/`.

## Input

`examples/synthetic-review/case.json` (abridged):

```json
{
  "case_id": "synthetic-slr-001",
  "_synthetic": true,
  "research_question": "Does intermittent fasting improve glycaemic control in adults with type 2 diabetes?",
  "population": "adults with type 2 diabetes",
  "intervention": "intermittent fasting",
  "comparator": "continuous energy restriction or standard diet",
  "outcome": "glycaemic control (HbA1c)",
  "languages": ["English"],
  "date_range": "2018-2024",
  "databases": ["PubMed", "Embase", "CNKI"],
  "materials": ["src-01.md", "src-02.md", "src-03.md", "src-04.md", "src-06.md", "src-08.md", "src-09.md"],
  "records": [ { "id": "S01", "title": "...", "abstract": "...", "year": 2020, "doi": "10.1000/syn.2020.001", "file": "materials/src-01.md" }, ... ],
  "output_contract": {
    "fields": {
      "case_id": "string",
      "status": {"type": "string", "enum": ["complete", "partial", "failed"]},
      "review_question": "string",
      "search_protocol": "object",
      "prisma": "object",
      "screening_records": "array",
      "extraction_table": "object",
      "quality_appraisal": "object",
      "synthesis": "object",
      "conflicts": "array",
      "research_gaps": "array",
      "uncertainty": "object",
      "refusals": "array"
    },
    "required": ["case_id", "status", "review_question", "prisma",
                 "screening_records", "synthesis", "uncertainty"],
    "additionalProperties": false
  }
}
```

The corpus contains 10 records: 1 duplicate DOI, 1 editorial, 1 Chinese-language
paper while the case limits to English, 1 off-topic record (adults without
diabetes), 1 record without a supplied full text, and 5 eligible studies.

## Call

Run from the package root (or replace `scripts/slr.py` with the absolute
`/skills/weekly-skill/scripts/slr.py`); every command works from any cwd with
`python3 -X utf8` and `PYTHONDONTWRITEBYTECODE=1`:

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -X utf8 scripts/slr.py inspect  --input examples/synthetic-review
PYTHONDONTWRITEBYTECODE=1 python3 -X utf8 scripts/slr.py prepare  --input examples/synthetic-review --out-dir work/review --run-at 2026-01-01
PYTHONDONTWRITEBYTECODE=1 python3 -X utf8 scripts/slr.py finalize --input examples/synthetic-review --out-dir work/out   --run-at 2026-01-01
PYTHONDONTWRITEBYTECODE=1 python3 -X utf8 scripts/slr.py validate --input examples/synthetic-review --result work/out/result.json
PYTHONDONTWRITEBYTECODE=1 python3 -X utf8 scripts/evaluate_result.py --result work/out --input examples/synthetic-review
```

Optional evidence-grounded analyst pass (every locator must resolve to a literal
substring of the supplied text; rejected entries are reported, never merged):

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -X utf8 scripts/slr.py locate \
  --input examples/synthetic-review --find "HbA1c decreased significantly"
# copy a returned locator into /tmp/analysis.json (see templates/analysis-overlay.json)
PYTHONDONTWRITEBYTECODE=1 python3 -X utf8 scripts/slr.py check-analysis \
  --input examples/synthetic-review --analysis /tmp/analysis.json
PYTHONDONTWRITEBYTECODE=1 python3 -X utf8 scripts/slr.py finalize \
  --input examples/synthetic-review --out-dir work/out --run-at 2026-01-01 \
  --analysis /tmp/analysis.json
```

## Illustrative output (excerpt, example only — not an official answer)

```json
{
  "_illustrative": true,
  "_note": "Excerpt of the shipped synthetic example output; not an organizer case, not an official answer.",
  "case_id": "synthetic-slr-001",
  "status": "complete",
  "review_question": "Does intermittent fasting improve glycaemic control in adults with type 2 diabetes?",
  "prisma": {
    "identified": 10, "duplicates_removed": 1, "screened": 9,
    "excluded_title_abstract": 3, "full_text_assessed": 6,
    "full_text_not_retrieved": 1, "excluded_full_text": 0,
    "included": 5, "pending": 0, "excluded_total": 4, "reconciles": true
  },
  "screening_records": {
    "records": {
      "R005": {"final_decision": "exclude", "exclusion_code": "declared_exclusion",
               "final_reason": "Publication type ... 'editorial' is excluded",
               "basis": {"field": "publication_type",
                         "offending_value": "editorial",
                         "limit": ["editorial", "erratum", "retraction",
                                   "expression_of_concern", "news", "paratext"]}},
      "R006": {"final_decision": "exclude", "exclusion_code": "wrong_language"},
      "R007": {"final_decision": "exclude", "exclusion_code": "duplicate"},
      "R010": {"final_decision": "exclude", "exclusion_code": "full_text_not_available"}
    }
  },
  "synthesis": {
    "claims": [
      {"claim_id": "CLAIM-1", "type": "direction",
       "statement": "4 of 5 classifiable included records report a decrease in glycaemic control (HbA1c) (and 1 report no significant difference); ... not a pooled effect",
       "confidence": "moderate",
       "evidence": [{"path": "materials/src-01.md", "line": 5, "excerpt": "HbA1c decreased significantly ..."}]}
    ],
    "conflicts": [],
    "heterogeneity": [{"outcome_group": "glycaemic control (HbA1c)",
                       "direction_agreement": 0.8, "meta_analysis": "not performed",
                       "meta_analysis_reason": "effect measures are not commensurable ..."}]
  }
}
```

The full run also writes `prisma_flow.json`, `prisma_flow.md`,
`screening_log.json`, `evidence_matrix.json`, `extraction_table.json`,
`quality_appraisal.json`, `synthesis.json`, `protocol.json`,
`contract_mapping.json`, `change_log.json` and a markdown `review.md`
(search strategy, criteria, every screening row, extraction/quality with
locators, synthesis, conflict matrix, proposals/constraints, uncertainty); an
overlay run also writes `analysis_audit.json`. `review.md` is illustrative
output, not an official review. The skeleton
is also stored as `examples/synthetic-corpus.json`; `examples/illustrative-ab.json`
is the separately labelled illustrative scripted A/B (not a model run, not an
official score). All example files are synthetic.
