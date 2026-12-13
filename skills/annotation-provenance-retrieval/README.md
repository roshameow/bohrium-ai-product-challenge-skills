# annotation-provenance-retrieval

A standard-library, offline Skill for turning reading annotations into a
reviewable, retrievable knowledge base with intact provenance.

- **Provenance first.** Each anchor keeps the carrying file, its SHA-256, the
  page and page basis, raw and normalised coordinates, colour, annotation type,
  author, timestamps and the carrier's own id.
- **No fabrication.** An unresolved page or locator stays `null` with an
  explicit uncertainty; a note excerpt that is not a real substring of the
  anchor text fails validation.
- **Type and colour discipline.** Highlight/underline/strike-out/squiggle/
  sticky-note/free-text/ink stay distinct; a colour meaning is attached only
  from a supplied legend.
- **Version awareness.** Byte-identical downloads are grouped by SHA-256;
  distinct versions stay distinct and are linked only with evidence.
- **Retrieval with receipts.** A deterministic index plus a CLI that records
  the exact terms, field, match mode and a recall caveat, and supports topic,
  tag, entity, source (path or web-clipping URL), type, colour, page and time
  (`--field time` / `--year`) queries.
- **Memory-bounded.** Every read and in-memory collection has a hard ceiling, so
  a huge sidecar export or PDF cannot OOM the evaluator; a capped run records
  the omitted count instead of losing it silently (see `SKILL.md`).

## Quick start

```bash
python3 scripts/annotate.py inspect  --input /input
python3 scripts/annotate.py prepare  --input /input --work /app/work/annotations --output /app/output
# author notes.json / identity.json / answers.json from EVIDENCE_BRIEF.md
python3 scripts/annotate.py finalize --input /input --work /app/work/annotations --output /app/output
python3 scripts/annotate.py validate --input /input --work /app/work/annotations --output /app/output
python3 scripts/annotate.py retrieve --index /app/output/index.json --query "drying protocol"
```

## Layout

| Path | Purpose |
|---|---|
| `scripts/annotate.py` | CLI entry point |
| `scripts/engine.py` | inventory, anchors, notes, index, retrieval, validation, contract adapter |
| `scripts/carriers.py` | JSON/JSONL, CSV/TSV, Markdown, HTML and OOXML carriers; PDF/OOXML document metadata |
| `scripts/pdfkit.py` | standard-library PDF annotation reader |
| `references/` | anchor model, type/colour, versions, retrieval, contract, failures |
| `examples/synthetic-annotations/` | a text-only worked example (marked as example) |
| `tests/` | behaviour suite, 96 MB / 128 MB `RLIMIT_AS` resource guard and package validator |

Dependency-free; Python 3.9+. No network. See `SKILL.md` for the full protocol
and `OUTPUT_CONTRACT.md` for the schemas.
