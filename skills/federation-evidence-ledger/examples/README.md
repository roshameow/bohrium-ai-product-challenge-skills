# Synthetic file-based material example

`examples/materials/` is an invented demonstration of the ordinary runtime
shape: `case.json` plus separate retained responses on disk. It is not an
official case and supports no scientific claim.

```bash
rm -rf /tmp/federated-example-materials
PYTHONDONTWRITEBYTECODE=1 python3 scripts/federated_search.py run \
  --case examples/materials \
  --out-dir /tmp/federated-example-materials \
  --work-dir /tmp/federated-example-work

PYTHONDONTWRITEBYTECODE=1 python3 scripts/federated_search.py validate \
  --case examples/materials \
  --result /tmp/federated-example-materials/result.json
```

Materials in the directory:

- `crossref-items.json` — Crossref-shaped `message.items` wrapper; the first DOI
  is a `doi.org` URL with an uppercase suffix, a trailing space and a trailing dot;
- `europe_pmc.json` — a JSON array of Europe PMC-shaped records; the second
  record carries PMID, PMCID and a versioned arXiv id. (The package ships this
  as `.json` because the platform precheck rejects `.jsonl` resources; the loader
  still parses organiser-supplied `.jsonl`/`.ndjson` responses at run time, which
  the test suite exercises by generating a temporary file.)

Expected behavior, not a prewritten answer:

- 4 raw rows become 3 canonical clusters with exactly 1 automatic merge;
- the two spellings of `10.9999/example.file.001` collapse to one identifier;
- `materials.json` records each file's relative path, SHA-256, format and
  `relpath#locator` pointers;
- `provenance_ledger.jsonl` shows the merge decision and the winning
  abstract/source for the merged cluster;
- `screening.json` shows the declared term `file-based reconciliation` matching
  the title of the merged cluster (with its pointer), the resulting ranking, and
  the retained `exclude` decisions with their unmatched-term reasons;
- `run_manifest.json` records the case and material hashes plus the policy
  digest, so a rerun can be compared without diffing every row.

Inspect `contract_mapping.json` whenever the input contract differs from the
default semantic fields.
