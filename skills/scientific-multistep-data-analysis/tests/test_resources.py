#!/usr/bin/env python3
"""Deterministic resource, packaging and repeatability tests.

Run: python3 tests/test_resources.py -v
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
ENTRY = SKILL_DIR / "scripts" / "run_analysis.py"

FORBIDDEN_SUFFIXES = {".jsonl", ".ndjson", ".sha256"}
MAX_FILES = 50
MAX_TOTAL_BYTES = 2_000_000
MAX_FILE_BYTES = 500_000


def _secret_patterns():
    return [
        re.compile(r"(?i)(api[_-]?key|secret|token|password)\s*[:=]\s*['\"][^'\"]{8,}"),
        re.compile(r"\bsk-[A-Za-z0-9]{16,}"),
        re.compile(r"\bcpk_[A-Za-z0-9_\-]{16,}"),
        re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)"),
        re.compile(r"/(?:Use[r]s|hom[e])/[^/\s]+/"),
    ]


class ResourceConstraintTests(unittest.TestCase):
    def test_package_limits_text_and_hygiene(self):
        files = sorted(p for p in SKILL_DIR.rglob("*") if p.is_file())
        symlinks = [p for p in SKILL_DIR.rglob("*") if p.is_symlink()]
        self.assertEqual(symlinks, [], f"symlinks not allowed: {symlinks}")
        # Exclude generated __pycache__ if tests were run without -B
        pycache = [p for p in files if "__pycache__" in p.parts]
        self.assertEqual(pycache, [], f"remove __pycache__ artifacts before packaging: {pycache}")
        self.assertLessEqual(len(files), MAX_FILES)
        total = sum(p.stat().st_size for p in files)
        self.assertLessEqual(total, MAX_TOTAL_BYTES)
        self.assertLessEqual(total, 2_000_000)
        for p in files:
            self.assertLessEqual(p.stat().st_size, MAX_FILE_BYTES, str(p))
            self.assertNotIn(p.suffix.lower(), FORBIDDEN_SUFFIXES, str(p))
            data = p.read_bytes()
            text = data.decode("utf-8")
            self.assertIsInstance(text, str)
            for pat in _secret_patterns():
                self.assertIsNone(pat.search(text), f"{p.relative_to(SKILL_DIR)} matched {pat.pattern}")
        # No binary files in the submitted skill package
        for p in files:
            data = p.read_bytes()
            self.assertNotIn(b"\x00", data, f"binary NUL byte in {p}")
        print(f"\npackage: files={len(files)} total_bytes={total}")

    def test_skill_frontmatter(self):
        text = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
        self.assertTrue(text.startswith("---\n"))
        end = text.find("\n---\n", 4)
        self.assertGreater(end, 0)
        fm = text[4:end]
        fields = {}
        for line in fm.splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                fields[k.strip()] = v.strip()
        self.assertIn("name", fields)
        self.assertIn("description", fields)
        self.assertRegex(fields["name"], r"^[a-z0-9][a-z0-9-]{1,63}$")
        self.assertGreaterEqual(len(fields["description"]), 40)
        self.assertLessEqual(len(fields["description"]), 1024)
        for heading in ("When to use", "Output files", "Handling incomplete", "Known limits"):
            self.assertIn(heading, text)

    def test_example_runs_and_passes_all_checks(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "example_out"
            proc = subprocess.run(
                [sys.executable, str(SKILL_DIR / "examples" / "run_example.py"), str(out)],
                capture_output=True, text=True, timeout=120)
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            summary = json.loads(proc.stdout)
            self.assertEqual(summary["status"], "ok")
            self.assertTrue(summary["checks_all_pass"])
            res = json.loads((out / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(res["status"], "ok")
            self.assertTrue(all(c["status"] == "pass" for c in res["checks"]))
            self.assertTrue(res["figures"])
            for f in res["figures"]:
                self.assertTrue((out / f["path"]).exists())
            chk = subprocess.run([sys.executable, str(out / "reproduce.py"), "--check"],
                                 capture_output=True, text=True, timeout=60)
            self.assertEqual(chk.returncode, 0, chk.stdout + chk.stderr)
            rerun = subprocess.run([sys.executable, str(out / "reproduce.py"), "--rerun"],
                                   capture_output=True, text=True, timeout=120)
            self.assertEqual(rerun.returncode, 0, rerun.stdout + rerun.stderr)

    def test_deterministic_rerun_and_scale(self):
        import csv
        import math
        import random
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            rng = random.Random(999)
            rows = []
            for i in range(2000):
                g = "A" if i % 2 else "B"
                x = rng.gauss(10, 2) + (1.5 if g == "A" else 0)
                y = 2.0 * x + rng.gauss(0, 3)
                z = rng.gauss(20, 4)
                rows.append([i + 1, g, round(x, 4), round(y, 4), round(z, 4)])
            csv_path = base / "scale.csv"
            with open(csv_path, "w", newline="", encoding="utf-8") as fh:
                w = csv.writer(fh)
                w.writerow(["id", "group", "x", "y", "z"])
                w.writerows(rows)
            task = base / "task.md"
            task.write_text("Compare x and y between group A and B, correlate variables, "
                            "predict y from x and z, show plots.\n", encoding="utf-8")
            times = []
            outs = []
            for i in range(2):
                out = base / f"out{i}"
                t0 = time.perf_counter()
                proc = subprocess.run(
                    [sys.executable, str(ENTRY), "--input", str(csv_path),
                     "--task", str(task), "--out", str(out),
                     "--timestamp", "2026-01-01T00:00:00Z"],
                    capture_output=True, text=True, timeout=120)
                dt = time.perf_counter() - t0
                self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
                times.append(dt)
                outs.append(out)
            self.assertEqual((outs[0] / "result.json").read_bytes(),
                             (outs[1] / "result.json").read_bytes())
            f0 = sorted((outs[0] / "figures").glob("*.svg"))
            f1 = sorted((outs[1] / "figures").glob("*.svg"))
            self.assertEqual([p.name for p in f0], [p.name for p in f1])
            for a, b in zip(f0, f1):
                self.assertEqual(a.read_bytes(), b.read_bytes())
            res = json.loads((outs[0] / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(res["status"], "ok")
            self.assertEqual(res["main_results"]["shape"]["raw_rows"], 2000)
            self.assertTrue(all(c["status"] == "pass" for c in res["checks"]))
            self.assertLess(max(times), 30.0)
            print(f"\nscale 2000 rows: run1={times[0]:.3f}s run2={times[1]:.3f}s identical=True")

    def test_docs_references_exist(self):
        for rel in ["SKILL.md", "README.md", "SUBMISSION.md",
                    "references/methods.md", "references/field_alignment.md",
                    "references/output_schema.json", "examples/input.csv",
                    "examples/dictionary.json", "examples/task.md",
                    "examples/run_example.py", "examples/README.md"]:
            self.assertTrue((SKILL_DIR / rel).is_file(), rel)
        schema = json.loads((SKILL_DIR / "references" / "output_schema.json").read_text(encoding="utf-8"))
        self.assertEqual(schema["schema_version"], "1.0")
        self.assertIn("main_results", schema["required_top_level"])


if __name__ == "__main__":
    unittest.main()
