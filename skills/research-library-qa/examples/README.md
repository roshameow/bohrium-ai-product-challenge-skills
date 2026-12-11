# Synthetic minimal example

These files only demonstrate the interface; they are not organizer cases or prepared answers.

To try the prepare step locally, create a temporary input directory containing:

- `case.json` copied from `case.example.json`;
- `task.md` with the actual instruction;
- the `library/` tree.

Then run `scripts/library_qa.py prepare` with explicit `--input`, `--work`, and `--output` paths. Read the generated `EVIDENCE_BRIEF.md`, copy `answers.template.json` to `answers.json`, use actual anchor IDs, and run `finalize`.

Expected behavior:

- the administrative note marks `article-v2.md` current and `preprint-v1.md` superseded;
- Q1 can be answered with the current article anchor;
- Q2 must be refused as absent from the library, despite an explicit statement that no such experiment was performed.
