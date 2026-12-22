#!/usr/bin/env python3
"""Root-level forwarder for the figure text repair engine.

The challenge statement declares the Skill entry point as ``SKILL.md`` at the
package root and notes that a package may be executed from its own root, so this
file keeps the runnable entry reachable at the package root as well as under
``scripts/``. It resolves ``scripts/label_relayout.py`` relative to its own
location (so any current working directory works) and forwards every argument
unchanged::

    python3 <package-root>/relayout.py --case /input/case.json --input-dir /input --output-dir /app/output
    python3 -X utf8 <package-root>/relayout.py --case /input/case.json

Exit code and output are exactly those of the engine (advisory exit 0 by default).
"""
from __future__ import annotations

import runpy
import sys
from pathlib import Path

sys.dont_write_bytecode = True
ENGINE = "scripts/label_relayout.py"


def main() -> int:
    here = Path(__file__).resolve().parent
    engine = here / ENGINE
    if not engine.is_file():
        sys.stderr.write(f"[relayout] forwarder could not find {ENGINE} beside itself at {here}; "
                         f"run scripts/label_relayout.py directly\n")
        return 2
    sys.argv = [str(engine)] + sys.argv[1:]
    runpy.run_path(str(engine), run_name="__main__")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
