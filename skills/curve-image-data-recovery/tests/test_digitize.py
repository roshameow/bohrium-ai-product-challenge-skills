#!/usr/bin/env python3
"""End-to-end tests for digitize.py.

Every synthetic PNG is created inside a temporary directory at runtime.  No
binary test fixture is stored in the package.
"""

import csv
import json
import math
import os
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
DIGITIZE = ROOT / "digitize.py"
VALIDATE_OUTPUTS = ROOT / "validate_outputs.py"
VALIDATE_PACKAGE = ROOT / "validate_package.py"

RED = (214, 39, 40)
BLUE = (31, 119, 180)
GREEN = (44, 160, 44)
ORANGE = (255, 127, 14)


def render(width, height, draw_function, scale=2):
    image = Image.new("RGB", (width * scale, height * scale), "white")
    draw = ImageDraw.Draw(image)
    draw_function(draw, scale)
    return image.resize((width, height), Image.LANCZOS)


def draw_frame(draw, bounds, scale, width=1):
    left, top, right, bottom = bounds
    draw.rectangle([left * scale, top * scale, right * scale, bottom * scale],
                   outline=(30, 30, 30), width=max(1, width * scale))


def linear_y(value, bounds):
    left, top, right, bottom = bounds
    return bottom - (value / 100.0) * (bottom - top)


def linear_x(value, bounds, xmax=10.0):
    left, top, right, bottom = bounds
    return left + (value / xmax) * (right - left)


def log_y(value, bounds, lo=0.1, hi=10000.0):
    left, top, right, bottom = bounds
    fraction = (math.log10(value) - math.log10(lo)) / (math.log10(hi) - math.log10(lo))
    return bottom - fraction * (bottom - top)


def norm_y(value, bounds):
    left, top, right, bottom = bounds
    return bottom - value * (bottom - top)


def make_linear_chart(path, bounds=(90, 60, 590, 420), legend=False):
    width, height = 640, 480

    def draw(d, scale):
        draw_frame(d, bounds, scale)
        points_a = [(linear_x(x / 10.0, bounds), linear_y(10 + 4 * (x / 10.0), bounds))
                    for x in range(0, 101, 4)]
        points_b = [(linear_x(x / 10.0, bounds), linear_y(70 - 3 * (x / 10.0), bounds))
                    for x in range(0, 101, 4)]
        d.line([(x * scale, y * scale) for x, y in points_a],
               fill=RED, width=2 * scale)
        d.line([(x * scale, y * scale) for x, y in points_b],
               fill=BLUE, width=2 * scale)
        if legend:
            # A small isolated red swatch in the upper-right corner.
            d.line([(485 * scale, 90 * scale), (515 * scale, 90 * scale)],
                   fill=RED, width=3 * scale)

    render(width, height, draw).save(path)


def make_log_chart(path, bounds=(90, 60, 590, 420)):
    width, height = 640, 480

    def draw(d, scale):
        draw_frame(d, bounds, scale)
        points = [(linear_x(x / 10.0, bounds), log_y(10 ** (1 + 0.2 * (x / 10.0)), bounds))
                  for x in range(0, 101, 4)]
        d.line([(x * scale, y * scale) for x, y in points],
               fill=BLUE, width=2 * scale)

    render(width, height, draw).save(path)


def make_bar_chart(path, bounds=(90, 60, 590, 420)):
    width, height = 640, 480
    categories = [(0.5, 0.20, 0.38), (1.5, 0.55, 0.70), (2.5, 0.80, 0.92), (3.5, 0.40, 0.60)]
    baseline = 0.10

    def draw(d, scale):
        draw_frame(d, bounds, scale)
        left, top, right, bottom = bounds
        for center, top_a, top_b in categories:
            for offset, top_value, color in ((-0.20, top_a, GREEN), (0.20, top_b, ORANGE)):
                x0 = left + ((center + offset - 0.07) / 5.0) * (right - left)
                x1 = left + ((center + offset + 0.07) / 5.0) * (right - left)
                y0 = norm_y(baseline, bounds)
                y1 = norm_y(top_value, bounds)
                d.rectangle([x0 * scale, y1 * scale, x1 * scale, y0 * scale],
                            fill=color, outline=(30, 30, 30), width=max(1, scale))

    render(width, height, draw).save(path)


