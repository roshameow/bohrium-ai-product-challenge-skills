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

## Run from a reviewed slide plan

```bash
python deliver.py --case case.json --template target.pptx --source-deck starting.pptx \
  --plan slide-plan.json --output new-output
```

The plan is authored from the actual case, not inferred from filenames. Add `--source paper.pdf` for a supporting paper. Inspect the generated contact sheet, notes, and references before delivery. Use fresh directories. A render failure does not delete previous work.

**Renderers.** Default: installed LibreOffice or Keynote. For LibreOffice PDF rasterization install PyMuPDF or use `pdftoppm`. Optional offline alternative: on a trusted development machine with Node.js, install `@matbee/libreoffice-converter@2.7.2` separately in a dedicated directory (`npm install --ignore-scripts --prefix ./office-tools @matbee/libreoffice-converter@2.7.2`), set `NODE_PATH` to that directory's absolute `node_modules` path, then append `--backend wasm` and, for CJK, `--font-file /path/to/licensed-font.ttc`. Do not put dependencies or fonts inside the Skill. Never load modules from a case or download them in the evaluator. WASM supports conversion locally; it does not verify Microsoft PowerPoint behavior. For unsupported equations, inspect the native expression and manually check the alternative rather than trust incomplete text.

## Individual phase commands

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

Dependencies: Python 3.10+, python-pptx 1.x, Pillow. Rendering uses LibreOffice/soffice or Keynote when available; use PyMuPDF or pdftoppm for PDF rasterization.

## Public-source location

`GITHUB_URL.txt` declares the exact challenge directory:
<https://github.com/roshameow/bohrium-ai-product-challenge-skills/tree/main/skills/academic-presentation-template-adaptation>

Run `python selftest.py` for synthetic structural and failed-export regression checks. Use a separate output directory for every revision. See `SKILL.md` for limitations and finalization.
