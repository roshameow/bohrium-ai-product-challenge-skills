#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""steps.py -- executable re-check steps, the next-round experiment set, and the
honest cannot-determine list.

An action only counts as a re-check step if a second person can execute it
without asking a question.  The enforcement is structural, not stylistic: every
step carries

    target      which file/sheet/rows/column (or which group key) to open
    how         the command or the concrete manual lookup
    accept      the numeric or categorical criterion that decides pass/fail
    on_fail     what the failing outcome would mean
    minutes     a bounded time estimate

`references/recheck-playbook.md` documents which template produces which step, so
the wording is not a free-form opinion.  Steps that cannot name a target are not
emitted; the reason is recorded instead (see `skipped_templates`).
"""

from __future__ import annotations

import metrics as M

PLAYBOOK = {
    "C-source": "re-check the delivered value against the raw acquisition export for the same run",
    "C-metadata": "pull the acquisition metadata (operator, session, instrument, tare, calibration) for the flagged group",
    "C-control": "run the discriminating measurement that separates the top-ranked cause from its rivals",
    "C-replicate": "add replicates so a level difference can be separated from run noise",
    "C-declare": "record the missing declaration (units, bounds, full scale, protocol version) so the judgement can be reproduced",
    "C-export": "re-export the unreadable or truncated source in a readable form",
    "C-order": "restore the acquisition order before any drift claim is made",
}


def _row_span(pointer):
    rows = (pointer or {}).get("rows")
    if isinstance(rows, list) and len(rows) == 2:
        return "%s-%s" % (rows[0], rows[1]) if rows[0] != rows[1] else str(rows[0])
    return "all rows"


def _loc(pointer):
    if not pointer:
        return "the delivered table"
    parts = [str(pointer.get("file"))]
    if pointer.get("sheet"):
        parts.append("sheet %r" % pointer["sheet"])
    parts.append("rows %s" % _row_span(pointer))
    if pointer.get("column"):
        parts.append("column %r" % pointer["column"])
    return " ".join(parts)


def build_recheck_steps(anomalies, hypotheses, inventory, cfg, tables_by_name, max_steps=14):
    steps, skipped = [], []
    # a step about a missing declaration still has to point somewhere: the case's
    # own table (or the case descriptor) is the target of that declaration
    fallback_pointers = []
    for name in sorted(tables_by_name):
        t = tables_by_name[name]
        if t.n_rows:
            fallback_pointers.append(t.pointer(row_span=(0, max(0, t.n_rows - 1))))
            break
    if not fallback_pointers:
        fallback_pointers = [{"file": "case.json", "rows": [1, 1],
                              "column": "case metadata / declaration"}]
    majors = [a for a in anomalies
              if a["severity"] in ("critical", "major") and a["rule_id"] not in ("R13",)]
    per_major_min = cfg["recheck"]["min_steps_per_major"]

    def emit(template, action, target_pointers, accept, on_fail, minutes, hyps, how=None):
        steps.append({
            "id": "C%02d" % (len(steps) + 1),
            "template": template,
            "template_doc": "references/recheck-playbook.md#" + template,
            "action": action,
            "target": {
                "pointers": [p for p in target_pointers if p],
                "fields": sorted({p.get("column") for p in target_pointers
                                  if p and p.get("column")}),
            },
            "how": how or {
                "command": "python3 -c \"import csv;[print(r) for r in csv.reader(open(%r))]\""
                           % (target_pointers[0].get("file") if target_pointers and target_pointers[0]
                              else "<file>"),
                "manual": "open the named file/sheet at the named rows and read the named column",
            },
            "accept_criterion": accept,
            "on_fail": on_fail,
            "est_minutes": minutes,
            "linked_hypotheses": hyps,
        })

    seen_cluster = set()
    for a in majors:
        ptr = (a.get("object") or {}).get("pointer") or {}
        cluster = a.get("cluster") or (ptr.get("file") or "run")
        if not ptr.get("file"):
            skipped.append({"anomaly_id": a["id"], "template": "C-source",
                            "reason": "no file pointer available"})
            continue
        if ("C-source", cluster) in seen_cluster:
            # the same file+family is already covered by an earlier step: cite it
            skipped.append({"anomaly_id": a["id"], "template": "C-source",
                            "reason": "same object family as an existing step; the earlier step "
                                      "already cites this file and row range"})
            continue
        seen_cluster.add(("C-source", cluster))
        emit("C-source",
             "Re-read %s for %s (%s) and compare it with the raw instrument/acquisition export of the same run."
             % (_loc(ptr), a["title"], a["rule_id"]),
             [ptr],
             "Delivered value equals the raw export for the same run within ±1 unit in the last "
             "recorded digit (%s)." % (("resolution: %s decimals" % ptr.get("decimals"))
                                       if ptr.get("decimals") is not None else "recorded precision"),
             "A mismatch means the delivered table is not the acquisition record (pipeline/export "
             "cause H06); re-derive the table before interpreting anything else.",
             cfg["recheck"]["est_minutes_default"],
             [h["id"] for h in hypotheses[:3]],
             how={"command": "diff the delivered rows against the raw export rows for this run",
                  "manual": "open %s and the raw export side by side" % _loc(ptr)})
        gk = (a.get("object") or {}).get("group_keys") or {}
        if gk and ("C-metadata", cluster) not in seen_cluster:
            seen_cluster.add(("C-metadata", cluster))
            emit("C-metadata",
                 "Pull the acquisition metadata for the flagged object %s: instrument, channel, "
                 "session, operator, tare/zero, calibration date."
                 % ", ".join("%s=%s" % kv for kv in sorted(gk.items())),
                 [ptr],
                 "Every flagged object has a recorded instrument+session+operator; the tare/zero "
                 "value for that run differs from the run-session median by less than the "
                 "instrument resolution.",
                 "A missing or drifting tare/zero moves the ranking towards the instrument/drift "
                 "causes (H03/H09) and weakens the specimen cause (H01).",
                 cfg["recheck"]["est_minutes_default"],
                 ["H03", "H06", "H09"])
        else:
            skipped.append({"anomaly_id": a["id"], "template": "C-metadata",
                            "reason": "no group keys (batch/sample/channel) recorded in the table"})
        if len([s for s in steps if s["template"].startswith("C-")]) >= max_steps:
            break

    for h in hypotheses[:2]:
        dm = h.get("discriminating_measurement") or {}
        if not dm.get("action"):
            continue
        emit("C-control", h["discriminating_measurement"]["action"],
             (dm.get("target_pointers") or []) + (fallback_pointers if not dm.get("target_pointers")
                                                  else []),
             dm.get("expected_if_supported") or
             "the discriminating outcome defined for %s" % h["id"],
             "If the outcome is %s the cause moves up; if it is %s it moves down."
             % (dm.get("expected_supported"), dm.get("expected_refuted")),
             cfg["recheck"]["est_minutes_control"], [h["id"]])
        if len(steps) >= max_steps:
            break

    low_rep = [a for a in anomalies if a["rule_id"] == "R13"]
    if low_rep:
        emit("C-replicate",
             "Add at least %d independent replicates for each level named in %s."
             % (cfg["anomaly"]["min_replicates"], low_rep[0]["title"]),
             [((low_rep[0].get("object") or {}).get("pointer") or {})],
             "Each level has n >= %d, so a within-level sd exists and the level gap can be "
             "compared with it." % cfg["anomaly"]["min_replicates"],
             "Without replicates the level comparison stays descriptive only.",
             cfg["recheck"]["est_minutes_control"], ["H10", "H01"])

    for gap_kind, why in [
        ("declared_range", "the channel full scale is not declared, so a ceiling cannot be "
                           "confirmed as clipping"),
        ("declared_bounds", "physical bounds are not declared, so out-of-range values cannot be "
                            "separated from a documentation fault"),
    ]:
        if not inventory["evidence"].get(gap_kind):
            target = (anomalies[0].get("object") or {}).get("pointer") if anomalies else None
            emit("C-declare",
                 "Record %s in the case metadata (%s)." % (reason_for(gap_kind), why),
                 [target] + fallback_pointers,
                 "The declaration is present in the case file or the instrument datasheet.",
                 "Until then every statement that depends on it stays in the cannot-determine list.",
                 cfg["recheck"]["est_minutes_default"], ["H05", "H07"])
            break

    for f in inventory.get("unreadable_files", [])[:2]:
        emit("C-export",
             "Re-export %s as UTF-8 CSV/TSV (it could not be read: %s)."
             % (f.get("file"), f.get("reason")),
             [{"file": f.get("file"), "rows": [1, 1]}],
             "The re-exported file parses with the same reader and yields a header plus rows.",
             "Its content stays unknown and uninterpreted until then.",
             cfg["recheck"]["est_minutes_default"], ["H06"])
        break

    return steps, skipped


def reason_for(gap_kind):
    return "the declared full scale / range" if gap_kind == "declared_range" \
        else "the declared physical bounds"


def build_next_experiments(anomalies, hypotheses, inventory, cfg):
    """One experiment per evidence gap that would move the ranking."""
    exps = []
    rules = {a["rule_id"] for a in anomalies}
    hyds = [h["id"] for h in hypotheses]

    def add(change, rationale, variables, controls, n, expected, accept, cost_minutes, risk, hyps):
        exps.append({
            "id": "E%02d" % (len(exps) + 1),
            "change": change,
            "rationale": rationale,
            "variables": variables,
            "controls": controls,
            "n": n,
            "expected_outcome_discriminates": expected,
            "accept_criterion": accept,
            "cost": {"minutes": cost_minutes},
            "risk": risk,
            "linked_hypotheses": hyps,
        })

    if "R09" in rules or "R12" in rules or "R10" in rules:
        add("Repeat the flagged objects together with two unflagged cohort members, same "
            "instrument/channel/operator, within one session",
            "Separates object-to-object differences from run/session effects (H01 vs H02/H03).",
            {"independent": ["object (flagged vs cohort member)", "mounting (first vs re-mount)"],
             "dependent": "the extracted feature(s) named in the R09/R12 findings",
             "controlled": ["instrument", "channel", "operator", "session", "protocol version"]},
            ["one certified reference standard per session", "one unmeasured-object blank"],
            "3 per object (2 flagged + 2 cohort members = 12 runs, or fewer if the flagging is "
            "shared by batch)",
            "reproducibility of the deviation under identical conditions",
            "The flagged deviation reproduces within the cohort band width; otherwise the cause "
            "list must be re-opened.",
            cfg["recheck"]["est_minutes_control"] * 2,
            "Re-mounting changes the zero; log the tare each time or the two runs cannot be compared.",
            [h for h in ("H01", "H02", "H03") if h in hyds] or ["H01"])

    if "R06" in rules:
        add("Re-run one saturated sweep at a reduced load/range or lower gain so the response "
            "stays below the recorded ceiling",
            "Tells a physical arrest (plateau survives) from acquisition clipping (plateau "
            "disappears) -- H05.",
            {"independent": ["full scale / gain (as delivered vs reduced)"],
             "dependent": "shape above the ceiling and the position of the knee",
             "controlled": ["specimen", "rate", "environment", "operator"]},
            ["the same sweep at the delivered range, repeated"],
            "2-3 sweeps",
            "shape with and without the ceiling",
            "The knee coordinate agrees within the sampling interval and no flat top remains.",
            cfg["recheck"]["est_minutes_control"],
            "Reducing range also lowers resolution, which can shift the apparent knee.",
            ["H05", "H12"])

    if "R04" in rules or "R14" in rules:
        add("Recompute the ratio between the two sources per entity and compare with a certified "
            "standard measured under both unit conventions",
            "Confirms or removes the unit/gain cause (H04) instead of assuming it.",
            {"independent": ["unit convention or gain setting"],
             "dependent": "reported value per entity",
             "controlled": ["sample split", "operator", "day"]},
            ["certified reference material", "blank preparation"],
            ">=3 entities with one sample split in two",
            "constant factor vs scattered ratio",
            "Ratio constant to within the reported digits across entities == unit error; "
            "otherwise it is physical.",
            cfg["recheck"]["est_minutes_control"],
            "Both sources may carry the same wrong factor; a certified standard is required.",
            ["H04", "H07"])

    if "R02" in rules or "R05" in rules or "R15" in rules:
        add("Re-export both the delivered table and the raw acquisition file with timestamps and "
            "full precision, then diff row by row",
            "Distinguishes export/pipeline artefacts from measurement behaviour (H06).",
            {"independent": ["export path (delivered vs raw)"],
             "dependent": "row order, row count, significant digits, values",
             "controlled": ["same run", "same instrument", "same parser version"]},
            ["a second, independent export tool if available"],
            "1 export per flagged file",
            "row-level equality",
            "Delivered rows equal the raw export row for row and digit for digit.",
            cfg["recheck"]["est_minutes_default"],
            "The raw export may itself be vendor post-processed.",
            ["H06"])

    if "R13" in rules:
        add("Increase replication to n>=3 per level for the levels compared in the flagged table",
            "Without replication no level difference can be separated from run noise (R13/H10).",
            {"independent": ["level (split/seed/batch/operator)"],
             "dependent": "the response named in the R12/R13 finding",
             "controlled": ["everything else in the protocol"]},
            ["a level whose true value is known, if one exists"],
            "3 per level minimum",
            "within-level sd vs between-level gap",
            "The level gap exceeds 3x the new within-level sd to stay anomalous.",
            cfg["recheck"]["est_minutes_control"],
            "Tripling runs costs instrument time; batch the replicates in one session to avoid "
            "re-introducing session effects.",
            ["H10", "H01"])

    if "drift" in " ".join(h["family"] for h in hypotheses):
        add("Bracket every future session with a control specimen measured at the start and at "
            "the end, and log temperature/humidity with the run",
            "Turns an unfalsifiable drift suspicion into a bounded measurement (H03/H09).",
            {"independent": ["time within session (start vs end)", "environment"],
             "dependent": "control-specimen reading",
             "controlled": ["instrument", "operator"]},
            ["the control specimen itself, kept with the samples"],
            "1 control per session, 2 sessions minimum",
            "control reading vs session time",
            "Control reading varies less than the flagging threshold across the session.",
            cfg["recheck"]["est_minutes_default"],
            "Adding a control run changes the session duration, which can itself introduce drift.",
            [h for h in ("H03", "H09") if h in hyds] or ["H03"])

    if not exps:
        add("Repeat the delivered experiment with the flagged object and one cohort member, "
            "same conditions",
            "No anomaly survived the rules; reproducibility is the only remaining check.",
            {"independent": ["repeat (run 1 vs run 2)"], "dependent": "the main response",
             "controlled": ["all conditions"]},
            ["cohort member"], "2 runs",
            "run-to-run reproducibility",
            "Run-to-run difference stays inside the reported resolution.",
            cfg["recheck"]["est_minutes_control"],
            "A single repeat cannot separate object from session effects.",
            ["H01"])
    return exps[:5]


def build_cannot_determine(anomalies, hypotheses, inventory, tables, roles_by_name, cfg):
    """Questions the present evidence cannot answer, with what would answer them."""
    items = []

    def add(question, why, missing, resolution, cost, answered=False):
        items.append({"question": question, "why_not_determinable": why,
                      "missing_evidence": missing,
                      "resolution_measurement": resolution,
                      "minimal_cost_minutes": cost,
                      "answerable_from_this_run": answered})

    for f in inventory.get("unreadable_files", []):
        add("What do the readings in %s say?" % f.get("file"),
            "The file could not be parsed (%s), so any trend or anomaly statement about it would "
            "be invented." % f.get("reason"),
            "readable content of %s" % f.get("file"),
            "Export the same data as UTF-8 CSV with a header row, then re-run the Skill.",
            cfg["recheck"]["est_minutes_default"])

    ev = inventory["evidence"]
    if not ev.get("device_log"):
        add("Did the measurement system drift over the run series?",
            "No device/instrument log or ordering metadata was supplied, so drift cannot be "
            "separated from sample behaviour in the present data.",
            "instrument channel, session, tare/zero and calibration records for the flagged runs",
            "Bracket the next session with a control specimen measured before and after the runs "
            "and log temperature with each run.",
            cfg["recheck"]["est_minutes_control"])
    if not ev.get("batch_labels"):
        add("Is the deviation a batch/lot property rather than a per-object property?",
            "The delivered tables carry no batch/lot key, so the flagged rows cannot be bound to "
            "a material batch.",
            "batch or lot identifier per row (or the preparation record)",
            "Annotate the affected rows with their batch id from the preparation sheet, then "
            "re-group the findings.",
            cfg["recheck"]["est_minutes_default"])
    if not ev.get("declared_range"):
        add("Is the flat top of the flagged sweep instrument clipping?",
            "No declared full scale / range is available, so a ceiling cannot be compared with "
            "the instrument limit.",
            "instrument full scale, gain and load-cell rating for the channel",
            "Read the range out of the instrument configuration or datasheet and compare it with "
            "the observed ceiling.",
            cfg["recheck"]["est_minutes_default"])
    if not ev.get("units_declared"):
        add("What is the unit of every response column?",
            "At least one response column carries no unit in the header or the case text, so its "
            "magnitude cannot be compared with any physical bound or with literature values.",
            "unit declarations for the response columns",
            "Add units to the header or the case data dictionary and re-run.",
            15)
    if not ev.get("time_order"):
        add("Is the row order the acquisition order?",
            "No timestamp or sequence column exists, so drift-in-time arguments cannot be made "
            "from the delivered table alone.",
            "acquisition timestamps or an explicit run sequence",
            "Attach the acquisition timestamps from the instrument log.",
            cfg["recheck"]["est_minutes_default"])

    for a in anomalies:
        if a["rule_id"] == "R13":
            label = (a.get("observed") or {}).get("response") or a["title"][:60]
            add("Is there a real difference between the compared conditions of %s?" % label,
                "%s replicate(s) per measured cell provide no within-cell dispersion, so the gap "
                "cannot be compared with noise."
                % (a.get("observed") or {}).get("replicates_per_cell", 1),
                "at least %d independent replicates per level" % cfg["anomaly"]["min_replicates"],
                "Repeat each level %d times and recompute the level gap against the new sd."
                % cfg["anomaly"]["min_replicates"],
                cfg["recheck"]["est_minutes_control"])
            break

    if not anomalies:
        add("Is the supplied data free of anomalies?",
            "No published rule fired, which means no anomaly exceeded the declared thresholds; "
            "it does not prove the experiment was correct.",
            "an independent replicate or control measurement",
            "Repeat one condition and compare; the absence of a detected anomaly is not evidence "
            "of normality.",
            cfg["recheck"]["est_minutes_control"])

    seen = set()
    unique = []
    for it in items:
        if it["question"] in seen:
            continue
        seen.add(it["question"])
        unique.append(it)
    return unique


def build_plan(inventory, trends, anomalies, hypotheses, cfg):
    """The 实验方案 block: hypotheses, variables, controls, steps, parameters, resources, criteria."""
    responses = []
    for t in trends:
        if not isinstance(t, dict) or "response" not in t:
            continue
        responses.append({"response": t["response"], "unit": t.get("unit"),
                          "scope": t.get("scope"),
                          "direction": t.get("direction"),
                          "change": t.get("change_text"),
                          "interval": t.get("interval_text"),
                          "level_dimension": (t.get("interval") or {}).get("level_dimension")})
    variables = {
        "independent": sorted({(t.get("interval") or {}).get("level_dimension")
                              for t in trends
                              if (t.get("interval") or {}).get("level_dimension")}) or
                       (["x axis of the supplied sweeps"] if inventory["evidence"].get("axes") else []),
        "dependent": sorted({t["response"] for t in trends if isinstance(t, dict)}) or
                      inventory.get("response_names", []),
        "controlled": [k for k, v in inventory["evidence"].items() if v and k in
                       ("device_log", "batch_labels", "operator_or_protocol_log")],
        "grouping_keys": inventory.get("group_keys", []),
    }
    plan = {
        "research_question": inventory.get("question") or
                             "Which of the supplied experiment outputs show a real trend or a real "
                             "anomaly, what could cause it, and what must be re-checked next?",
        "testable_hypotheses": [
            {"id": h["id"], "hypothesis": h["statement"],
             "test": h["discriminating_measurement"]["action"],
             "falsified_if": h["discriminating_measurement"]["expected_if_refuted"]}
            for h in hypotheses
        ],
        "variables": variables,
        "controls": [
            "cohort members measured in the same session (object effect vs session effect)",
            "a control/reference specimen measured at the start and end of the series (drift)",
            "the same flagged sweep re-measured after re-mounting (fixture effect)",
        ],
        "steps": [
            "1. Re-read the delivered rows cited by each finding against the raw export.",
            "2. Recompute each reported statistic from those rows with the published thresholds.",
            "3. Run the discriminating measurement for the top two causes.",
            "4. Update the ranking and the cannot-determine list with the new measurement.",
        ],
        "parameters": {
            "published_thresholds": "config/thresholds.json",
            "significant_figures": cfg["digits"]["significant_figures"],
            "replicate_minimum": cfg["anomaly"]["min_replicates"],
            "smoothing_window_rule": "max(%d, min(%d, n//%d*2+1)) odd"
                                     % (cfg["trend"]["smooth_window_min"],
                                        cfg["trend"]["smooth_window_max"],
                                        cfg["trend"]["smooth_window_divisor"]),
        },
        "resources": {
            "readers": ["stdlib CSV/TSV", "xlsx via zip+XML", "MATLAB level-5 numeric arrays",
                        "JSON records/columns"],
            "runtime": "Python 3.9+ standard library only, offline, deterministic",
            "cost_estimate_minutes": sum(e["cost"]["minutes"] for e in
                                         (inventory.get("experiments") or [])) or
                                     cfg["recheck"]["est_minutes_control"],
        },
        "acceptance_criteria": [
            "every finding cites file/sheet/rows/column and reproduces from those rows",
            "no trend statement without the interval, the fit and the unit",
            "no cause without an explicit discriminating measurement",
            "unanswered questions stay in cannot_determine instead of being guessed",
        ],
        "responses_analysed": responses,
    }
    return plan


def build_risks_and_confirmations(inventory, anomalies, cfg):
    risks = []
    if not inventory["evidence"].get("device_log"):
        risks.append({"risk": "attributing a drift artefact to the sample",
                      "why": "no instrument/session/tare record was supplied",
                      "mitigation": "bracket the next session with a control specimen and log tare"})
    if not inventory["evidence"].get("batch_labels"):
        risks.append({"risk": "binding an anomaly to the wrong batch",
                      "why": "no batch/lot column exists in the delivered tables",
                      "mitigation": "annotate rows from the preparation record before re-grouping"})
    if not inventory["evidence"].get("declared_range"):
        risks.append({"risk": "reading a censored plateau as a physical arrest",
                      "why": "channel full scale is not declared",
                      "mitigation": "obtain the range/gain declaration or re-run at reduced range"})
    if not inventory["evidence"].get("units_declared"):
        risks.append({"risk": "comparing values across incompatible units",
                      "why": "at least one response column has no unit",
                      "mitigation": "declare units in the data dictionary and re-run"})
    for a in anomalies:
        if a["rule_id"] in ("R09", "R12"):
            risks.append({"risk": "treating a correlated run-order effect as causation",
                          "why": "%s is an outlier against the cohort, which is an association"
                                 % a["id"],
                          "mitigation": "run the paired re-measurement named in the recheck steps"})
            break
    risks.append({"risk": "pseudo-replication: treating repeated readings of one object as "
                          "independent replicates",
                  "why": "increases apparent n and shrinks the stated uncertainty",
                  "mitigation": "count independent objects, not rows, when judging dispersion"})
    confirmations = []
    for it in [
        ("safety", "Any re-run that raises load, temperature, pressure or voltage above the "
                   "delivered range needs the lab safety owner's approval before execution."),
        ("equipment", "The instrument range/gain and load-cell rating must be confirmed by the "
                      "equipment owner before a saturation claim is used."),
        ("ethics", "If the 12/197-object set includes human or animal material, re-measurement "
                   "needs the existing ethics approval number and consent scope on record."),
        ("expert", "Interpreting the flagged mechanism (yield/damage/phase change) requires a "
                   "domain expert; this Skill only ranks candidates and names the discriminating "
                   "measurement."),
    ]:
        confirmations.append({"type": it[0], "item": it[1],
                              "needed_before": "any action that follows this interpretation",
                              "status": "not_confirmed_by_this_run",
                              "why": "the Skill has no authority over safety/ethics approvals and "
                                     "must not present unconfirmed actions as executable"})
    return risks, confirmations
