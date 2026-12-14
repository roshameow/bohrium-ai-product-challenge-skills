# Declared-shape example — 9 sources, 10 records, a declared protocol

This fixture is **synthetic**: it is authored to match the *shape* the task
declares for its fixed cases (9 actual sources / 10 declared records, a concrete
research question, a prospective search/screening protocol, exact-source evidence
and explicit bounded proposal/constraint scenarios). It is not an organizer case
and its numbers are not a benchmark score.

## Reproduce

```bash
python3 tests/run_tests.py --dump-fixture /tmp/spec-case   # 9 sources, 10 records
mkdir -p /tmp/work /tmp/out
python3 scripts/assess.py assess   --input /tmp/spec-case \
        --work /tmp/work --output /tmp/out
python3 scripts/assess.py validate --input /tmp/spec-case \
        --work /tmp/work --output /tmp/out --check-determinism
```

## Input shape (abbreviated)

```jsonc
{
  "case_id": "CASE-AFFINITY-SPEC",
  "research_question": "Does adding an explicit antibody-antigen interface graph
      and a physics-informed scalar head to a sequence-only affinity model improve
      ranking of unseen antibody-antigen pairs within the supplied corpus, and
      under which docking, data and compute conditions?",
  "proposal": "We propose a structure-aware affinity model … We do not claim
      global novelty: the judgement is bounded to the supplied corpus.",
  "claims": ["We claim that an explicit antibody-antigen interface graph improves
      ranking … over sequence-only affinity baselines.", "…", "…"],
  "search_protocol": {"mode": "prospective", "databases": ["supplied_corpus"],
      "search_strings": ["…"], "inclusion_criteria": ["I1: …"],
      "exclusion_criteria": ["E1: …"], "date_range": "2019-2024",
      "languages": ["en"], "screening_stages": ["title_abstract", "full_text"]},
  "constraints": {"data": "…", "compute": "…", "experimental_conditions": "…",
      "time_window": "…", "personnel": "…", "assumptions": ["…"]},
  "records": [{"record_id": "R01", "source_id": "S07", "field": "Data",
               "claim_link": "C1", "quote": "exact substring of S07"}],
  "sources": [{"id": "S01", "path": "sources/affinity-benchmark.md"}],
  "output_contract": {"research_question": {"type": "object"},
      "prior_art_comparison": {"type": "array"}, "novelty_assessment": {"type": "object"},
      "feasibility_assessment": {"type": "object"}, "evidence": {"type": "array"},
      "conflicts": {"type": "array"}, "research_gaps": {"type": "array"},
      "uncertainty": {"type": "object"}, "change_records": {"type": "object"},
      "status": "string"}
}
```

## Observed output (excerpt, shipped engine)

