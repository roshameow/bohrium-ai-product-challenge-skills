# Minimal call example

This is an **illustrative example**, not an official case result. It uses a small
synthetic paper so the whole flow can be reproduced without any private input.

## Input

- `examples/example-case/EX01/input/paper_spec.json` -- page geometry of the
  example paper (two columns, a 3x3 table, an image region, references).
- `examples/example-case/EX01/input/case.json` -- the case: material path
  `EX01.pdf`, two questions, and an `output_contract` in JSON-schema shape.

The PDF is not shipped (the package is text-only); it is built from the spec by
the shipped deterministic writer.

## Call

```bash
# from the package root
python3 examples/run_example.py
# equivalent manual steps:
python3 scripts/synth_pdf.py build \
  --spec examples/example-case/EX01/input/paper_spec.json \
  --out examples/example-case/EX01/input/EX01.pdf
python3 scripts/extract.py run \
  --case examples/example-case/EX01/input/case.json \
  --out examples/example-output
```

## Output (illustrative)

`examples/example-output/` contains the three real outputs of the command:

- `extraction.json` -- units with provenance, the section tree, the table,
  the figure region, the reference entry, abstentions (empty here), metrics and
  the C01-C24 check ledger;
- `report.md` -- the readable report;
- `result.json` -- the contract fields (`case_id`, `extraction`, `report`,
  `answers`, `tables`, `abstentions`, `run_status`) filled from the run.

The two example answers are:

1. reading-order question -> answered with a verbatim sentence from the first
   body paragraph plus `derived.column_count` / `derived.first_column_side`;
2. table question -> answered with the table caption plus
   `derived.n_rows` / `derived.n_cols` measured from the reconstructed grid.

No answer is generated when the material does not contain the evidence: the
answer abstains with a reason instead.
