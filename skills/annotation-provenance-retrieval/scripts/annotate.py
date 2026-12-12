#!/usr/bin/env python3
"""Command-line entry point for the annotation-provenance Skill.

The engine lives in sibling modules so that the CLI stays trivial and the
pieces stay testable:

    scripts/annotate.py   this CLI (argparse -> engine commands)
    scripts/engine.py     inventory, anchors, notes, index, retrieval, validate
    scripts/carriers.py   JSON/Markdown/HTML/OOXML carriers
    scripts/pdfkit.py     standard-library PDF annotation reader

Standard library only; no network access; deterministic for identical input.
"""
from __future__ import annotations

import os
import sys

# Never write ``__pycache__`` into the installed Skill directory: it would add
# non-text resources to the package and fail on a read-only mount.
sys.dont_write_bytecode = True

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from engine import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