```json
{
  "case_id": "CASE-AFFINITY-SPEC",
  "status_state": "partial",
  "components": {
    "question_definition": "complete",
    "prior_art_comparison": "complete",
    "novelty_judgement": "partial",
    "feasibility": "complete",
    "evidence_locators": "complete",
    "contract_mapping": "complete"
  },
  "search_plan": {
    "source": "case-declared protocol (queries, criteria, date range, languages) + engine-derived retrieval terms",
    "declared_path": "$/search_protocol",
    "queries": [
      "antibody antigen binding affinity prediction",
      "structure-aware graph neural network binding affinity",
      "benchmark leakage antigen family split"
    ],
    "include": [
      "I1: reports a binding-affinity prediction model or benchmark",
      "I2: reports an evaluation metric on held-out data"
    ],
    "exclude": [
      "E1: no affinity or binding outcome measured",
      "E2: method description without any data or evaluation statement"
    ],
    "date_range": "2019-2024",
    "languages": [
      "en"
    ],
    "coverage": {
      "queries_applied": 3,
      "per_query": [
        {
          "query": "antibody antigen binding affinity prediction",
          "passages": 10,
          "sources": [
            "S08",
            "S07",
            "S04",
            "S01",
            "S06",
            "S09",
            "S02"
          ],
          "zero_hit": false
        },
        {
          "query": "structure-aware graph neural network binding affinity",
          "passages": 10,
          "sources": [
            "S08",
            "S04",
            "S03",
            "S06",
            "S07",
            "S02",
            "S01"
          ],
          "zero_hit": false
        },
        {
          "query": "benchmark leakage antigen family split",
          "passages": 10,
          "sources": [
            "S03",
            "S01",
            "S09",
            "S02",
            "S07",
            "S08"
          ],
          "zero_hit": false
        }
      ],
      "sources_retrieved": [
        "S01",
        "S02",
        "S03",
        "S04",
        "S06",
        "S07",
        "S08",
        "S09"
      ],
      "sources_not_retrieved": [
        "S05"
      ],
      "retrieval": "BM25 over sentence passages of the supplied corpus",
      "note": "a zero-hit query means no supplied passage contains its terms; that is a corpus bound, not evidence of absence"
    }
  },
  "declared_records": {
    "total": 10,
    "resolved": 10,
    "unresolved": 0,
    "fields_covered": [
      "Conclusion",
      "Data",
      "Evaluation",
      "Method"
    ],
    "claims_linked": [
      "C1",
      "C2",
      "C3"
    ],
    "note": "records are the case's declared evidence pointers; a record that cannot be located verbatim is unresolved, not evidence"
  },
  "declared_record_row_0": {
    "record_id": "R01",
    "case_pointer": "$/records/0",
    "source_id": "S07",
    "source_title": "sequence-baseline.md",
    "field": "Data",
    "claim_id": "C1",
    "quote": "Training uses the 3,214-pair benchmark with antigen-family cross-validation.",
    "quote_sha1": "3bb6f47f7c291079d6a23215135c33b0acd8d18d",
    "locator": {
      "source_id": "S07",
      "char_start": 343,
      "char_end": 419,
      "line_start": 13,
      "line_end": 13,
      "path": "sources/sequence-baseline.md",
      "section": "Data",
      "section_id": "S07-sec03",
      "passage_id": "S07-sec03-p0001"
    },
    "resolution": "exact_source_quote",
    "inclusion_reason": "case-declared exact-source evidence; the quote is a verbatim substring of the named source at the recorded offset",
    "comparison_fields": {
      "task": false,
      "method": true,
      "data": true,
      "evaluation": false,
      "conclusion": false
    }
  },
  "research_question": {
    "status": "complete",
    "testable_question": "Does adding an explicit antibody-antigen interface graph and a physics-informed scalar head to a sequence-only affinity model improve ranking of unseen antibody-antigen pairs within the supplied corpus, and under which docking, data and com …",
    "variables": [
      "adding an explicit antibody-antigen interface graph and a physics-informed scalar head to a sequence-only affinity model",
      "ranking of unseen antibody-antigen pairs within the supplied corpus"
    ],
    "comparison_baseline": "sequence-only affinity baselines",
    "expected_conclusion": "We claim that an explicit antibody-antigen interface graph improves ranking of unseen pairs over sequence-only affinity baselines.",
    "derivation": {
      "object": "case question text (interrogative: outcome clause)",
      "variables": "case question text (interrogative: intervention / outcome clause)",
      "comparison_baseline": "case claim C1 (compared-with phrasing in the claim text)",
      "expected_conclusion": "case claim C1 (case-stated expectation)",
      "falsification_conditions": "engine-derived from case claim C1 (case-stated expectation); must be confirmed by the author"
    }
  },
  "feasibility": {
    "verdict": "feasible_with_conditions",
    "premises": [
      {
        "premise_id": "P1",
        "category": "data",
        "status": "declared_not_evidenced",
        "text": "Two public docking sets with bound poses are available."
      },
      {
        "premise_id": "P2",
        "category": "compute",
        "status": "unverifiable",
        "text": "One A100 GPU for four weeks and 2,000 GPU-hours total."
      },
      {
        "premise_id": "P3",
        "category": "instrument",
        "status": "unverifiable",
        "text": "No wet-lab validation in this project;"
      },
      {
        "premise_id": "P4",
        "category": "instrument",
        "status": "unverifiable",
        "text": "only computational evaluation is in scope."
      },
      {
        "premise_id": "P5",
        "category": "time",
        "status": "unverifiable",
        "text": "Three months for modelling and one month for writing."
      },
      {
        "premise_id": "P6",
        "category": "personnel",
        "status": "unverifiable",
        "text": "One modeller full-time and one domain annotator."
      },
      {
        "premise_id": "P7",
        "category": "assumption",
        "status": "declared_not_evidenced",
        "text": "Docking poses are available for every test complex."
      }
    ]
  },
  "completeness": {
    "classes_present": [
      "conflicting_evidence",
      "evidence_backlinks",
      "problem_decomposition",
      "research_gaps",
      "retrieval_coverage",
      "synthesis_conclusion"
    ],
    "classes_absent": [],
    "deliverables": {
      "question_definition": {
        "status": "complete",
        "components_missing": [],
        "testable_question": true,
        "locator": "research_question",
        "requirement": "研究问题定义"
      },
      "prior_art_comparison": {
        "status": "complete",
        "rows": 8,
        "directly_comparable": 2,
        "not_directly_comparable": 6,
        "closest_work": "S08",
        "locator": "comparison_matrix",
        "requirement": "已有工作比较"
      },
      "novelty_identification": {
        "status": "complete",
        "claims": 3,
        "by_verdict": {
          "undetermined": 2,
          "incremental": 1
        },
        "by_contribution_type": {
          "method": 1,
          "evaluation": 1,
          "data": 1
        },
        "locator": "novelty.per_claim",
        "requirement": "创新点识别"
      },
      "feasibility_assessment": {
        "status": "feasible_with_conditions",
        "premises": 7,
        "status_counts": {
          "declared_not_evidenced": 2,
          "unverifiable": 5
        },
        "blocking_premises": 0,
        "locator": "feasibility",
        "requirement": "可行性判断"
      }
    }
  },
  "epistemic_status": {
    "material_fact": 1,
    "reasonable_inference": 2,
    "cannot_determine": 7
  },
  "change_records": {
    "inputs_modified": false,
    "input_digest": "<sha1 of the case and its sources>",
    "spec": {
      "path": "work/spec.json",
      "present": false,
      "sha1": null,
      "edit": "no spec.json: every value is engine-derived from the case text (work/spec.json is a scaffold the Agent may edit)",
      "overrides": []
    },
    "corpus": {
      "sources_read": 9,
      "records_declared": 10,
      "records_resolved": 10,
      "records_unresolved": 0,
      "changes": [
        {
          "kind": "source_excluded",
          "detail": "S05: shares at most one claim element (1 of 27); the material is too distant to support any claim comparison"
        },
        {
          "kind": "record_resolved",
          "detail": "R01 … R10 -> S01/S02/S03/S04/S06/S07/S08 (exact_source_quote)"
        }
      ]
    },
    "search_plan": {
      "source": "case-declared protocol (queries, criteria, date range, languages) + engine-derived retrieval terms",
      "declared_path": "$/search_protocol",
      "engine_augmented": true
    },
    "contract": {
      "path": "$/output_contract",
      "shape": "name_type_map",
      "fields": 10
    },
    "exceptions_raised": [
      "undetermined_claims"
    ],
    "artifacts_written": [
      "result.json",
      "evidence_matrix.json",
      "assessment_log.json",
      "REPORT.md"
    ],
    "note": "the supplied case files and sources are opened read-only and are never rewritten; this record states what the run applied, excluded and wrote"
  },
  "screening": [
    {
      "source_id": "S01",
      "decision": "included",
      "comparison_status": "compared"
    },
    {
      "source_id": "S02",
      "decision": "included",
      "comparison_status": "compared"
    },
    {
      "source_id": "S03",
      "decision": "included",
      "comparison_status": "compared"
    },
    {
      "source_id": "S04",
      "decision": "included",
      "comparison_status": "compared"
    },
    {
      "source_id": "S05",
      "decision": "excluded_distant",
      "comparison_status": "not_compared"
    },
    {
      "source_id": "S06",
      "decision": "included",
      "comparison_status": "compared"
    },
    {
      "source_id": "S07",
      "decision": "included",
      "comparison_status": "compared"
    },
    {
      "source_id": "S08",
      "decision": "included",
      "comparison_status": "compared"
    },
    {
      "source_id": "S09",
      "decision": "included",
      "comparison_status": "compared"
    }
  ]
}
```

