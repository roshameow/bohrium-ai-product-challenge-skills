# Minimal calling example

All data below is **explicitly synthetic** and is not an official case result.

## Input

`/input/case.json`

```json
{
  "case_id": "demo-001",
  "research_question": "How has work on topic A evolved?",
  "output_contract": {
    "fields": {"case_id": "string", "status": "string",
               "time_trend": "object", "research_gaps": "object"},
    "required": ["case_id", "status", "time_trend", "research_gaps"],
    "additionalProperties": false
  }
}
```

`/input/materials/paper-01.md`

```
# A first study

Year: 2016

We report a baseline measurement of topic A.
```

`/app/work/analysis.json` (authored by the Agent from the real source)

```json
{
  "case_id": "demo-001",
  "research_question": "How has work on topic A evolved?",
  "year_basis": "printed",
  "records": [
    {"record_id": "R01", "source_path": "materials/paper-01.md",
     "title": "A first study", "year": 2016, "source_type": "journal_article",
     "access": "full_text", "topics": ["topic a"],
     "evidence": [{"path": "materials/paper-01.md", "locator": "abstract",
                   "excerpt": "We report a baseline measurement of topic A."}]}
  ]
}
```

## Call

```bash
python3 scripts/trend.py prepare  --input /input --work /app/work --output /app/output
python3 scripts/trend.py finalize --input /input --work /app/work --output /app/output
python3 scripts/trend.py validate --input /input --work /app/work --output /app/output
```

## Sample output (illustrative, labelled)

`validate` prints:

```json
{"valid": true, "state": "complete", "evidence_failures": 0,
 "analysis_errors": 0, "result_errors": 0}
```

`/app/output/result.json` (abridged):

```json
{
  "case_id": "demo-001",
  "status": "complete",
  "time_trend": {
    "year_basis": "printed",
    "annual_counts": [{"year": 2016, "count": 1}],
    "inflections": [],
    "fluctuations": [],
    "trend_summary": "Insufficient dated records (1 across 1 years) for a trend claim.",
    "year_basis_sensitivity": {"chosen_basis": "printed", "basis_changes_conclusion": false}
  },
  "research_gaps": {"gaps": [], "rejected_or_incomplete": [], "types_covered": []}
}
```

Note that a one-record corpus is honestly reported as **insufficient for a trend
claim** rather than turned into a "frontier". That is the point of the Skill.
Every run also writes the additive completeness artifacts
(`trend_statistics.json`, `coverage_table.json`, `screening.json`) and, inside
`result.json`, the `time_trend.statistics` / `time_trend.changepoint_rule`
blocks, per-work `justification`, `capped_out`, `citation_handling` and
`run_manifest.change_records`, so a reviewer can recompute every judgement.

A fuller, runnable example with ten sources, three phases, a merge, a
repeatedly-raised gap and an unresolved conflict lives in
`examples/synthetic-frontier/`.
