# Minimal call example

This is a **synthetic** fixture, not an organizer case and not a formal answer.

## Input

`examples/synthetic-topic/case.json`:

```json
{
  "case_id": "SYNTH-TOPIC-001",
  "research_idea": "We propose a causal graph neural network that predicts single-cell perturbation responses by learning a directed gene regulatory graph with a contrastive objective, and we show that the learned structure improves generalisation to unseen perturbations compared with linear baselines.",
  "claims": [
    "We propose a causal graph neural network trained with a contrastive objective to predict single-cell perturbation responses.",
    "We introduce a new benchmark dataset of 1.2 million perturbed cells with directed regulatory labels.",
    "We show that causal graph structure improves generalisation to unseen perturbations compared with linear baselines."
  ],
  "constraints": "We have access to three CRISPR screens (about 400,000 cells) and one A100 GPU for six weeks. Two annotators are available for two months. The held-out donor cohort is not available without a new data-use agreement.",
  "output_contract": {
    "research_question": {"type": "object", "required": true},
    "prior_art_comparison": {"type": "array", "required": true},
    "novelty_assessment": {"type": "object", "required": true},
    "feasibility_assessment": {"type": "object", "required": true},
    "evidence": {"type": "array", "required": true},
    "uncertainty": {"type": "object", "required": true},
    "status": "string"
  }
}
```

`sources/` contains six topical synthetic documents and one deliberately
off-topic document (climate ensembles).

## Call

```bash
mkdir -p /tmp/work /tmp/out
python3 scripts/assess.py prepare  --input examples/synthetic-topic \
        --work /tmp/work --output /tmp/out
python3 scripts/assess.py assess   --input examples/synthetic-topic \
        --work /tmp/work --output /tmp/out
python3 scripts/assess.py validate --input examples/synthetic-topic \
        --work /tmp/work --output /tmp/out --check-determinism
```

## Output (illustrative excerpt, example only)

```json
{
  "case_id": "SYNTH-TOPIC-001",
  "status": "complete",
  "summary": {
    "classification": "substantive",
    "statement": "Relative to the 7 supplied source(s), C1, C3 show no covering prior art; the increment is a substantive candidate within this corpus. Global novelty is not established.",
    "claims_assessed": 3,
    "claims_covered_by_corpus": 1,
    "claims_not_covered": 2,
    "claims_undetermined": 0,
    "feasibility": "feasible_with_conditions",
    "conflicts_registered": 5,
    "confidence": "low",
    "relative_to_corpus_only": true
  },
  "novelty": {
    "classification": "substantive",
    "relative_to": "supplied_corpus_only",
    "per_claim": [
      {
        "claim_id": "C1",
        "type": "method",
        "verdict": "substantive",
        "novelty_subtype": "combination_not_reported",
        "coverage_score": 0.8107,
        "core_coverage": 0.7143,
        "uncovered_elements": ["causal", "contrast"],
        "verdict_reason": "no single supplied source reports this combination of elements; the components exist separately in the corpus, so the increment is a new combination — a substantive candidate relative to this corpus",
        "bounded_restatement": "Within the 7-source supplied corpus, no retrieved source reports the specific combination of elements in claim C1 (combination_not_reported). This is a corpus-relative gap, not proof of global novelty."
      }
    ]
  },
  "feasibility": {
    "verdict": "feasible_with_conditions",
    "premises": [
      {"premise_id": "P3", "category": "data",
       "status": "confirmed_limitation",
       "text": "The held-out donor cohort is not available without a new data-use agreement.",
       "evidence": {"locator": {"source_id": "S04", "section": "Availability",
                                "char_start": 415,
                                "quote": "the held-out donor cohort is\nrestricted and requires a separate data-use agreement."}}}
    ]
  }
}
```

The sibling `examples/synthetic-topic-EXAMPLE.md` records the full observed outcome of the shipped
version. Numbers in this file are an illustration, not a benchmark score.
