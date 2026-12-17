#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""causes.py -- ranked, testable candidate causes for the detected anomalies.

Guiding rule: a cause is only allowed to rank high when (a) it predicts an
anomaly that was actually detected, (b) the evidence it needs is present, and
(c) there is a measurement that would separate it from its rivals.  Anything
else is listed as unresolved instead of asserted.

Scoring (published in references/cause-hypotheses.md and
config/thresholds.json#causes):

    raw = w_support * sum(severity weight of each anomaly it explains)
        - w_contradiction * sum(severity weight of each contradiction present)
        - w_missing_requirement * (number of required evidence items absent)
        + w_specificity * specificity

    plausibility = raw / max(raw)   (0..1, deterministic)

The `discriminating_measurement` of each candidate names one measurement, the
outcome that would support the cause, the outcome that would refute it, and the
confound that would make the result uninterpretable.
"""

from __future__ import annotations

import metrics as M

SEVERITY_WEIGHT = {"critical": 1.0, "major": 0.7, "minor": 0.4, "mild": 0.4,
                   "informational": 0.2, "info": 0.2}

HYPOTHESES = [
    {
        "id": "H01", "context": 'physical', "family": "specimen",
        "statement": "Genuine specimen-to-specimen (or sample-to-sample) variability: "
                     "the flagged object really behaves differently from its peers.",
        "explains": ["R09", "R10", "R12"],
        "requires": [],
        "specificity": 0.5,
        "discriminator": ("Re-measure the flagged object a second time together with one "
                          "unflagged cohort member, on the same instrument, channel and "
                          "operator, within the same session. If the gap reproduces, the "
                          "object differs; if the gap collapses into the cohort band, the "
                          "first run was the outlier."),
        "expected_supported": "The second measurement of the flagged object repeats the "
                              "same offset from the cohort band.",
        "expected_refuted": "The second measurement lands inside the cohort band.",
        "confound": "The second run changes channel, operator or session at the same time, "
                    "so an instrument effect and a specimen effect stay confounded.",
    },
    {
        "id": "H02", "context": 'physical', "family": "fixture/mechanics",
        "statement": "Mounting, gripping or alignment fault: the specimen is fine but the "
                     "load path (grip slip, seating, off-axis loading, contact) differs.",
        "explains": ["R09", "R10", "R11", "R05"],
        "requires": ["physical_table"],
        "specificity": 0.8,
        "discriminator": ("Take the flagged specimen off the fixture, re-mount it, and run "
                          "the same sweep. Compare the early-slope (first 30% of the range) "
                          "and the residual offset, which are the features a mounting fault "
                          "moves most; a material difference reproduces, a mounting fault does not."),
        "expected_supported": "The early-slope or offset changes between the two mountings "
                              "of the same specimen while the late-range behaviour stays similar.",
        "expected_refuted": "Both mountings give the same early slope and offset.",
        "confound": "Re-mounting also re-zeroes the instrument: log the tare value each time.",
    },
    {
        "id": "H03", "context": 'physical', "family": "instrument",
        "statement": "Instrument drift or calibration offset: the channel zero/gain moved "
                     "between runs, so part of the deviation is measurement system, not sample.",
        "explains": ["R09", "R12", "R11", "R08"],
        "requires": ["device_log"],
        "specificity": 0.75,
        "discriminator": ("Measure a certified reference standard (or a control specimen kept "
                          "out of the experiment) at the start and at the end of the run series, "
                          "and plot the flagged objects against acquisition order. Drift gives a "
                          "monotone trend in the reference across the series; a specimen effect "
                          "does not move the reference."),
        "expected_supported": "The reference standard moves monotonically across the run order "
                              "by a magnitude comparable to the flagged deviation.",
        "expected_refuted": "The reference standard is stable across the whole series.",
        "confound": "No reference measurement exists for the earlier series, so the drift can "
                    "only be bounded, never reconstructed.",
    },
    {
        "id": "H04", "context": None, "family": "unit/gain",
        "statement": "Unit or channel-gain error in the export: a factor of 10/100/1000 (or a "
                     "g/L vs mg/mL switch) was applied to one source but not the other.",
        "explains": ["R04", "R14"],
        "requires": [],
        "specificity": 0.95,
        "discriminator": ("Recompute the ratio between the two sources per entity and check "
                          "whether it clusters on a single round factor. A unit error gives a "
                          "constant factor across every entity; a real physical difference gives "
                          "a scattered ratio."),
        "expected_supported": "The ratio is the same round factor for every entity (within the "
                              "reported digits).",
        "expected_refuted": "The ratio varies entity to entity in the same way the measurement does.",
        "confound": "Both sources may have applied the same wrong factor, which no internal "
                    "comparison can detect.",
    },
    {
        "id": "H05", "context": 'physical', "family": "instrument/saturation",
        "statement": "Sensor or acquisition saturation (clipping): the readings stopped moving "
                     "because the recorded channel hit its full scale.",
        "explains": ["R06"],
        "requires": ["declared_range"],
        "specificity": 0.9,
        "discriminator": ("Compare the repeated ceiling with the declared full-scale/range of the "
                          "channel and of the load cell. If ceiling == full scale the top of the "
                          "curve is censored; then re-run one flagged sweep at a reduced load, "
                          "rate or gain so the response stays below the ceiling."),
        "expected_supported": "The ceiling equals the declared full scale and the reduced-range "
                              "re-run shows the same shape without a flat top.",
        "expected_refuted": "The flat top survives at a lower range, so it is a physical arrest.",
        "confound": "Changing the range also changes resolution and noise, which changes the "
                    "apparent plateau width.",
    },
    {
        "id": "H06", "context": None, "family": "pipeline",
        "statement": "Export/processing artefact: row order, rounding, duplicated records or a "
                     "re-sorted axis changed the table relative to the acquisition.",
        "explains": ["R02", "R05", "R15", "R11", "R01"],
        "requires": [],
        "specificity": 0.85,
        "discriminator": ("Diff the delivered table against the raw acquisition export for the "
                          "same rows: same time order, same number of significant digits, no "
                          "repeated block. Any difference in order or precision is the artefact."),
        "expected_supported": "The raw export has a different row order, precision or row count "
                              "than the delivered table.",
        "expected_refuted": "The raw export matches the delivered table row for row.",
        "confound": "The raw export may itself have been post-processed by the instrument vendor "
                    "software, so it is only second-best evidence.",
    },
    {
        "id": "H07", "context": 'physical', "family": "material/batch",
        "statement": "Batch or lot difference in the material (different supplier lot, aging, "
                     "storage, composition), not a per-specimen fault.",
        "explains": ["R12", "R09", "R07"],
        "requires": ["batch_labels"],
        "specificity": 0.8,
        "discriminator": ("Group the flagged objects by the recorded batch/lot and test whether "
                          "the deviation is explained by batch membership rather than by object "
                          "identity; then measure one fresh specimen from each implicated batch "
                          "on the same day and instrument."),
        "expected_supported": "All flagged objects share a batch that no unflagged object belongs to, "
                              "and a fresh specimen of that batch reproduces the deviation.",
        "expected_refuted": "Flagged objects are spread over batches, or a fresh specimen of the "
                            "implicated batch behaves like the cohort.",
        "confound": "Batch is often confounded with acquisition day, so time and material cannot "
                    "be separated without a cross-over run.",
    },
    {
        "id": "H08", "context": "physical", "family": "operator/protocol",
        "statement": "Operator, protocol or setup deviation: the run procedure (rate, holding "
                     "time, sample preparation) differed for the flagged group.",
        "explains": ["R12", "R09", "R10"],
        "requires": ["operator_or_protocol_log"],
        "specificity": 0.75,
        "discriminator": ("Cross-tabulate the flagged group against operator / protocol version "
                          "from the run log, then have a second operator repeat two flagged and "
                          "two unflagged runs following the written protocol."),
        "expected_supported": "Flags align with one operator or one protocol revision, and the "
                              "second operator's repeats land in the cohort band.",
        "expected_refuted": "Flags appear under every operator and protocol revision.",
        "confound": "Protocol revisions are usually not timestamps in the data, so alignment may "
                    "be inferred from acquisition order instead of confirmed.",
    },
    {
        "id": "H09", "context": 'physical', "family": "environment",
        "statement": "Environmental drift (temperature, humidity, power, ambient vibration) over "
                     "the session.",
        "explains": ["R09", "R12", "R11", "R03"],
        "requires": ["environmental_log"],
        "specificity": 0.7,
        "discriminator": ("Regress the residual of each flagged object against the logged "
                          "temperature/humidity at its acquisition time; then repeat the flagged "
                          "runs inside a controlled window and compare the residual spread."),
        "expected_supported": "Residuals track the logged environmental variable, and controlled-window "
                              "repeats shrink the spread.",
        "expected_refuted": "Residuals are uncorrelated with the logged environment.",
        "confound": "An unlogged environmental variable (mains supply, vibration) can produce the "
                    "same signature.",
    },
    {
        "id": "H10", "context": 'computational', "family": "computational config",
        "statement": "Analysis/estimator configuration effect: seed, split construction, "
                     "preprocessing fit on the full data, class imbalance or metric mismatch "
                     "changed the reported score rather than the model.",
        "explains": ["R12", "R14", "R09", "R03"],
        "requires": ["computational_table"],
        "specificity": 0.85,
        "discriminator": ("Re-run the same estimator/split with a fixed seed and a preprocessing "
                          "step fitted inside each training fold (pipeline), and report the "
                          "per-fold score with its spread. A configuration artefact moves the "
                          "score; a real estimator difference survives the fix."),
        "expected_supported": "The gap between the compared configurations changes or disappears "
                              "once preprocessing is fold-local and seeds are fixed.",
        "expected_refuted": "The gap and its sign stay the same after the fix.",
        "confound": "With few folds the score spread is large, so a surviving gap may still be "
                    "within seed noise.",
    },
    {
        "id": "H11", "context": 'physical', "family": "sampling",
        "statement": "Sampling/resolution artefact: the sampling interval is too coarse (or the "
                     "engineered range too short) to resolve the feature that looks anomalous.",
        "explains": ["R11", "R06", "R10", "R05"],
        "requires": [],
        "specificity": 0.6,
        "discriminator": ("Re-acquire one flagged and one unflagged sweep at 5-10x the sampling "
                          "rate over the same range and compare the extracted feature. A "
                          "resolution artefact changes or disappears with denser sampling."),
        "expected_supported": "The feature (spike, knee, plateau onset) changes position or "
                              "disappears with denser sampling.",
        "expected_refuted": "The same feature is reproduced at higher resolution.",
        "confound": "Denser sampling can change control-loop dynamics on servo-hydraulic rigs.",
    },
    {
        "id": "H12", "context": 'physical', "family": "physical event",
        "statement": "A real physical event (yield, damage initiation, phase change, convergence) "
                     "is responsible; the deviation is the phenomenon, not an error.",
        "explains": ["R10", "R09", "R12", "R16"],
        "requires": ["independent_channel"],
        "specificity": 0.55,
        "discriminator": ("Corroborate the event with an independent channel or instrument "
                          "(acoustic emission, second sensor, microscopy, loss vs epoch) at the "
                          "feature coordinate; then verify the feature's coordinate is the same "
                          "across the cohort within the measurement resolution."),
        "expected_supported": "An independent channel shows a matching event at the same coordinate.",
        "expected_refuted": "No independent channel shows anything at that coordinate.",
        "confound": "A single-channel event without independent corroboration is indistinguishable "
                    "from an instrument glitch at the same coordinate.",
    },
]

HYPOTHESES_BY_ID = {h["id"]: h for h in HYPOTHESES}


def _severity_weight(sev):
    return SEVERITY_WEIGHT.get(sev, 0.3)


def _pointer_of(anomaly):
    return ((anomaly.get("object") or {}).get("pointer") or {})


def rank_hypotheses(anomalies, inventory, cfg, max_candidates=None):
    """Return ranked candidates with their evidence and discriminating measurement."""
    ccfg = cfg["causes"]
    max_candidates = max_candidates or ccfg["max_candidates"]
    # collapse: one entry per (rule, object) is already unique; group by rule for support
    active_rules = {}
    for a in anomalies:
        active_rules.setdefault(a["rule_id"], []).append(a)

    candidates = []
    for h in HYPOTHESES:
        support, contradiction = [], []
        ctx = h.get("context")
        for rule in h["explains"]:
            for a in active_rules.get(rule, []):
                # a cause only explains objects it could physically/computationally
                # affect: a configuration artefact cannot make a bending specimen soft
                if ctx and a.get("context") not in (ctx, "unknown", None):
                    continue
                support.append(a)
        # contradictions: explicit evidence present that argues against the cause
        for rule, why in h.get("contradicted_by", []):
            for a in active_rules.get(rule, []):
                contradiction.append({"anomaly_id": a["id"], "why": why})
        # data-driven contradictions
        if h["id"] == "H04" and "unit_confirmed_single" in inventory.get("facts", []):
            contradiction.append({"anomaly_id": None,
                                  "why": "every source declares the same unit, so a unit factor "
                                         "cannot explain the disagreement on its own"})
        if h["id"] == "H12" and inventory.get("saturation_equals_full_scale") is True:
            contradiction.append({"anomaly_id": None,
                                  "why": "the detected ceiling equals the declared full scale, so "
                                         "the flat top is at least partly censored and cannot be "
                                         "read as a physical arrest"})
        if h["id"] == "H05" and inventory.get("saturation_equals_full_scale") is False:
            contradiction.append({"anomaly_id": None,
                                  "why": "the detected ceiling does not equal any declared "
                                         "full-scale value, which weakens the clipping reading"})
        def requirement_met(req):
            """A context requirement is judged on the objects the cause explains."""
            if req == "computational_table":
                return any(a.get("context") == "computational" for a in support)
            if req == "physical_table":
                return any(a.get("context") == "physical" for a in support)
            return bool(inventory["evidence"].get(req, False))

        for item in (inventory.get("peer_contradictions") or {}).get(h["id"], []):
            contradiction.append({"anomaly_id": item.get("anomaly_id"),
                                  "why": item.get("why"),
                                  "kind": "peer_contrast",
                                  "severity": item.get("severity", "major")})

        missing = [r for r in h["requires"] if not requirement_met(r)]
        support_weight = sum(_severity_weight(a["severity"]) for a in support)
        contradiction_weight = sum(
            _severity_weight(c.get("severity") or
                             next((a["severity"] for a in anomalies
                                   if a["id"] == c["anomaly_id"]), "major"))
            for c in contradiction)
        # support saturates: explaining a fourth anomaly adds little information,
        # while specificity and missing required evidence keep discriminating
        support_term = min(support_weight, ccfg.get("support_cap", 2.0))
        raw = (ccfg["weight_support"] * support_term
               - ccfg["weight_contradiction"] * contradiction_weight
               - ccfg.get("weight_missing_requirement", 0.6) * len(missing)
               + ccfg["weight_specificity"] * h["specificity"])
        if not support:
            continue  # a cause with no supporting anomaly is not a candidate for this dataset
        candidates.append({
            "id": h["id"], "family": h["family"], "statement": h["statement"],
            "plausibility_raw": raw,
            "supporting_anomalies": [a["id"] for a in support],
            "supporting_clusters": sorted({a.get("cluster", "run:other") for a in support}),
            "supporting_evidence": [
                {"anomaly_id": a["id"], "rule_id": a["rule_id"], "finding": a["title"],
                 "pointer": _pointer_of(a),
                 "deviation": a.get("deviation")} for a in support[:6]],
            "contradicting_evidence": contradiction,
            "required_evidence_present": {r: requirement_met(r) for r in h["requires"]},
            "missing_requirements": missing,
            "specificity": h["specificity"],
            "score_breakdown": {
                "weight_support": ccfg["weight_support"], "support_weight": support_weight,
                "support_term_capped": support_term, "support_cap": ccfg.get("support_cap", 2.0),
                "weight_contradiction": ccfg["weight_contradiction"],
                "contradiction_weight": contradiction_weight,
                "weight_missing_requirement": ccfg.get("weight_missing_requirement", 0.5),
                "missing_requirements": len(missing),
                "weight_specificity": ccfg["weight_specificity"],
                "specificity": h["specificity"],
                "formula": "w_support*support - w_contradiction*contradiction "
                           "- w_missing_requirement*missing + w_specificity*specificity",
            },
            "discriminating_measurement": {
                "action": h["discriminator"],
                "target_pointers": [_pointer_of(a) for a in support[:3]],
                "expected_if_supported": h["expected_supported"],
                "expected_if_refuted": h["expected_refuted"],
                "confound_and_residual_ambiguity": h["confound"],
                "est_minutes": cfg["recheck"]["est_minutes_control"],
            },
            "causation_caution": "Association with the flagged rows is not causation: the "
                                 "measurement above is what separates this cause from the "
                                 "other candidates, and only that measurement moves it up or down.",
            "status": "plausible_unresolved" if (missing or contradiction) else "supported_by_present_data",
        })

    if not candidates:
        candidates.append({
            "id": "H99", "family": "unmodelled",
            "statement": "None of the published cause templates predicts the detected pattern; "
                         "the cause is unmodelled and must be identified from the raw records.",
            "plausibility_raw": 0.0, "plausibility": 0.0,
            "supporting_anomalies": [], "supporting_evidence": [],
            "contradicting_evidence": [], "missing_requirements": ["all templates"],
            "required_evidence_present": {}, "specificity": 0.0,
            "score_breakdown": {}, "discriminating_measurement": {
                "action": "Inspect the raw acquisition records for the flagged rows and describe "
                          "the deviation to a domain expert; the template set is not sufficient.",
                "target_pointers": [_pointer_of(a) for a in anomalies[:3]],
                "expected_if_supported": "n/a", "expected_if_refuted": "n/a",
                "confound_and_residual_ambiguity": "no template applies",
                "est_minutes": cfg["recheck"]["est_minutes_default"]},
            "causation_caution": "No cause is asserted.",
            "status": "unresolved",
        })

    top = max(c["plausibility_raw"] for c in candidates) or 1.0
    for c in candidates:
        c["plausibility"] = round(max(0.0, c["plausibility_raw"]) / top, 4)
    candidates.sort(key=lambda c: (-c["plausibility"], -c["specificity"], c["id"]))
    eligible = [c for c in candidates if c["plausibility"] >= cfg["causes"]["min_score"]]

    # every anomaly cluster keeps at least its best candidate, then the remaining
    # slots are filled globally: a cluster can never be left without a candidate
    clusters = sorted({cl for c in eligible for cl in c["supporting_clusters"]})
    mandatory = {}
    for cl in clusters:
        in_cluster = [c for c in eligible if cl in c["supporting_clusters"]]
        if in_cluster:
            mandatory.setdefault(in_cluster[0]["id"], in_cluster[0])
    mandatory_ids = set(mandatory)
    kept = list(mandatory.values())
    for c in eligible:
        if len(kept) >= max_candidates:
            break
        if c["id"] not in mandatory_ids:
            kept.append(c)
    if not kept:
        kept = [c for c in candidates if c["id"] == "H99"][:1] or candidates[:1]
    kept.sort(key=lambda c: (-c["plausibility"], -c["specificity"], c["id"]))
    for i, c in enumerate(kept):
        c["rank"] = i + 1
    return kept


def cluster_rankings(candidates, anomalies):
    """Rank the candidates inside each anomaly cluster (same file + same family).

    A single global ranking hides that one cause can be first for the sweep table
    and irrelevant for the score table; this view keeps attribution local.
    """
    by_cluster = {}
    for a in anomalies:
        by_cluster.setdefault(a.get("cluster", "run:other"), []).append(a["id"])
    out = []
    for cluster in sorted(by_cluster):
        ids = set(by_cluster[cluster])
        scored = []
        for c in candidates:
            hit = [a for a in c.get("supporting_anomalies", []) if a in ids]
            if not hit:
                continue
            scored.append((c["plausibility"], c["id"], hit))
        scored.sort(key=lambda t: (-t[0], t[1]))
        out.append({"cluster": cluster, "anomalies": sorted(ids),
                    "ranked_candidates": [{"id": cid, "plausibility": p,
                                           "supported_by": hit}
                                          for p, cid, hit in scored]})
    return out
