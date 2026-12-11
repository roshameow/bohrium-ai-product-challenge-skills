# Provenance-first Academic Deck Adapter

A text-only Skill package for adapting scientific material or an existing slide deck into a real target PowerPoint template.

## What is evaluator-visible

- recursive source/template discovery plus an early contract-shaped partial result;
- all-master target layout and theme-token inventory;
- semantic slide-role → layout scoring with consistent role reuse and compatible-placeholder insertion;
- editable text, table, chart, and aspect-preserved image transfer;
- source-unit and source-notes preservation ledger that prevents silent content loss;
- object-level group/SmartArt/equation raster fallback with explicit editability accounting;
- bilingual theme-font handling and image/chart asset provenance;
- bounded PDF/PNG rendering with explicit backend discovery or caller-supplied render command;
- bounded overflow/collision repair evidence plus inheritance, notes, contract, and render validation;
- machine-emitted `complete|partial|failed` state and required-field contract audit.

## End-to-end commands

```bash
python case_pipeline.py prepare --input input --work work --output output

python inspect_template.py work/staged/target.pptx \
  --source-deck work/staged/starting.pptx \
  --include-installed-fonts --output work/deck-inventory.json

# Render the source first only when inventory marks group/SmartArt/equation fallback needs.
python render_deck.py --pptx work/staged/starting.pptx \
  --pdf work/source.pdf --png-dir work/source-previews \
  --manifest work/source-render-manifest.json

python adapt_deck.py --template work/staged/target.pptx \
  --source-deck work/staged/starting.pptx --source-preview-dir work/source-previews \
  --plan work/slide-plan.json --output output/presentation.pptx \
  --evidence-map output/evidence-map.json --change-log output/change-log.json \
  --speaker-notes output/speaker-notes.json \
  --preservation-ledger output/content-preservation-ledger.json \
  --run-report output/run-report.json

python render_deck.py --pptx output/presentation.pptx \
  --pdf output/presentation.pdf --png-dir output/previews \
  --contact-sheet output/contact-sheet.png --manifest output/render-manifest.json

python validate_deck.py --pptx output/presentation.pptx \
  --template work/staged/target.pptx --source-deck work/staged/starting.pptx \
  --pdf output/presentation.pdf --png-dir output/previews \
  --speaker-notes output/speaker-notes.json --evidence-map output/evidence-map.json \
  --preservation-ledger output/content-preservation-ledger.json \
  --render-manifest output/render-manifest.json --output output/validation-report.json

python case_pipeline.py finalize --case input/case.json --output output
```

See `SKILL.md` for the exact plan schema, source rules, review gates, and honest partial handling. `minimal-example.json` is synthetic and is not a prepared organizer answer.

Dependencies: Python 3.10+, python-pptx 1.x, Pillow. Rendering uses LibreOffice/soffice or Keynote when available; PyMuPDF/pdftoppm is optional.

## Public-source location

`GITHUB_URL.txt` declares the exact challenge directory:
<https://github.com/roshameow/bohrium-ai-product-challenge-skills/tree/main/skills/academic-presentation-template-adaptation>

The current best baseline package is publicly available at that directory. This isolated attempt-4 candidate is not published or submitted by this worker.
