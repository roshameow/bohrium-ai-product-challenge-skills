# Bohrium AI Product Challenge Skills

A public, self-contained collection of reusable Skills prepared for the December 2026 Bohrium AI Product Challenge.

Each directory contains a complete text-only Skill package with its runtime instructions, reusable scripts or resources, synthetic examples, validation guidance, and honest limitations. The repository does **not** contain official hidden cases, prepared official answers, private evaluation traces, account data, credentials, submission receipts, or local machine configuration.

## Quick checks on synthetic inputs

Run these from the repository root using the dependencies in each Skill. The examples below exercise local behavior, not a competition score.

| Need | Try |
|---|---|
| Choose a feasible parameter setting | `cd skills/experiment-parameter-optimisation && python3 -B scripts/precheck.py --self-test` |
| Trace a research trend back to sources | [Run the example](skills/evidence-backed-research-trend-analysis/README.md#run-the-shipped-example) |
| Check terminology and provenance | `cd skills/domain-terminology-database && python3 -B -m unittest discover -s tests` |
| Verify diagram relations | `cd skills/relation-arrow-reflow-guard && python3 -B scripts/self_test.py` |
| Check a battery plot | `cd skills/battery-cycle-plot && python3 -B selftest.py` |
| Verify a microscopy montage | `cd skills/channel-scale-montage && python3 -B selfcheck.py` |

## Skills

| Skill | Challenge | Public package |
|---|---|---|
| Improving AI-like features in academic writing | [`ai-e194e609`](https://play.bohrium.com/challenge/ai-e194e609/guide) | [`skills/ai-writing-revision`](skills/ai-writing-revision) |
| Scientific literature translation | [`product-arena-01-5a9928c1`](https://play.bohrium.com/challenge/product-arena-01-5a9928c1/guide) | [`skills/scientific-literature-translation`](skills/scientific-literature-translation) |
| Literature screening and intelligent ranking | [`challenge-2dd1f64c`](https://play.bohrium.com/challenge/challenge-2dd1f64c/guide) | [`skills/literature-screening-ranking`](skills/literature-screening-ranking) |
| Deep research | [`agent-f8fb8bda`](https://play.bohrium.com/challenge/agent-f8fb8bda/guide) | [`skills/deep-research`](skills/deep-research) |
| Automatic classification of literature and research materials | [`challenge-666fefb0`](https://play.bohrium.com/challenge/challenge-666fefb0/guide) | [`skills/research-library-classification`](skills/research-library-classification) |
| Research file ingestion, versioning, and archiving | [`challenge-2bfd9194`](https://play.bohrium.com/challenge/challenge-2bfd9194/guide) | [`skills/research-library-ingestion-archiving`](skills/research-library-ingestion-archiving) |
| Research frontier and trend analysis | [`challenge-073af7d3`](https://play.bohrium.com/challenge/challenge-073af7d3/guide) | [`skills/evidence-backed-research-trend-analysis`](skills/evidence-backed-research-trend-analysis) |
| Running and validating numerical methods from research papers | [`challenge-da62e8d4`](https://play.bohrium.com/challenge/challenge-da62e8d4/guide) | [`skills/numerical-method-reproduction-validation`](skills/numerical-method-reproduction-validation) |
| Organizing and retrieving literature annotations | [`challenge-c050aaed`](https://play.bohrium.com/challenge/challenge-c050aaed/guide) | [`skills/annotation-provenance-retrieval`](skills/annotation-provenance-retrieval) |
| Citation and fact checking | [`challenge-cbe96f01`](https://play.bohrium.com/challenge/challenge-cbe96f01/guide) | [`skills/citation-fact-checking`](skills/citation-fact-checking) |
| Experimental protocol feasibility assessment | [`challenge-2e2c5820`](https://play.bohrium.com/challenge/challenge-2e2c5820/guide) | [`skills/experimental-protocol-feasibility`](skills/experimental-protocol-feasibility) |
| Research data visualization | [`challenge-9562cc8d`](https://play.bohrium.com/challenge/challenge-9562cc8d/guide) | [`skills/research-data-visualization`](skills/research-data-visualization) |
| Curve-image data recovery and editable redraw | [`challenge-c429b75d`](https://play.bohrium.com/challenge/challenge-c429b75d/guide) | [`skills/curve-image-data-recovery`](skills/curve-image-data-recovery) |
| Federated search across multiple databases | [`challenge-5c918ff0`](https://play.bohrium.com/challenge/challenge-5c918ff0/guide) | [`skills/federated-evidence-ledger`](skills/federated-evidence-ledger) |
| Domain-specific Chinese-English terminology database | [`challenge-4ca18f1d`](https://play.bohrium.com/challenge/challenge-4ca18f1d/guide) | [`skills/domain-terminology-database`](skills/domain-terminology-database) |
| Consistent assets and styling across figure series | [`challenge-c6011c12`](https://play.bohrium.com/challenge/challenge-c6011c12/guide) | [`skills/scientific-figure-series-consistency`](skills/scientific-figure-series-consistency) |
| Determine whether AI-like writing features require editing | [`ai-53cb5f80`](https://play.bohrium.com/challenge/ai-53cb5f80/guide) | [`skills/ai-writing-context-diagnosis`](skills/ai-writing-context-diagnosis) |

## Using a Skill

1. Open the chosen directory and read `SKILL.md`, plus `README.md` if present.
2. Copy that directory to the Skill location expected by your Agent environment.
3. Run the included synthetic tests or package validator where provided.
4. Use the Skill on your own source material and preserve honest evidence, uncertainty, and failure states.

The actual competition evaluator supplies its own cases and runtime contract. Synthetic examples in this repository demonstrate interfaces and validation only; they are not competition answers or evidence of hidden-case performance.

## Privacy and release scope

Published:

- reusable Skill instructions;
- general-purpose scripts and schemas;
- synthetic examples and tests;
- public methodological references and limitations.

Excluded:

- tokens, API keys, cookies, phone numbers, account identifiers, and local configuration;
- Agent session traces, logs, attempt IDs, scoring receipts, and private evidence;
- official hidden cases, whiteboards, or generated answers;
- machine-specific paths and deployment state.

## License

No open-source license is granted by default. The repository is publicly viewable for evaluation and reference. Contact the repository owner before redistribution or commercial reuse.

## More skills (December 2026 edition)

The same package format, one directory per work:

| Skill | Challenge | Package |
|---|---|---|
| Assumption audited statistical analysis | [`challenge-c0e1e220`](https://play.bohrium.com/challenge/challenge-c0e1e220/guide) | [`skills/assumption-audited-statistical-analysis`](skills/assumption-audited-statistical-analysis) |
| Auditable research data cleaning | [`challenge-a0e888fa`](https://play.bohrium.com/challenge/challenge-a0e888fa/guide) | [`skills/auditable-research-data-cleaning`](skills/auditable-research-data-cleaning) |
| Literature update tracker | [`challenge-1e85736f`](https://play.bohrium.com/challenge/challenge-1e85736f/guide) | [`skills/literature-update-tracker`](skills/literature-update-tracker) |
| Research topic novelty assessment | [`challenge-041f89c5`](https://play.bohrium.com/challenge/challenge-041f89c5/guide) | [`skills/research-topic-novelty-assessment`](skills/research-topic-novelty-assessment) |
| Research library qa | [`challenge-80dd5ddc`](https://play.bohrium.com/challenge/challenge-80dd5ddc/guide) | [`skills/research-library-qa`](skills/research-library-qa) |
| Writing boundary switch | [`challenge-7817b701`](https://play.bohrium.com/challenge/challenge-7817b701/guide) | [`skills/writing-boundary-switch`](skills/writing-boundary-switch) |
| Experiment result interpretation | [`challenge-8354c69a`](https://play.bohrium.com/challenge/challenge-8354c69a/guide) | [`skills/experiment-result-interpretation`](skills/experiment-result-interpretation) |
| Experiment parameter optimisation | [`challenge-ec02b694`](https://play.bohrium.com/challenge/challenge-ec02b694/guide) | [`skills/experiment-parameter-optimisation`](skills/experiment-parameter-optimisation) |
| Discussion drafting hedge discipline | [`challenge-b54a152b`](https://play.bohrium.com/challenge/challenge-b54a152b/guide) | [`skills/discussion-drafting-hedge-discipline`](skills/discussion-drafting-hedge-discipline) |
| Hedge pruning boundary ledger | [`challenge-44dab433`](https://play.bohrium.com/challenge/challenge-44dab433/guide) | [`skills/hedge-pruning-boundary-ledger`](skills/hedge-pruning-boundary-ledger) |
| Patent literature search ledger | [`challenge-ad3e9357`](https://play.bohrium.com/challenge/challenge-ad3e9357/guide) | [`skills/patent-literature-search-ledger`](skills/patent-literature-search-ledger) |
| Research quality appraisal ledger | [`challenge-bace1c46`](https://play.bohrium.com/challenge/challenge-bace1c46/guide) | [`skills/research-quality-appraisal-ledger`](skills/research-quality-appraisal-ledger) |
| Methods statistics review ledger | [`challenge-9e7302fd`](https://play.bohrium.com/challenge/challenge-9e7302fd/guide) | [`skills/methods-statistics-review-ledger`](skills/methods-statistics-review-ledger) |
| Argument logic review ledger | [`challenge-16d4414d`](https://play.bohrium.com/challenge/challenge-16d4414d/guide) | [`skills/argument-logic-review-ledger`](skills/argument-logic-review-ledger) |
| Search coverage omission ledger | [`challenge-0467f5db`](https://play.bohrium.com/challenge/challenge-0467f5db/guide) | [`skills/search-coverage-omission-ledger`](skills/search-coverage-omission-ledger) |
| Literature extraction cleaning ledger | [`challenge-f4bca185`](https://play.bohrium.com/challenge/challenge-f4bca185/guide) | [`skills/literature-extraction-cleaning-ledger`](skills/literature-extraction-cleaning-ledger) |
| Cross document comparison matrix | [`challenge-95061011`](https://play.bohrium.com/challenge/challenge-95061011/guide) | [`skills/cross-document-comparison-matrix`](skills/cross-document-comparison-matrix) |
| Claim source binding drafting | [`challenge-308a6fdc`](https://play.bohrium.com/challenge/challenge-308a6fdc/guide) | [`skills/claim-source-binding-drafting`](skills/claim-source-binding-drafting) |
| Schedulable protocol generation | [`challenge-cf1995b5`](https://play.bohrium.com/challenge/challenge-cf1995b5/guide) | [`skills/schedulable-protocol-generation`](skills/schedulable-protocol-generation) |
| Academic presentation template adaptation | [`ppt-710fbc72`](https://play.bohrium.com/challenge/ppt-710fbc72/guide) | [`skills/academic-presentation-template-adaptation`](skills/academic-presentation-template-adaptation) |
| Systematic literature review | [`challenge-51977f9b`](https://play.bohrium.com/challenge/challenge-51977f9b/guide) | [`skills/systematic-literature-review`](skills/systematic-literature-review) |
| Figure table interpretation ledger | [`challenge-f35e4ca5`](https://play.bohrium.com/challenge/challenge-f35e4ca5/guide) | [`skills/figure-table-interpretation-ledger`](skills/figure-table-interpretation-ledger) |
| Paper to academic deck ledger | [`ppt-c7b80f0d`](https://play.bohrium.com/challenge/ppt-c7b80f0d/guide) | [`skills/paper-to-academic-deck-ledger`](skills/paper-to-academic-deck-ledger) |
| Federation evidence ledger | [`challenge-5c918ff0`](https://play.bohrium.com/challenge/challenge-5c918ff0/guide) | [`skills/federation-evidence-ledger`](skills/federation-evidence-ledger) |
| Multi-step scientific data analysis | [`agent-6aefb2fd`](https://play.bohrium.com/challenge/agent-6aefb2fd/guide) | [`skills/scientific-multistep-data-analysis`](skills/scientific-multistep-data-analysis) |
| Editable academic deck compiler | [`ppt-6ad93034`](https://play.bohrium.com/challenge/ppt-6ad93034/guide) | [`skills/editable-academic-deck-compiler`](skills/editable-academic-deck-compiler) |
| Standards-compliant artwork export and file validation | [`challenge-aa714625`](https://play.bohrium.com/challenge/challenge-aa714625/guide) | [`skills/standards-compliant-artwork-export`](skills/standards-compliant-artwork-export) |
| Local figure edit with version guard | [`challenge-0000dcf9`](https://play.bohrium.com/challenge/challenge-0000dcf9/guide) | [`skills/local-figure-edit-version-guard`](skills/local-figure-edit-version-guard) |
| Figure text repair (bilingual) | [`challenge-f2630d48`](https://play.bohrium.com/challenge/challenge-f2630d48/guide) | [`skills/figure-text-repair-bilingual`](skills/figure-text-repair-bilingual) |
| Relation arrow reflow guard | [`challenge-1233bebf`](https://play.bohrium.com/challenge/challenge-1233bebf/guide) | [`skills/relation-arrow-reflow-guard`](skills/relation-arrow-reflow-guard) |
| Paper equation audit | [`challenge-7c37626c`](https://play.bohrium.com/challenge/challenge-7c37626c/guide) | [`skills/paper-equation-audit`](skills/paper-equation-audit) |
| Literature knowledge graph builder | [`product-arena-10-760d1a0b`](https://play.bohrium.com/challenge/product-arena-10-760d1a0b/guide) | [`skills/literature-knowledge-graph-builder`](skills/literature-knowledge-graph-builder) |
| Scientific PDF structure reader | [`product-arena-08-3027d350`](https://play.bohrium.com/challenge/product-arena-08-3027d350/guide) | [`skills/scientific-pdf-structure-reader`](skills/scientific-pdf-structure-reader) |
| LaTeX authoring compiler | [`product-arena-07-865de7e4`](https://play.bohrium.com/challenge/product-arena-07-865de7e4/guide) | [`skills/latex-authoring-compiler`](skills/latex-authoring-compiler) |
| Figure reading with source locators | [`challenge-f35e4ca5`](https://play.bohrium.com/challenge/challenge-f35e4ca5/guide) | [`skills/figure-table-reading-ledger`](skills/figure-table-reading-ledger) |
| Atomic claims and nanopublication evidence | [`product-arena-09-0e8befd4`](https://play.bohrium.com/challenge/product-arena-09-0e8befd4/guide) | [`skills/nanopublication-evidence`](skills/nanopublication-evidence) |
| XRD figure audit and repair | [`xrd-60bd1981`](https://play.bohrium.com/challenge/xrd-60bd1981/guide) | [`skills/xrd-figure-audit`](skills/xrd-figure-audit) |
| Battery charge, discharge and cycle plots | [`challenge-c855eb23`](https://play.bohrium.com/challenge/challenge-c855eb23/guide) | [`skills/battery-cycle-plot`](skills/battery-cycle-plot) |
| Microscopy montage and scale bars | [`challenge-b4718418`](https://play.bohrium.com/challenge/challenge-b4718418/guide) | [`skills/channel-scale-montage`](skills/channel-scale-montage) |
| Sample counts, paired observations and error bars | [`challenge-c4f793cd`](https://play.bohrium.com/challenge/challenge-c4f793cd/guide) | [`skills/sample-unit-statplot`](skills/sample-unit-statplot) |
