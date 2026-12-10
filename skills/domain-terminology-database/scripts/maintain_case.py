#!/usr/bin/env python3
"""Run the C03 maintenance case from the frozen public fixture."""
import sys
from pathlib import Path

from terminology_pipeline import run

ROOT = Path(__file__).resolve().parents[1]

if __name__ == "__main__":
    try:
        print(run(ROOT / "public-cases/C03/input.json"))
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(2)