## What this excerpt demonstrates

- **The question is read as the case wrote it.** The interrogative is kept
  verbatim as `testable_question`; the intervention and the outcome become the
  two variables, the comparison baseline and the expectation come from the case's
  own claim C1, and `derivation` names that claim. Nothing is invented.
- **The declared protocol is applied, not paraphrased.** The three declared
  search strings are the applied queries, the declared include/exclude criteria
  and date range are carried, and `coverage.per_query` records what each query
  retrieves. A zero-hit query would be reported as a corpus bound.
- **The case's own evidence is delivered.** All 10 declared records are located
  at exact offsets with their declared field and claim link; an unlocatable
  record would be `unresolved` and disclosed, never promoted to evidence.
- **Grouped constraints become typed premises** for data, compute, instrument,
  time and personnel. The research question itself is not treated as a
  precondition.
- **The result reports its own coverage.** `completeness` names the six content
  classes and four deliverables with their counts; `epistemic_status` splits
  every judgement into material fact / reasonable inference / cannot-determine;
  `change_records` states that the inputs are read-only and names what the run
  applied, excluded and wrote.
- **Status policy is unchanged.** `status = partial` here because the third claim
  is `undetermined` by this corpus; a complete assessment is not claimed when a
  component falls below its own threshold.
- **The review surface is published.** `novelty_threats` ranks the nearest work
  per claim with a reason, `search_trace` attributes each query to
  `$/search_protocol`, `decision_thresholds` publishes the thresholds and the
  rule table, `counterfactuals` states the negative result with its
  denominators, `coverage_accounting` reports 10/10 records resolved and 24/40
  matrix cells reported, and `proposal_evaluation` maps the sixteen scoring
  criteria onto locators. `examples/worked-example.md` walks through those
  numbers; `assess.py replay` re-derives the whole result and diffs it leaf by
  leaf.
