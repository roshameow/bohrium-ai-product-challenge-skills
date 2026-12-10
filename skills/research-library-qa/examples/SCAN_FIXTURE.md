# Synthetic scan fixture

`tests/run_tests.py` creates `misc/scanned-supplementary.pdf` only inside a temporary
runtime directory. The file is a tiny synthetic marker, not a real or organizer PDF.
This keeps the submitted package text-only while testing scan/OCR refusal handling.
