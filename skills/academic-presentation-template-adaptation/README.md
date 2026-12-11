# Provenance-first Academic Deck Adapter

A text-only Skill package for adapting scientific material or an existing slide deck into a real target PowerPoint template.

## What is evaluator-visible

- target master/layout and theme-token inventory;
- semantic slide-role → layout scoring with consistent role reuse;
- editable text, table, chart, and aspect-preserved image transfer;
- source-unit preservation ledger that prevents silent content loss;
- bilingual theme-font handling and explicit fallback review;
- bounded PDF/PNG rendering with command/hash manifest;
- overflow, collision, inheritance, notes, evidence, and render validation;
- machine-emitted `complete|partial|failed` state.

## End-to-end commands

```bash
python inspect_template.py target.pptx --source-deck starting.pptx \
  --include-installed-fonts --output work/deck-inventory.json

python adapt_deck.py --template target.pptx --source-deck starting.pptx \
  --plan work/slide-plan.json --output output/presentation.pptx \
  --evidence-map output/evidence-map.json --change-log output/change-log.json \
  --speaker-notes output/speaker-notes.json \
  --preservation-ledger output/content-preservation-ledger.json \
  --run-report output/run-report.json

python render_deck.py --pptx output/presentation.pptx \
  --pdf output/presentation.pdf --png-dir output/previews \
  --contact-sheet output/contact-sheet.png --manifest output/render-manifest.json

python validate_deck.py --pptx output/presentation.pptx --template target.pptx \
  --source-deck starting.pptx --pdf output/presentation.pdf \
  --png-dir output/previews --speaker-notes output/speaker-notes.json \
  --evidence-map output/evidence-map.json \
  --preservation-ledger output/content-preservation-ledger.json \
  --output output/validation-report.json
```

See `SKILL.md` for the exact plan schema, source rules, review gates, and honest partial handling. `minimal-example.json` is synthetic and is not a prepared organizer answer.

Dependencies: Python 3.10+, python-pptx 1.x, Pillow. Rendering uses LibreOffice/soffice or Keynote when available; PyMuPDF/pdftoppm is optional.

## Public-source location

`GITHUB_URL.txt` declares the exact challenge directory:
<https://github.com/roshameow/bohrium-ai-product-challenge-skills/tree/main/skills/academic-presentation-template-adaptation>

This candidate is prepared for publication but is not published by this worker; anonymous readback remains a pre-submission gate.
