import csv
import json
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def write_png(path, width, height, pixels):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    raw = b"".join(b"\x00" + bytes(v for pixel in row for v in pixel) for row in pixels)
    data = b"\x89PNG\r\n\x1a\n"
    data += chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
    data += chunk(b"IDAT", zlib.compress(raw, 9))
    data += chunk(b"IEND", b"")
    path.write_bytes(data)


def blank(width, height):
    return [[(255, 255, 255) for _ in range(width)] for _ in range(height)]


def line(pixels, x0, y0, x1, y1, color, radius=1):
    steps = max(abs(x1 - x0), abs(y1 - y0), 1)
    for i in range(steps + 1):
        x = round(x0 + (x1 - x0) * i / steps)
        y = round(y0 + (y1 - y0) * i / steps)
        for yy in range(max(0, y - radius), min(len(pixels), y + radius + 1)):
            for xx in range(max(0, x - radius), min(len(pixels[0]), x + radius + 1)):
                pixels[yy][xx] = color


def rect(pixels, x0, y0, x1, y1, color):
    for y in range(max(0, y0), min(len(pixels), y1 + 1)):
        for x in range(max(0, x0), min(len(pixels[0]), x1 + 1)):
            pixels[y][x] = color


class V3Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def run_reference(self, image, meta, env=None):
        work = self.base / "work"
        output = self.base / "output"
        work.mkdir(exist_ok=True)
        output.mkdir(exist_ok=True)
        runtime = work / "digitize.py"
        shutil.copy2(ROOT / "reference_digitizer.py", runtime)
        case = self.base / "case.json"
        case.write_text(json.dumps(meta), encoding="utf-8")
        subprocess.run([sys.executable, str(ROOT / "artifact_guard.py"), "init", "--case", str(case), "--output", str(output)], check=True)
        command = [sys.executable, str(runtime), str(image), str(case), str(output)]
        self.assertEqual(len(command[2:]), 3)  # script receives exactly image, meta, output
        child_env = None
        if env:
            import os
            child_env = os.environ.copy()
            child_env.update(env)
        subprocess.run(command, check=True, env=child_env)
        subprocess.run([sys.executable, str(ROOT / "artifact_guard.py"), "validate", "--case", str(case), "--output", str(output)], check=True)
        return output

    def test_linear_two_line_png(self):
        width, height = 220, 140
        pixels = blank(width, height)
        line(pixels, 20, 115, 200, 115, (0, 0, 0), 0)
        line(pixels, 20, 15, 20, 115, (0, 0, 0), 0)
        line(pixels, 20, 100, 200, 30, (220, 30, 40), 1)
        line(pixels, 20, 40, 200, 90, (30, 90, 210), 1)
        image = self.base / "chart.png"
        write_png(image, width, height, pixels)
        meta = {
            "case_id": "line-case",
            "title": "Synthetic lines",
            "plot": {"pixel_bounds": {"left": 20, "top": 15, "right": 200, "bottom": 115},
                     "x": {"scale": "linear", "min": 0, "max": 10, "label": "Time"},
                     "y": {"scale": "linear", "min": 0, "max": 100, "label": "Value"}},
            "series": [{"name": "R", "type": "line", "color": "#dc1e28", "color_tolerance": 45},
                       {"name": "B", "type": "line", "color": "#1e5ad2", "color_tolerance": 45}],
            "output_contract": {"ticket": "synthetic-line"}
        }
        output = self.run_reference(image, meta)
        with (output / "data.csv").open(encoding="utf-8") as handle:
            rows = list(csv.DictReader(handle))
        self.assertGreater(len(rows), 150)
        self.assertEqual({r["series"] for r in rows}, {"R", "B"})
        result = json.loads((output / "result.json").read_text())
        self.assertEqual(result["case_id"], "line-case")
        self.assertEqual(result["ticket"], "synthetic-line")
        self.assertEqual(result["status"], "success")
        svg = (output / "figure.svg").read_text()
        self.assertIn("<polyline", svg)
        self.assertNotIn("<image", svg.lower())

    def test_normalized_bars_png(self):
        width, height = 220, 140
        pixels = blank(width, height)
        rect(pixels, 35, 75, 60, 115, (30, 170, 80))
        rect(pixels, 90, 45, 115, 115, (30, 170, 80))
        rect(pixels, 145, 25, 170, 115, (30, 170, 80))
        image = self.base / "bars.png"
        write_png(image, width, height, pixels)
        meta = {
            "case_id": "bar-case",
            "title": "Synthetic bars",
            "plot": {"pixel_bounds": [20, 15, 200, 115],
                     "x": {"scale": "linear", "domain": [0, 4], "label": "Condition"},
                     "y": {"scale": "normalized", "domain": [0, 1], "label": "Fraction"}},
            "series": [{"name": "Bars", "type": "bar", "color": "#1eaa50", "baseline": 0}],
            "output_contract": {"required_outputs": ["data.csv", "figure.svg", "result.json"]}
        }
        output = self.run_reference(image, meta, {"CURVE_DIGITIZER_NO_PIL": "1"})
        with (output / "data.csv").open(encoding="utf-8") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(len(rows), 3)
        ys = sorted(float(row["y"]) for row in rows)
        self.assertAlmostEqual(ys[0], 0.4, delta=0.04)
        self.assertAlmostEqual(ys[-1], 0.9, delta=0.04)
        self.assertIn("<rect", (output / "figure.svg").read_text())

    def test_jpeg_bar_when_pillow_available(self):
        try:
            from PIL import Image, ImageDraw
        except ImportError:
            self.skipTest("Pillow not installed")
        image = self.base / "bars.jpg"
        canvas = Image.new("RGB", (220, 140), "white")
        draw = ImageDraw.Draw(canvas)
        draw.rectangle((45, 60, 75, 115), fill=(240, 120, 20))
        draw.rectangle((120, 30, 150, 115), fill=(240, 120, 20))
        canvas.save(image, quality=92)
        meta = {
            "case_id": "jpeg-case",
            "plot": {"pixel_bounds": [20, 15, 200, 115],
                     "x": {"scale": "linear", "min": 0, "max": 3},
                     "y": {"scale": "linear", "min": 0, "max": 10}},
            "series": [{"name": "J", "type": "bar", "color": "#f07814", "baseline": 0, "color_tolerance": 70}],
            "output_contract": {"job": "jpeg-replay"}
        }
        output = self.run_reference(image, meta)
        with (output / "data.csv").open(encoding="utf-8") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(len(rows), 2)

    def test_guard_preserves_nested_contract_and_partial(self):
        case = self.base / "case.json"
        case.write_text(json.dumps({"payload": {"case_id": "nested-7", "output_contract": {"fields": [{"name": "ticket", "default": "T7"}]}}}), encoding="utf-8")
        out = self.base / "out"
        subprocess.run([sys.executable, str(ROOT / "artifact_guard.py"), "init", "--case", str(case), "--output", str(out)], check=True)
        result = json.loads((out / "result.json").read_text())
        self.assertEqual(result["case_id"], "nested-7")
        self.assertEqual(result["ticket"], "T7")
        self.assertEqual(result["status"], "partial")
        subprocess.run([sys.executable, str(ROOT / "artifact_guard.py"), "validate", "--case", str(case), "--output", str(out)], check=True)


if __name__ == "__main__":
    unittest.main()
