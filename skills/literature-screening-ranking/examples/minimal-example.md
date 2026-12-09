# Runnable synthetic example — not a formal case answer

The three adjacent JSON files are invented fixtures used only to demonstrate the interface:

- `synthetic-case.json` — five paper records;
- `synthetic-criteria.json` — one requirement, one exclusion condition, one preference;
- `synthetic-workbook.json` — exact evidence ledger for all five records.

From the Skill root:

```bash
rm -rf /tmp/literature-screen-demo
python scripts/screening_pipeline.py run \
  --case examples/synthetic-case.json \
  --criteria examples/synthetic-criteria.json \
  --workbook examples/synthetic-workbook.json \
  --out-dir /tmp/literature-screen-demo

python scripts/case_tool.py validate \
  --case examples/synthetic-case.json \
  --result /tmp/literature-screen-demo/result.json

python scripts/case_tool.py coverage \
  --case examples/synthetic-case.json \
  --records-pointer /candidates \
  --table /tmp/literature-screen-demo/screening_table.json
```

Expected demonstrative behavior:

- all five input pointers receive one decision row;
- one human original study is included as `core_direct`;
- one animal-only study is excluded by affirmative abstract evidence;
- one record with no abstract remains pending rather than being excluded;
- two DOI variants form one identifier family while both source rows remain visible;
- one review is retained as `background_context`;
- canonical review order is deterministic;
- status is `success` because all records were processed; the unresolved population fact remains explicit in the pending row and `uncertainties` rather than being confused with a runtime failure.

The actual evaluation run must use its real case, real criteria, real excerpts, real output contract, and real candidate pointer. Do not copy this example's scientific judgments into another case.
