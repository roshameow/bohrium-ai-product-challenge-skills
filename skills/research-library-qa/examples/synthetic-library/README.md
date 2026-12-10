# SYNTHETIC example library (not organizer data)

This directory is a hand-written fixture for testing the Skill's indexing, citation,
duplicate, alias, version, conflict and refusal behaviour. Every document is invented.
Nothing here is an official Bohrium case, a real paper, a real DOI, or a benchmark
result. The DOI values are intentionally non-resolvable (`10.0000/...`).

Fixture design:

| Path | Purpose |
|---|---|
| `papers/preprint-v1.md` | historical preprint version (superseded) |
| `papers/article-v2.md` | current version of record |
| `papers/article-v2-copy.md` | byte-identical copy of `article-v2.md` (exact duplicate) |
| `data/measurements.csv` | fixed measurements with row-level anchors |
| `data/measurements-notes.md` | prose note that contradicts one CSV value |
| `notes/lab-notes-2024-11.md` | historical lab note, explicitly not validated |
| `admin/version-notes.md` | administrative version/alias/status statements |
| `admin/aliases.json` | alias registry including one broken target |
| `misc/scanned-supplementary.pdf` | generated only in the temporary test run; scan/OCR case |
| `misc/instrument-log.unknownext` | unknown suffix with real UTF-8 text |
| `protocols/empty.txt` | empty file (no evidence possible) |

`tests/run_tests.py` copies this tree to a temporary directory and adds an unreadable
file, a symlink and a binary blob at runtime so no permission bits or binaries need to
be shipped in the submission package.