def linear_meta(bounds=(90, 60, 590, 420), contract=None):
    meta = {
        "title": "Synthetic linear lines",
        "plot": {
            "pixel_bounds": {"left": bounds[0], "top": bounds[1],
                             "right": bounds[2], "bottom": bounds[3]},
            "x": {"scale": "linear", "min": 0, "max": 10, "label": "Time", "unit": "s"},
            "y": {"scale": "linear", "min": 0, "max": 100, "label": "Response", "unit": "%"},
        },
        "series": [
            {"name": "Control", "type": "line", "color": "#d62728", "width": 2},
            {"name": "Treatment", "type": "line", "color": "#1f77b4", "width": 2},
        ],
    }
    if contract is not None:
        meta["output_contract"] = contract
    return meta


def log_meta(bounds=(90, 60, 590, 420)):
    return {
        "title": "Synthetic log line",
        "plot": {
            "pixel_bounds": {"left": bounds[0], "top": bounds[1],
                             "right": bounds[2], "bottom": bounds[3]},
            "x": {"scale": "linear", "min": 0, "max": 10, "label": "Time"},
            "y": {"scale": "log", "min": 0.1, "max": 10000, "label": "Signal"},
        },
        "series": [{"name": "Decay", "type": "line", "color": "#1f77b4"}],
    }


def bar_meta(bounds=(90, 60, 590, 420)):
    return {
        "title": "Synthetic normalized bars",
        "plot": {
            "pixel_bounds": {"left": bounds[0], "top": bounds[1],
                             "right": bounds[2], "bottom": bounds[3]},
            "x": {"scale": "linear", "min": 0, "max": 5, "label": "Condition"},
            "y": {"scale": "normalized", "min": 0, "max": 1, "label": "Fraction"},
        },
        "series": [
            {"name": "A", "type": "bar", "color": "#2ca02c", "baseline": 0.1},
            {"name": "B", "type": "bar", "color": "#ff7f0e", "baseline": 0.1},
        ],
    }


def write_meta(path, meta):
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(meta, handle)


def run_digitize(image, meta, outdir, extra_args=None):
    command = [sys.executable]
    if extra_args:
        command.extend(extra_args)
    command.extend([str(DIGITIZE), str(image), str(meta), str(outdir)])
    return subprocess.run(command, capture_output=True, text=True)


def read_csv(path):
    with open(path, "r", encoding="utf-8", newline="") as handle:
        reader = csv.reader(handle)
        header = next(reader)
        rows = [(row[0], float(row[1]), float(row[2])) for row in reader]
    return header, rows


def by_series(rows):
    grouped = {}
    for name, x, y in rows:
        grouped.setdefault(name, []).append((x, y))
    return grouped


def interpolate(points, x):
    points = sorted(points)
    if not points:
        return None
    if x <= points[0][0]:
        return points[0][1]
    if x >= points[-1][0]:
        return points[-1][1]
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        if x0 <= x <= x1:
            if x1 == x0:
                return y0
            ratio = (x - x0) / (x1 - x0)
            return y0 + ratio * (y1 - y0)
    return None


def validate_outputs(outdir, meta=None):
    command = [sys.executable, str(VALIDATE_OUTPUTS), str(outdir)]
    if meta is not None:
        command.extend(["--meta", str(meta)])
    result = subprocess.run(command, capture_output=True, text=True)
    report = json.loads(result.stdout)
    return result.returncode, report


class DigitizeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="digitize-test-")
        self.base = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def _paths(self, name):
        image = self.base / (name + ".png")
        meta = self.base / (name + ".json")
        outdir = self.base / (name + "-out")
        return image, meta, outdir

    def test_multiple_linear_lines_and_contract(self):
        image, meta_path, outdir = self._paths("linear")
        make_linear_chart(image)
        contract = {"task_id": "synthetic-linear-001", "expected_series_count": 2,
                    "required_outputs": ["data.csv", "figure.svg", "result.json"],
                    "nested": {"keep": [1, 2, 3]}}
        write_meta(meta_path, linear_meta(contract=contract))
        completed = run_digitize(image, meta_path, outdir)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        result = json.loads((outdir / "result.json").read_text())
        self.assertEqual(result["status"], "success")
        for key, value in contract.items():
            self.assertEqual(result[key], value)
        header, rows = read_csv(outdir / "data.csv")
        self.assertEqual(header, ["series", "x", "y"])
        grouped = by_series(rows)
        self.assertEqual(set(grouped), {"Control", "Treatment"})
        self.assertGreater(len(grouped["Control"]), 30)
        self.assertGreater(len(grouped["Treatment"]), 30)
        for name, expected_at in (("Control", {2.0: 18.0, 5.0: 30.0, 8.0: 42.0}),
                                  ("Treatment", {2.0: 64.0, 5.0: 55.0, 8.0: 46.0})):
            for x, expected_y in expected_at.items():
                recovered = interpolate(grouped[name], x)
                self.assertIsNotNone(recovered)
                self.assertLess(abs(recovered - expected_y), 2.5,
                                "%s at x=%s: %.2f vs %.2f" % (name, x, recovered, expected_y))
        svg_text = (outdir / "figure.svg").read_text()
        self.assertNotIn("<image", svg_text.lower())
        self.assertNotIn("base64", svg_text.lower())
        root = ET.fromstring(svg_text)
        tags = [element.tag.rsplit("}", 1)[-1] for element in root.iter()]
        self.assertIn("text", tags)
        self.assertGreaterEqual(tags.count("polyline"), 2)
        text_values = ["".join(element.itertext()) for element in root.iter()
                       if element.tag.rsplit("}", 1)[-1] == "text"]
        self.assertIn("Control", text_values)
        self.assertIn("Treatment", text_values)
        rc, report = validate_outputs(outdir, meta_path)
        self.assertEqual(rc, 0, report)

    def test_jpeg_color_segmentation(self):
        image = self.base / "compressed.jpg"
        meta_path = self.base / "compressed.json"
        outdir = self.base / "compressed-out"
        make_linear_chart(image)
        write_meta(meta_path, linear_meta())
        completed = run_digitize(image, meta_path, outdir)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        result = json.loads((outdir / "result.json").read_text())
        self.assertIn(result["status"], ("success", "partial"))
        header, rows = read_csv(outdir / "data.csv")
        self.assertEqual(header, ["series", "x", "y"])
        grouped = by_series(rows)
        self.assertEqual(set(grouped), {"Control", "Treatment"})
        self.assertLess(abs(interpolate(grouped["Control"], 5.0) - 30.0), 4.0)
        rc, report = validate_outputs(outdir, meta_path)
        self.assertEqual(rc, 0, report)

    def test_schema_and_list_output_contracts(self):
        image, meta_path, outdir = self._paths("schema-contract")
        make_linear_chart(image)
        meta = linear_meta()
        meta["case_id"] = "schema-contract-001"
        meta["output_contract"] = {
            "type": "object",
            "required": ["case_id", "analysis_result", "run_status", "custom_default"],
            "properties": {
                "case_id": {"type": "string"},
                "analysis_result": {"type": "object"},
                "run_status": {"type": "string"},
                "custom_default": {"type": "integer", "default": 7}
            }
        }
        write_meta(meta_path, meta)
        completed = run_digitize(image, meta_path, outdir)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        result = json.loads((outdir / "result.json").read_text())
        self.assertEqual(result["case_id"], "schema-contract-001")
        self.assertEqual(result["analysis_result"], {"data": "data.csv", "figure": "figure.svg"})
        self.assertEqual(result["run_status"], result["status"])
        self.assertEqual(result["custom_default"], 7)
        rc, report = validate_outputs(outdir, meta_path)
        self.assertEqual(rc, 0, report)

        list_meta = linear_meta()
        list_meta["case_id"] = "list-contract-001"
        list_meta["output_contract"] = ["case_id", "figure_svg"]
        list_path = self.base / "list-contract.json"
        list_out = self.base / "list-contract-out"
        write_meta(list_path, list_meta)
        completed = run_digitize(image, list_path, list_out)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        list_result = json.loads((list_out / "result.json").read_text())
        self.assertEqual(list_result["case_id"], "list-contract-001")
        self.assertEqual(list_result["figure_svg"], "figure.svg")
        rc, report = validate_outputs(list_out, list_path)
        self.assertEqual(rc, 0, report)

        defaults_meta = linear_meta()
        defaults_meta["case_id"] = "defaults-contract-001"
        defaults_meta["output_contract"] = {
            "defaults": {"ticket": "T-DIRECT"},
            "result_fields": {"ticket": None},
            "fields": ["data_csv"],
        }
        defaults_path = self.base / "defaults-contract.json"
        defaults_out = self.base / "defaults-contract-out"
        write_meta(defaults_path, defaults_meta)
        completed = run_digitize(image, defaults_path, defaults_out)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        defaults_result = json.loads((defaults_out / "result.json").read_text())
        self.assertEqual(defaults_result["ticket"], "T-DIRECT")
        self.assertEqual(defaults_result["data_csv"], "data.csv")
        rc, report = validate_outputs(defaults_out, defaults_path)
        self.assertEqual(rc, 0, report)

    def test_logarithmic_line(self):
        image, meta_path, outdir = self._paths("log")
        make_log_chart(image)
        write_meta(meta_path, log_meta())
        completed = run_digitize(image, meta_path, outdir)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        result = json.loads((outdir / "result.json").read_text())
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["calibration"]["y"]["scale"], "log")
        header, rows = read_csv(outdir / "data.csv")
        self.assertEqual(header, ["series", "x", "y"])
        grouped = by_series(rows)
        self.assertIn("Decay", grouped)
        for x in (2.0, 5.0, 8.0):
            expected = 10 ** (1 + 0.2 * x)
            recovered = interpolate(grouped["Decay"], x)
            self.assertIsNotNone(recovered)
            self.assertLess(abs(recovered - expected) / expected, 0.12,
                            "x=%s recovered=%.3f expected=%.3f" % (x, recovered, expected))
        rc, report = validate_outputs(outdir, meta_path)
        self.assertEqual(rc, 0, report)

    def test_normalized_vertical_bars_nonzero_baseline(self):
        image, meta_path, outdir = self._paths("bars")
        make_bar_chart(image)
        write_meta(meta_path, bar_meta())
        completed = run_digitize(image, meta_path, outdir)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        result = json.loads((outdir / "result.json").read_text())
        self.assertEqual(result["status"], "success")
        header, rows = read_csv(outdir / "data.csv")
        self.assertEqual(header, ["series", "x", "y"])
        grouped = by_series(rows)
        self.assertEqual(set(grouped), {"A", "B"})
        expected_a = {0.3: 0.20, 1.3: 0.55, 2.3: 0.80, 3.3: 0.40}
        expected_b = {0.7: 0.38, 1.7: 0.70, 2.7: 0.92, 3.7: 0.60}
        for name, expected in (("A", expected_a), ("B", expected_b)):
            self.assertGreaterEqual(len(grouped[name]), 4)
            for x, expected_y in expected.items():
                recovered = interpolate(grouped[name], x)
                self.assertIsNotNone(recovered)
                self.assertLess(abs(recovered - expected_y), 0.035,
                                "%s at x=%s: %.3f vs %.3f" % (name, x, recovered, expected_y))
            entry = next(item for item in result["series"] if item["name"] == name)
            self.assertEqual(entry["baseline_value"], 0.1)
            self.assertEqual(entry["baseline_source"], "declared")
        svg_text = (outdir / "figure.svg").read_text()
        self.assertGreater(svg_text.count("<rect"), 8)
        rc, report = validate_outputs(outdir, meta_path)
        self.assertEqual(rc, 0, report)

    def test_positive_and_negative_bars(self):
        image, meta_path, outdir = self._paths("signed-bars")
        bounds = (90, 60, 590, 420)

        def map_y(value):
            return bounds[3] - ((value + 100.0) / 200.0) * (bounds[3] - bounds[1])

        def draw(d, scale):
            draw_frame(d, bounds, scale)
            baseline = map_y(0)
            for center, value in ((1.5, 30.0), (3.5, -40.0)):
                x0 = bounds[0] + ((center - 0.25) / 5.0) * (bounds[2] - bounds[0])
                x1 = bounds[0] + ((center + 0.25) / 5.0) * (bounds[2] - bounds[0])
                d.rectangle([x0 * scale, min(baseline, map_y(value)) * scale,
                             x1 * scale, max(baseline, map_y(value)) * scale],
                            fill=RED, outline=RED)

        render(640, 480, draw).save(image)
        meta = {
            "title": "Signed bars",
            "plot": {
                "pixel_bounds": {"left": bounds[0], "top": bounds[1],
                                 "right": bounds[2], "bottom": bounds[3]},
                "x": {"scale": "linear", "min": 0, "max": 5, "label": "Condition"},
                "y": {"scale": "linear", "min": -100, "max": 100, "label": "Change"}
            },
            "series": [{"name": "Delta", "type": "bar", "color": "#d62728", "baseline": 0}]
        }
        write_meta(meta_path, meta)
        completed = run_digitize(image, meta_path, outdir)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        header, rows = read_csv(outdir / "data.csv")
        self.assertEqual(header, ["series", "x", "y"])
        values = sorted(y for name, _x, y in rows if name == "Delta")
        self.assertEqual(len(values), 2)
        self.assertLess(abs(values[0] - (-40.0)), 3.0)
        self.assertLess(abs(values[1] - 30.0), 3.0)
        rc, report = validate_outputs(outdir, meta_path)
        self.assertEqual(rc, 0, report)

    def test_inferred_frame_without_explicit_bounds(self):
        image, meta_path, outdir = self._paths("inferred")
        make_linear_chart(image)
        meta = linear_meta()
        meta["plot"].pop("pixel_bounds")
        meta["series"] = [meta["series"][0]]
        write_meta(meta_path, meta)
        completed = run_digitize(image, meta_path, outdir)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        result = json.loads((outdir / "result.json").read_text())
        self.assertIn(result["status"], ("success", "partial"))
        self.assertEqual(result["calibration"]["source"], "inferred_frame")
        header, rows = read_csv(outdir / "data.csv")
        self.assertEqual(header, ["series", "x", "y"])
        grouped = by_series(rows)
        recovered = interpolate(grouped["Control"], 8.0)
        self.assertLess(abs(recovered - 42.0), 4.0)
        rc, report = validate_outputs(outdir, meta_path)
        self.assertEqual(rc, 0, report)

    def test_legend_swatch_is_excluded(self):
        image, meta_path, outdir = self._paths("legend")
        make_linear_chart(image, legend=True)
        meta = linear_meta()
        meta["series"] = [meta["series"][0]]
        write_meta(meta_path, meta)
        completed = run_digitize(image, meta_path, outdir)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        result = json.loads((outdir / "result.json").read_text())
        entry = result["series"][0]
        self.assertGreater(entry.get("legend_pixels_excluded", 0), 0)
        header, rows = read_csv(outdir / "data.csv")
        grouped = by_series(rows)
        recovered = interpolate(grouped["Control"], 8.0)
        self.assertLess(abs(recovered - 42.0), 3.0)

    def test_line_gap_is_not_bridged(self):
        image, meta_path, outdir = self._paths("gap")
        bounds = (90, 60, 590, 420)

        def draw(d, scale):
            draw_frame(d, bounds, scale)
            first = [(linear_x(x / 10.0, bounds), linear_y(20 + 3 * (x / 10.0), bounds))
                     for x in range(0, 41, 4)]
            second = [(linear_x(x / 10.0, bounds), linear_y(20 + 3 * (x / 10.0), bounds))
                      for x in range(60, 101, 4)]
            for points in (first, second):
                d.line([(x * scale, y * scale) for x, y in points], fill=RED, width=2 * scale)

        render(640, 480, draw).save(image)
        meta = linear_meta()
        meta["series"] = [meta["series"][0]]
        write_meta(meta_path, meta)
        completed = run_digitize(image, meta_path, outdir)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        result = json.loads((outdir / "result.json").read_text())
        self.assertEqual(result["status"], "partial")
        entry = result["series"][0]
        self.assertGreaterEqual(len(entry.get("gaps", [])), 1)
        svg_text = (outdir / "figure.svg").read_text()
        self.assertGreaterEqual(svg_text.count("<polyline"), 2)

    def test_missing_declared_series_is_partial(self):
        image, meta_path, outdir = self._paths("missing-series")
        make_linear_chart(image)
        meta = linear_meta()
        meta["series"].append({"name": "Absent", "type": "line", "color": "#2ca02c"})
        write_meta(meta_path, meta)
        completed = run_digitize(image, meta_path, outdir)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        result = json.loads((outdir / "result.json").read_text())
        self.assertEqual(result["status"], "partial")
        absent = next(entry for entry in result["series"] if entry["name"] == "Absent")
        self.assertEqual(absent["csv_rows"], 0)
        self.assertTrue(any("Absent" in warning for warning in result["warnings"]))

    def test_nearly_identical_colors_are_reported_as_ambiguous(self):
        image, meta_path, outdir = self._paths("ambiguous")
        bounds = (90, 60, 590, 420)

        def draw(d, scale):
            draw_frame(d, bounds, scale)
            for y0, y1 in ((20, 50), (35, 65)):
                points = [(linear_x(x / 10.0, bounds), linear_y(y0 + (y1 - y0) * (x / 10.0), bounds))
                          for x in range(0, 101, 4)]
                d.line([(x * scale, y * scale) for x, y in points], fill=(250, 20, 20), width=2 * scale)

        render(640, 480, draw).save(image)
        meta = linear_meta()
        meta["series"] = [
            {"name": "A", "type": "line", "color": "#fa1414"},
            {"name": "B", "type": "line", "color": "#fa1515"},
        ]
        write_meta(meta_path, meta)
        completed = run_digitize(image, meta_path, outdir)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        result = json.loads((outdir / "result.json").read_text())
        self.assertEqual(result["status"], "partial")
        self.assertTrue(any("identical" in warning.lower() or "similar" in warning.lower()
                            for warning in result["warnings"]))

    def test_honest_failure_and_malformed_metadata(self):
        image, meta_path, outdir = self._paths("invalid-log")
        make_log_chart(image)
        meta = log_meta()
        meta["plot"]["y"]["min"] = 0
        write_meta(meta_path, meta)
        completed = run_digitize(image, meta_path, outdir)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        result = json.loads((outdir / "result.json").read_text())
        self.assertEqual(result["status"], "failed")
        self.assertTrue(any("log" in warning.lower() for warning in result["warnings"]))
        self.assertEqual((outdir / "data.csv").read_text(), "series,x,y\n")
        svg_text = (outdir / "figure.svg").read_text()
        self.assertIn("Visual estimate", svg_text)
        self.assertNotIn("<image", svg_text.lower())
        rc, report = validate_outputs(outdir, meta_path)
        self.assertEqual(rc, 0, report)

        bad_meta = self.base / "malformed.json"
        bad_meta.write_text("{not valid json", encoding="utf-8")
        bad_out = self.base / "malformed-out"
        completed = run_digitize(image, bad_meta, bad_out)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        bad_result = json.loads((bad_out / "result.json").read_text())
        self.assertEqual(bad_result["status"], "failed")
        self.assertEqual((bad_out / "data.csv").read_text(), "series,x,y\n")
        self.assertTrue((bad_out / "figure.svg").read_text().strip().startswith("<?xml"))

    def test_missing_pillow_uses_stdlib_png_decoder(self):
        image, meta_path, outdir = self._paths("no-pillow")
        make_linear_chart(image)
        write_meta(meta_path, linear_meta())
        completed = run_digitize(image, meta_path, outdir, extra_args=["-S"])
        self.assertEqual(completed.returncode, 0, completed.stderr)
        for name in ("data.csv", "figure.svg", "result.json"):
            self.assertTrue((outdir / name).is_file(), name)
        result = json.loads((outdir / "result.json").read_text())
        self.assertIn(result["status"], ("success", "partial"))
        self.assertEqual(result["input"]["decoder_backend"], "stdlib-png")
        self.assertGreater(len((outdir / "data.csv").read_text().splitlines()), 2)
        rc, report = validate_outputs(outdir, meta_path)
        self.assertEqual(rc, 0, report)

    def test_package_validator(self):
        completed = subprocess.run([sys.executable, str(VALIDATE_PACKAGE)],
                                   capture_output=True, text=True)
        report = json.loads(completed.stdout)
        self.assertEqual(completed.returncode, 0, report)


if __name__ == "__main__":
    unittest.main(verbosity=2)
