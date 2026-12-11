#!/usr/bin/env python3
"""Adversarial contract tests for validate_result.py; all cases are synthetic."""

from __future__ import annotations

import copy
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VALIDATOR = ROOT / "scripts" / "validate_result.py"


def base_result() -> dict:
    return {
        "case_id": "ADV-SYNTH-01",
        "result": {
            "plan_assessments": [{
                "plan_id": "P1",
                "version": "v1",
                "decision": "conditionally_feasible",
                "hard_failures": [],
                "unresolved_hard_checks": ["SAFE-1"],
                "requirement_matrix": [{
                    "check_id": "SAFE-1",
                    "area": "ethics_and_safety",
                    "class": "hard",
                    "requirement": "Synthetic containment prerequisite",
                    "state": "unknown",
                    "plan_locator": "synthetic plan step 2",
                    "requirement_evidence_ids": ["EV-1"],
                    "plan_evidence_ids": ["EV-1"],
                    "quantitative_gate_id": "G1",
                    "predecessor_ids": ["N1"],
                    "consequence": "blocks N2",
                    "smallest_permitted_correction": None,
                    "expert_confirmation_gate_id": "X1"
                }],
                "seven_area_review": {
                    "hypothesis_and_variables": [],
                    "controls_and_readouts": [],
                    "equipment_materials_and_samples": [],
                    "time_booking_labor_and_cost": [],
                    "parameter_ranges_and_domains": [],
                    "risks_exceptions_and_fallbacks": [],
                    "ethics_and_safety": []
                },
                "dependency_graph": {
                    "nodes": [
                        {"node_id": "N1", "predecessor_ids": [], "evidence_ids": ["EV-1"]},
                        {"node_id": "N2", "predecessor_ids": ["N1"], "evidence_ids": ["EV-1"]}
                    ],
                    "critical_path_node_ids": ["N1", "N2"]
                },
                "quantitative_gate_register": [{
                    "gate_id": "G1", "check_id": "SAFE-1", "class": "hard",
                    "expression": "exposure < limit", "left_value": "unknown",
                    "operator": "<", "threshold": "1", "unit": "synthetic-unit",
                    "margin": "unknown", "state": "unresolved", "evidence_ids": ["EV-1"]
                }],
                "confirmation_gates": [{
                    "gate_id": "X1", "question": "Is containment certified for the synthetic step?",
                    "why_unresolved": "certificate absent", "confirming_role": "synthetic safety officer",
                    "required_artifact": "certificate", "due_before": "N2", "state": "unresolved",
                    "if_negative": "plan infeasible", "if_unresolved": "N2 blocked", "evidence_ids": ["EV-1"]
                }],
                "recovery_plans": [{
                    "recovery_id": "R1", "trigger": "synthetic validation fails",
                    "detection": "metric below threshold", "immediate_action": "stop",
                    "fallback": None, "estimand_and_controls_preserved": None,
                    "source_authorization_evidence_ids": [], "changed_step_ids": [],
                    "new_or_changed_gate_ids": [], "revalidation_threshold": None,
                    "reentry_criterion": "do not re-enter", "classification": "forbidden",
                    "evidence_ids": ["EV-1"]
                }]
            }],
            "recommended_plan": {"plan_id": "P1", "version": "v1"}
        },
        "evidence": [{
            "evidence_id": "EV-1", "locator": "synthetic line 1",
            "quote_or_value": "synthetic value"
        }],
        "status": "partial",
        "uncertainties": []
    }


def run_validator(data: dict) -> tuple[int, dict]:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "result.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        proc = subprocess.run(
            ["python3", str(VALIDATOR), "--result", str(path)],
            text=True, capture_output=True, check=False
        )
        return proc.returncode, json.loads(proc.stdout)


class ValidatorAdversarialTests(unittest.TestCase):
    def test_valid_conditional_packet(self) -> None:
        code, report = run_validator(base_result())
        self.assertEqual(code, 0, report)

    def test_feasible_cannot_have_unresolved_safety_or_expert_gate(self) -> None:
        data = base_result()
        plan = data["result"]["plan_assessments"][0]
        plan["decision"] = "feasible"
        plan["unresolved_hard_checks"] = []
        code, report = run_validator(data)
        self.assertNotEqual(code, 0)
        self.assertTrue(any("feasible but has" in item for item in report["errors"]))

    def test_dependency_cycle_is_rejected(self) -> None:
        data = base_result()
        nodes = data["result"]["plan_assessments"][0]["dependency_graph"]["nodes"]
        nodes[0]["predecessor_ids"] = ["N2"]
        code, report = run_validator(data)
        self.assertNotEqual(code, 0)
        self.assertTrue(any("dependency cycle" in item for item in report["errors"]))

    def test_ready_recovery_requires_evidence_and_recomputation(self) -> None:
        data = base_result()
        recovery = data["result"]["plan_assessments"][0]["recovery_plans"][0]
        recovery["classification"] = "ready"
        recovery["fallback"] = "synthetic alternate"
        recovery["estimand_and_controls_preserved"] = True
        code, report = run_validator(data)
        self.assertNotEqual(code, 0)
        self.assertTrue(any("source_authorization_evidence_ids" in item or "new_or_changed_gate_ids" in item for item in report["errors"]))

    def test_quantitative_gate_needs_exact_margin(self) -> None:
        data = base_result()
        del data["result"]["plan_assessments"][0]["quantitative_gate_register"][0]["margin"]
        code, report = run_validator(data)
        self.assertNotEqual(code, 0)
        self.assertTrue(any(".margin must be non-empty" in item for item in report["errors"]))


if __name__ == "__main__":
    unittest.main()
