#!/usr/bin/env python3
"""Entry point: python fix_figure.py <图稿包目录> <输出目录>

Works from any current working directory: sibling modules are resolved relative
to this file.
"""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from xrd_audit.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
