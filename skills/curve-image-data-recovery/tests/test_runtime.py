#!/usr/bin/env python3
"""Runtime repair tests: discovery, wrappers, install-free PNG, and safe failure."""
import json
import os
from pathlib import Path
import subprocess
import struct
import sys
import tempfile
import zlib
import unittest

ROOT = Path(__file__).resolve().parents[1]
PROBE = ROOT / "runtime_probe.py"
sys.path.insert(0, str(ROOT))
import runtime_probe  # noqa: E402


def metadata():
    return {
        "title": "Wrapped chart",
        "plot": {
            "pixel_bounds": {"left": 10, "top": 8, "right": 70, "bottom": 50},
            "x_axis": {"scale": "linear", "min": 0, "max": 6, "label": "Time"},
            "y_axis": {"scale": "linear", "min": 0, "max": 10, "label": "Signal"},
        },
        "datasets": [{"label": "Trace", "chart_type": "line", "colour": "#d62728"}],
    }


def run_probe(input_dir, work_dir, output_dir, env_update=None):
    env = os.environ.copy()
    env["CURVE_DIGITIZER_FORCE_STDLIB"] = "1"
    if env_update:
        env.update(env_update)
    return subprocess.run(
        [sys.executable, "-S", str(PROBE), "run", str(input_dir), str(work_dir), str(output_dir)],
        text=True, capture_output=True, env=env,
    )


class RuntimeRepairTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="curve-runtime-test-")
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def dirs(self, name):
        input_dir = self.root / name / "input"
        work_dir = self.root / name / "work"
        output_dir = self.root / name / "output"
        input_dir.mkdir(parents=True)
        return input_dir, work_dir, output_dir

    def assert_artifacts(self, output_dir):
        for name in ("data.csv", "figure.svg", "result.json"):
            self.assertTrue((output_dir / name).is_file(), name)

    def test_external_wrapped_metadata_and_schema_contract_without_pillow(self):
        input_dir, work_dir, output_dir = self.dirs("external-wrapper")
        runtime_probe.write_test_png(input_dir / "curve-chart.png")
        (input_dir / "chart-meta.json").write_text(json.dumps({"payload": {"chart_metadata": metadata()}}), encoding="utf-8")
        case = {
            "case_id": "wrapper-external-001",
            "materials": [
                {"role": "chart-image", "path": "curve-chart.png"},
                {"role": "metadata", "path": "chart-meta.json"},
            ],
            "output_contract": {
                "type": "object",
                "required": ["case_id", "status", "result", "evidence", "uncertainty", "changes"],
                "properties": {
                    "case_id": {"type": "string"}, "status": {"type": "string"},
                    "result": {"type": "object"}, "evidence": {"type": "object"},
                    "uncertainty": {"type": "object"}, "changes": {"type": "array"},
                },
            },
        }
        (input_dir / "case.json").write_text(json.dumps(case), encoding="utf-8")
        proc = run_probe(input_dir, work_dir, output_dir)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assert_artifacts(output_dir)
        result = json.loads((output_dir / "result.json").read_text())
        self.assertEqual(result["case_id"], "wrapper-external-001")
        self.assertIn(result["status"], ("success", "partial"))
        self.assertEqual(result["input"]["decoder_backend"], "stdlib-png")
        self.assertEqual(result["result"]["data_csv"], "data.csv")
        self.assertIsInstance(result["changes"], list)
        rows = (output_dir / "data.csv").read_text().splitlines()
        self.assertGreater(len(rows), 2)
        probe = json.loads((work_dir / "runtime_probe.json").read_text())
        argv = probe["exact_digitize_argv"]
        self.assertEqual(Path(argv[1]).name, "digitize.py")
        self.assertEqual(len(argv[2:]), 3)
        self.assertEqual(Path(argv[4]).resolve(), output_dir.resolve())

    def test_nested_case_metadata_and_explicit_image_alias(self):
        input_dir, work_dir, output_dir = self.dirs("nested-case")
        runtime_probe.write_test_png(input_dir / "actual.png")
        runtime_probe.write_test_png(input_dir / "logo.png")
        case = {
            "id": "challenge-c429b75d",
            "payload": {
                "case_id": "nested-case-002",
                "inputs": {
                    "image_file": "actual.png",
                    "configuration": {"metadata": metadata()},
                },
                "outputContract": ["case_id", "figure_svg", "run_status"],
            }
        }
        (input_dir / "case.json").write_text(json.dumps(case), encoding="utf-8")
        proc = run_probe(input_dir, work_dir, output_dir)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        result = json.loads((output_dir / "result.json").read_text())
        self.assertEqual(result["case_id"], "nested-case-002")
        self.assertEqual(result["figure_svg"], "figure.svg")
        self.assertEqual(result["run_status"], result["status"])
        self.assertEqual(result["input"]["image_name"], "actual.png")

    def test_missing_inputs_still_emit_contract_complete_failure(self):
        input_dir, work_dir, output_dir = self.dirs("missing")
        case = {
            "case_id": "missing-003",
            "output_contract": {
                "type": "object",
                "required": ["case_id", "status", "result", "evidence", "uncertainties", "changes"],
                "properties": {
                    "result": {"type": "object"}, "uncertainties": {"type": "array"},
                    "changes": {"type": "array"},
                },
                "defaults": {"ticket": "T-003"},
                "result_fields": {"ticket": None},
                "fields": ["data_csv"],
            },
        }
        (input_dir / "case.json").write_text(json.dumps(case), encoding="utf-8")
        proc = run_probe(input_dir, work_dir, output_dir)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assert_artifacts(output_dir)
        result = json.loads((output_dir / "result.json").read_text())
        self.assertEqual(result["case_id"], "missing-003")
        self.assertEqual(result["status"], "failed")
        self.assertEqual((output_dir / "data.csv").read_text(), "series,x,y\n")
        self.assertIsInstance(result["result"], dict)
        self.assertIsInstance(result["uncertainties"], list)
        self.assertIsInstance(result["changes"], list)
        self.assertEqual(result["ticket"], "T-003")
        self.assertEqual(result["data_csv"], "data.csv")
        probe = json.loads((work_dir / "runtime_probe.json").read_text())
        self.assertEqual(probe["validation_returncode"], 0)

    def test_explicit_logo_does_not_beat_explicit_chart(self):
        input_dir, work_dir, output_dir = self.dirs("logo-selection")
        runtime_probe.write_test_png(input_dir / "a-logo.png")
        runtime_probe.write_test_png(input_dir / "z-chart.png")
        (input_dir / "meta.json").write_text(json.dumps(metadata()), encoding="utf-8")
        (input_dir / "case.json").write_text(json.dumps({
            "case_id": "selection-004",
            "assets": [
                {"role": "logo_image", "path": "a-logo.png"},
                {"role": "metadata", "path": "meta.json"},
            ],
        }), encoding="utf-8")
        proc = run_probe(input_dir, work_dir, output_dir)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        result = json.loads((output_dir / "result.json").read_text())
        self.assertEqual(result["input"]["image_name"], "z-chart.png")

    def test_oversized_png_header_fails_before_decompression(self):
        input_dir, work_dir, output_dir = self.dirs("oversized-png")
        def chunk(kind, data):
            return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff)
        huge = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 100000, 100000, 8, 2, 0, 0, 0)) + chunk(b"IEND", b"")
        (input_dir / "huge.png").write_bytes(huge)
        (input_dir / "meta.json").write_text(json.dumps(metadata()), encoding="utf-8")
        (input_dir / "case.json").write_text(json.dumps({"case_id": "huge-005", "image": "huge.png", "metadata": "meta.json"}), encoding="utf-8")
        fake_bin = self.root / "fake-bin"
        fake_bin.mkdir()
        marker = self.root / "external-decoder-ran"
        convert = fake_bin / "convert"
        convert.write_text("#!/bin/sh\necho invoked > \"$DECODER_MARKER\"\nexit 1\n", encoding="utf-8")
        convert.chmod(0o755)
        proc = run_probe(input_dir, work_dir, output_dir, {"PATH": str(fake_bin), "DECODER_MARKER": str(marker)})
        self.assertEqual(proc.returncode, 0, proc.stderr)
        result = json.loads((output_dir / "result.json").read_text())
        self.assertEqual(result["status"], "failed")
        self.assertIn("dimensions", " ".join(result["warnings"]))
        self.assertFalse(marker.exists(), "oversized PNG must not reach external decoders")
        self.assert_artifacts(output_dir)

    def test_oversized_image_file_never_reaches_external_decoder(self):
        input_dir, work_dir, output_dir = self.dirs("oversized-file")
        oversized = input_dir / "huge-file.png"
        oversized.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 32)
        with oversized.open("r+b") as handle:
            handle.truncate(64 * 1024 * 1024 + 1)
        (input_dir / "meta.json").write_text(json.dumps(metadata()), encoding="utf-8")
        (input_dir / "case.json").write_text(json.dumps({"case_id": "huge-file-006", "image": "huge-file.png", "metadata": "meta.json"}), encoding="utf-8")
        fake_bin = self.root / "fake-bin-large"
        fake_bin.mkdir()
        marker = self.root / "large-external-ran"
        convert = fake_bin / "convert"
        convert.write_text("#!/bin/sh\necho invoked > \"$DECODER_MARKER\"\nexit 1\n", encoding="utf-8")
        convert.chmod(0o755)
        proc = run_probe(input_dir, work_dir, output_dir, {"PATH": str(fake_bin), "DECODER_MARKER": str(marker)})
        self.assertEqual(proc.returncode, 0, proc.stderr)
        result = json.loads((output_dir / "result.json").read_text())
        self.assertEqual(result["status"], "failed")
        self.assertFalse(marker.exists(), "oversized image file must not reach external decoders")
        self.assertIn("byte runtime limit", " ".join(result["warnings"]))

    def test_symlinked_fallback_inputs_outside_input_are_ignored(self):
        if not hasattr(os, "symlink"):
            self.skipTest("symlink unavailable")
        input_dir, work_dir, output_dir = self.dirs("symlink-boundary")
        outside = self.root / "outside.png"
        runtime_probe.write_test_png(outside)
        try:
            os.symlink(outside, input_dir / "curve-chart.png")
        except OSError as exc:
            self.skipTest(str(exc))
        (input_dir / "case.json").write_text(json.dumps({"case_id": "symlink-006"}), encoding="utf-8")
        proc = run_probe(input_dir, work_dir, output_dir)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        result = json.loads((output_dir / "result.json").read_text())
        self.assertEqual(result["status"], "failed")
        self.assertIsNone(result["input"]["image_name"])

    def test_direct_reserved_contract_is_echoed_and_valid(self):
        input_dir, work_dir, output_dir = self.dirs("reserved-contract")
        (input_dir / "case.json").write_text(json.dumps({
            "case_id": "reserved-007",
            "output_contract": {"status": "platform-status", "data_csv": ""},
        }), encoding="utf-8")
        proc = run_probe(input_dir, work_dir, output_dir)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        result = json.loads((output_dir / "result.json").read_text())
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["contract_echo"]["status"], "platform-status")
        self.assertEqual(result["data_csv"], "data.csv")
        probe = json.loads((work_dir / "runtime_probe.json").read_text())
        self.assertEqual(probe["validation_returncode"], 0)

    def test_invalid_existing_outputs_are_replaced_by_valid_failure_set(self):
        input_dir, work_dir, output_dir = self.dirs("validation-repair")
        (input_dir / "case.json").write_text(json.dumps({"case_id": "repair-006", "output_contract": ["case_id", "data_csv"]}), encoding="utf-8")
        discovery, report, meta_path = runtime_probe.prepare(input_dir, work_dir, output_dir)
        (output_dir / "figure.svg").write_text("not xml", encoding="utf-8")
        runtime_probe.validate_or_repair(discovery, report, meta_path, work_dir, output_dir)
        result = json.loads((output_dir / "result.json").read_text())
        final = json.loads((work_dir / "validation.stdout.json").read_text())
        self.assertTrue(final["ok"])
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["data_csv"], "data.csv")
        self.assertIn("failed validation", result["summary"])

    def test_jpeg_without_any_decoder_still_emits_failure_artifacts(self):
        input_dir, work_dir, output_dir = self.dirs("jpeg-no-decoder")
        # JPEG signature plus invalid payload is sufficient to exercise the no-backend path.
        (input_dir / "curve.jpg").write_bytes(b"\xff\xd8\xff\xe0not-a-decodable-jpeg")
        (input_dir / "meta.json").write_text(json.dumps(metadata()), encoding="utf-8")
        (input_dir / "case.json").write_text(json.dumps({
            "case_id": "jpeg-failure-004",
            "image": "curve.jpg",
            "metadata_file": "meta.json",
            "output_contract": ["case_id", "status", "result", "changes"],
        }), encoding="utf-8")
        proc = run_probe(input_dir, work_dir, output_dir, {"PATH": ""})
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assert_artifacts(output_dir)
        result = json.loads((output_dir / "result.json").read_text())
        self.assertEqual(result["case_id"], "jpeg-failure-004")
        self.assertEqual(result["status"], "failed")
        self.assertEqual((output_dir / "data.csv").read_text(), "series,x,y\n")
        self.assertIn("could not be decoded", " ".join(result["warnings"]))

    def test_top_level_self_test(self):
        env = os.environ.copy()
        env["CURVE_DIGITIZER_FORCE_STDLIB"] = "1"
        proc = subprocess.run([sys.executable, "-S", str(PROBE), "self-test"], text=True, capture_output=True, env=env)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        report = json.loads(proc.stdout)
        self.assertTrue(report["ok"])
        self.assertEqual(report["case_id"], "runtime-self-test-001")


if __name__ == "__main__":
    unittest.main(verbosity=2)
