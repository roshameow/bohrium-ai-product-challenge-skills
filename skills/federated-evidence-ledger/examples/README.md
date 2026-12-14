# Synthetic example

`synthetic-case.json` is invented solely to demonstrate the interface. Its titles, authors, identifiers, cursor and failure are synthetic; it is not an official case and supports no scientific claim.

Run:

```bash
rm -rf /tmp/federated-example
PYTHONDONTWRITEBYTECODE=1 python3 scripts/federated_search.py run \
  --case examples/synthetic-case.json \
  --out-dir /tmp/federated-example

PYTHONDONTWRITEBYTECODE=1 python3 scripts/federated_search.py validate \
  --case examples/synthetic-case.json \
  --result /tmp/federated-example/result.json
```

Expected behavior, not a prewritten answer:

- the shared synthetic DOI is an exact duplicate and is automatically clustered;
- the second DOI remains a separate source-unique work;
- the failed synthetic reference graph produces `partial` status and a bounded gap;
- query plans differ for Crossref, Europe PMC, publisher and reference graph;
- every merged field retains source candidates and pointers in `substantive_result.json`/`clusters.jsonl`;
- `screening.json` shows the case-declared terms (`synthetic catalyst`, `cycling stability`) matching each cluster's title with its source pointer, their weighted score and `include` decision, and the ranked candidate view;
- each cluster carries the same `relevance` block, and `result.evidence` gains appended `screening_decision` rows.

Inspect `contract_mapping.json` whenever the input contract differs from the default semantic fields.
