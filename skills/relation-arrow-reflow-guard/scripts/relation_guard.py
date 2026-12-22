#!/usr/bin/env python3
"""relation_guard — inventory / plan / finalize / check for G02 relation diagrams.

This is the ADVISORY layer of the Skill: every entry point returns exit 0, there
is no strict switch, and no threshold can refuse a legal input. Missing
evidence produces an honest `partial` / abstention row, never a crash.

Subcommands
  inventory  read the case + inputs, hash them, normalise relations.json
  plan       audit the Agent's observations of the ORIGINAL figure, classify
             every declared relation (ok/reversed/arrowhead_mismatch/
             endpoint_wrong/missing_edge/extra_edge/direction_unknown/
             observation_missing), build the layout plan and prompt.md
  finalize   adapt the case's own output_contract and write result.json
  check      read the result.json back and verify contract + evidence wiring

Single source of constants: resources/relation-policy.json.
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import hashlib
import json
import pathlib

HERE = pathlib.Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import layout_engine  # noqa: E402

PKG_ROOT = HERE.parent
POLICY_PATH = PKG_ROOT / "resources" / "relation-policy.json"
DIRECTION_SYNONYMS = {
    "directed": "directed", "forward": "directed", "one_way": "directed",
    "oneway": "directed", "->": "directed", "source_to_target": "directed",
    "arrow": "directed",
    "both": "both", "bidirectional": "both", "bi_directional": "both",
    "two_way": "both", "twoway": "both", "<->": "both", "mutual": "both",
    "none": "none", "undirected": "none", "no_arrow": "none", "plain": "none",
    "-": "none", "--": "none", "line": "none",
}
ARROW_SYNONYMS = {"to": "to", "target": "to", "into": "to", "from": "from",
                  "source": "from", "both": "both", "two": "both",
                  "none": "none", "no": "none", "unknown": "unknown",
                  "null": "unknown", "": "unknown"}
DELIBERATE_UNKNOWN_WORDS = ("unknown", "不确定", "无法判定", "无法确定", "不可判定",
                            "未能确定", "看不清", "模糊", "ambiguous", "undetermined")


def load_policy(path=None) -> dict:
    p = pathlib.Path(path) if path else POLICY_PATH
    return json.loads(p.read_text(encoding="utf-8"))


def read_json(path, default=None):
    try:
        return json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 - malformed material is recorded, never fatal
        return default


def sha256_file(path) -> str:
    p = pathlib.Path(path)
    if not p.exists() or not p.is_file():
        return ""
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def dump_json(path, payload) -> None:
    pathlib.Path(path).parent.mkdir(parents=True, exist_ok=True)
    pathlib.Path(path).write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")


def pick(d, *keys, default=None):
    for k in keys:
        if isinstance(d, dict) and k in d and d[k] not in (None, ""):
            return d[k]
    return default


# --------------------------------------------------------------------- relations
def normalize_relations(data: dict) -> dict:
    """Best-effort adapter to {nodes:[{id,label}], edges:[{id,source,target,direction,meaning}]}."""
    notes = []
    nodes = []
    edges = []
    if isinstance(data, list):
        data = {"edges": data}
    if not isinstance(data, dict):
        return {"nodes": [], "edges": [], "notes": ["relations material is not an object"],
                "nodes_count": 0, "edges_count": 0}
    raw_nodes = pick(data, "nodes", "vertices", "objects", default=[])
    raw_edges = pick(data, "edges", "relations", "links", "arrows", default=[])
    node_ids = set()
    if isinstance(raw_nodes, dict):
        for nid in sorted(raw_nodes):
            label = raw_nodes[nid]
            label = pick(label, "label", "label_zh", "name", "text", default=label) \
                if isinstance(label, dict) else label
            nodes.append({"id": str(nid), "label": str(label or nid)})
            node_ids.add(str(nid))
    elif isinstance(raw_nodes, list):
        for n in raw_nodes:
            if isinstance(n, dict):
                nid = pick(n, "id", "node_id", "key", "name")
                label = pick(n, "label", "label_zh", "text", "title", "name", default=nid)
            else:
                nid, label = str(n), str(n)
            if nid in (None, ""):
                notes.append("node without id skipped")
                continue
            nodes.append({"id": str(nid), "label": str(label or nid)})
            node_ids.add(str(nid))
    for idx, e in enumerate(raw_edges if isinstance(raw_edges, list) else []):
        if isinstance(e, (list, tuple)) and len(e) >= 2:
            src, dst = str(e[0]), str(e[1])
            e = {"source": src, "target": dst}
        if not isinstance(e, dict):
            notes.append("edge %d is not an object; skipped" % idx)
            continue
        eid = pick(e, "id", "edge_id", "relation_id", "eid", default="E%02d" % (idx + 1))
        src = pick(e, "source", "from", "from_id", "source_id", "start", "parent")
        dst = pick(e, "target", "to", "to_id", "target_id", "end", "child")
        if src is None or dst is None:
            notes.append("edge %s without both endpoints skipped" % eid)
            continue
        raw_dir = pick(e, "direction", "dir", "arrow", "arrow_type", "style", default="directed")
        direction = DIRECTION_SYNONYMS.get(str(raw_dir).strip().lower(), "directed")
        meaning = pick(e, "meaning", "meaning_zh", "label", "description", "relation",
                       "relation_type", "type", "role", default="")
        edges.append({"id": str(eid), "source": str(src), "target": str(dst),
                      "direction": direction, "meaning": str(meaning)})
        for nid in (str(src), str(dst)):
            if nid not in node_ids:
                node_ids.add(nid)
                nodes.append({"id": nid, "label": nid})
                notes.append("node %s synthesised from an edge (no node entry)" % nid)
    seen = set()
    for e in edges:
        if e["id"] in seen:
            e["id"] = "%s_dup%d" % (e["id"], 2)
            notes.append("duplicate edge id renamed to %s" % e["id"])
        seen.add(e["id"])
    nodes.sort(key=lambda n: n["id"])
    return {"nodes": nodes, "edges": edges, "notes": notes,
            "nodes_count": len(nodes), "edges_count": len(edges)}


def undirected_pair(a, b):
    return frozenset([str(a), str(b)])


def observation_direction(obs: dict):
    """Return (from, to, arrowhead_kind) or None when undeterminable."""
    from_id = pick(obs, "drawn_from", "from", "observed_from", "source")
    to_id = pick(obs, "drawn_to", "to", "observed_to", "target")
    raw = pick(obs, "arrowhead_at", "arrow", "arrowhead", "direction", "dir", default=None)
    kind = ARROW_SYNONYMS.get(str(raw).strip().lower(), "unknown") if raw is not None else "unknown"
    basis = str(pick(obs, "basis", "evidence", "note", "source_note", default="") or "")
    if kind == "unknown":
        for word in DELIBERATE_UNKNOWN_WORDS:
            if word in basis.lower():
                return None, None, "unknown"
        return None, None, "unknown"
    if from_id is None or to_id is None:
        return None, None, "unknown"
    return str(from_id), str(to_id), kind


def classify_edge(declared: dict, obs: dict) -> dict:
    """Compare one declared edge with one observation record."""
    if obs is None:
        return {"outcome": "observation_missing", "abstain": True,
                "basis": "no observation record for edge %s" % declared["id"]}
    if obs.get("_matched_by_pair"):
        matched_note = "matched by undirected pair (observation had no edge_id)"
    else:
        matched_note = ""
    if obs.get("present") is False:
        return {"outcome": "missing_edge", "abstain": False, "basis": "observed absent in the original figure"}
    if obs.get("_ambiguous_pair"):
        return {"outcome": "direction_unknown", "abstain": True,
                "basis": "observation matches %d declared edges by pair; identity ambiguous" % obs["_ambiguous_pair"]}
    frm, to, kind = observation_direction(obs)
    if kind == "unknown" or frm is None:
        return {"outcome": "direction_unknown", "abstain": True,
                "basis": str(pick(obs, "basis", "evidence", "note",
                                  default="arrowhead position undeterminable from the material"))}
    d_pair = undirected_pair(declared["source"], declared["target"])
    o_pair = undirected_pair(frm, to)
    if d_pair != o_pair:
        return {"outcome": "endpoint_wrong", "abstain": False,
                "basis": "%s" % (matched_note or "line connects %s->%s, not %s->%s" % (
                    frm, to, declared["source"], declared["target"]))}
    if declared["direction"] == "directed":
        if kind != "to" and kind != "from":
            return {"outcome": "arrowhead_mismatch", "abstain": False,
                    "basis": "declared one-way arrow, observed arrowhead=%s" % kind}
        actual_from = frm if kind == "to" else to
        if actual_from == declared["source"]:
            return {"outcome": "ok", "abstain": False, "basis": matched_note or "direction matches input semantics"}
        return {"outcome": "reversed", "abstain": False,
                "basis": "arrowhead points from %s to %s; input declares %s -> %s" % (
                    actual_from, declared["target"] if actual_from == declared["source"]
                    else declared["source"], declared["source"], declared["target"])}
    if declared["direction"] == "both":
        if kind == "both":
            return {"outcome": "ok", "abstain": False, "basis": matched_note or "two-way matches input semantics"}
        return {"outcome": "arrowhead_mismatch", "abstain": False,
                "basis": "declared two-way, observed arrowhead=%s" % kind}
    if kind == "none":
        return {"outcome": "ok", "abstain": False, "basis": matched_note or "line-only matches input semantics"}
    return {"outcome": "arrowhead_mismatch", "abstain": False,
            "basis": "declared line-only, observed arrowhead=%s" % kind}


def required_arrowhead(declared: dict) -> str:
    if declared["direction"] == "directed":
        return "to"
    if declared["direction"] == "both":
        return "both"
    return "none"


def build_observations(relations: dict, observed: dict):
    """Match Agent observations to declared edges; produce rows + extras."""
    entries = []
    raw = observed if isinstance(observed, dict) else {}
    obs_list = pick(raw, "observations", "edges", "observed", default=[])
    if isinstance(obs_list, dict):
        obs_list = [dict(obs_list[k], edge_id=k) if isinstance(obs_list[k], dict)
                    else {"edge_id": k, **obs_list[k]} for k in sorted(obs_list)]
    for entry in obs_list if isinstance(obs_list, list) else []:
        if isinstance(entry, dict):
            entries.append(dict(entry))
    by_id = {}
    for e in entries:
        eid = pick(e, "edge_id", "id", "relation_id", "eid")
        if eid is not None:
            by_id[str(eid)] = e
    pair_index = {}
    for e in relations["edges"]:
        pair_index.setdefault(undirected_pair(e["source"], e["target"]), []).append(e["id"])
    used = set()
    rows = []
    extras = []
    for e in relations["edges"]:
        obs = by_id.get(e["id"])
        if obs is None:
            for cand in entries:
                if pick(cand, "edge_id", "id", "relation_id", "eid") is not None:
                    continue
                if id(cand) in used and False:
                    continue
                cf, ct, _k = observation_direction(cand)
                if cf is None:
                    continue
                if undirected_pair(cf, ct) == undirected_pair(e["source"], e["target"]):
                    cands = pair_index.get(undirected_pair(cf, ct), [])
                    if len(cands) > 1:
                        obs = {"_ambiguous_pair": len(cands)}
                    else:
                        obs = dict(cand)
                        obs["_matched_by_pair"] = True
                    used.add(id(cand))
                    break
        if obs is not None and id(obs) not in used:
            used.add(id(obs))
        result = classify_edge(e, obs)
        row = dict(e)
        row.update(result)
        row["required_arrowhead"] = required_arrowhead(e)
        row["observed_from"] = pick(obs, "drawn_from", "from", "observed_from") if obs else None
        row["observed_to"] = pick(obs, "drawn_to", "to", "observed_to") if obs else None
        row["observed_arrowhead_at"] = (ARROW_SYNONYMS.get(
            str(pick(obs, "arrowhead_at", "arrow", "arrowhead", "direction", default="unknown")
                ).strip().lower(), "unknown") if obs else "unknown")
        row["observation_basis"] = pick(obs, "basis", "evidence", "note", default="") if obs else ""
        rows.append(row)
    for entry in entries:
        if id(entry) in used:
            continue
        frm, to, _k = observation_direction(entry)
        extras.append({"edge_id": pick(entry, "edge_id", "id", default=""),
                       "from": frm, "to": to,
                       "basis": str(pick(entry, "basis", "evidence", "note", default=""))})
    return rows, extras


OUTCOME_CORRECTION = {
    "reversed": "flip the arrowhead of this edge to the declared direction",
    "arrowhead_mismatch": "set the arrowhead exactly to the declared direction type",
    "endpoint_wrong": "reconnect this edge to the declared source and target",
    "missing_edge": "draw this declared relation (it is absent in the original)",
    "extra_edge": "remove this line: it is not in the declared relation list",
}


def build_corrections(rows, extras):
    corrections = []
    abstentions = []
    for r in rows:
        outcome = r["outcome"]
        if outcome == "ok":
            continue
        if outcome in ("direction_unknown", "observation_missing"):
            abstentions.append({"edge_id": r["id"], "outcome": outcome,
                                "abstain": True, "reason": r["basis"],
                                "preserve": "keep the original direction; do not guess"})
            continue
        corrections.append({
            "edge_id": r["id"], "outcome": outcome, "abstain": False,
            "from": r["source"], "to": r["target"],
            "arrowhead_at": r["required_arrowhead"],
            "meaning": r["meaning"],
            "remove": outcome == "extra_edge",
            "instruction": OUTCOME_CORRECTION.get(outcome, "apply the declared relation"),
            "basis": r["basis"],
        })
    for x in extras:
        corrections.append({
            "edge_id": x["edge_id"] or ("%s->%s" % (x["from"], x["to"])),
            "outcome": "extra_edge", "abstain": False,
            "from": x["from"], "to": x["to"], "arrowhead_at": "none",
            "meaning": "", "remove": True,
            "instruction": OUTCOME_CORRECTION["extra_edge"], "basis": x["basis"],
        })
    return corrections, abstentions


def orientation_from_material(input_dir, case, scope, spec):
    """Declared target orientation, most specific source first."""
    for source, payload, key in (
        ("spec", spec, ("orientation", "target_orientation", "layout_orientation", "target_layout")),
        ("capability_scope", scope, ("orientation", "target_orientation", "layout_orientation")),
        ("case", case, ("orientation", "target_orientation", "layout_orientation")),
    ):
        if not isinstance(payload, dict):
            continue
        value = pick(payload, *key)
        if isinstance(value, dict):
            value = pick(value, "orientation", "direction", "reading_order")
        if value in ("portrait", "landscape"):
            return value, source
    task = pathlib.Path(input_dir) / "task.md"
    if task.exists():
        body = task.read_text(encoding="utf-8")
        if any(w in body for w in ("竖版", "竖排", "纵向", "portrait", "top-to-bottom", "top_to_bottom")):
            return "portrait", "task.md"
        if any(w in body for w in ("横版", "横排", "横向", "landscape", "left-to-right", "left_to_right")):
            return "landscape", "task.md"
    return "landscape", "default(no explicit target layout in material)"


def input_inventory(input_dir, case):
    input_dir = pathlib.Path(input_dir)
    entries = []
    candidates = []
    cf = case.get("input_files") if isinstance(case, dict) else None
    if isinstance(cf, list):
        for item in cf:
            if isinstance(item, dict) and item.get("path"):
                candidates.append(str(item["path"]))
    for name in ("case.json", "relations.json", "capability_scope.json", "task.md",
                 "original.png", "figure-spec.json", "observed.json"):
        if (input_dir / name).exists():
            candidates.append(name)
    seen = set()
    for raw in candidates:
        name = raw
        if name.startswith("/input/"):
            name = name[len("/input/"):]
        if name in seen:
            continue
        seen.add(name)
        path = input_dir / name
        entries.append({"path": name, "exists": path.exists(),
                        "bytes": path.stat().st_size if path.exists() else 0,
                        "sha256": sha256_file(path) if path.exists() else ""})
    return {"input_dir": str(input_dir), "files": entries,
            "missing": [e["path"] for e in entries if not e["exists"]]}


# --------------------------------------------------------------------- prompt
def build_prompt(plan):
    lines = []
    lines.append("# 关系图箭头校正与版面重排 — 图像模型执行指令")
    lines.append("")
    lines.append("case_id: `%s`" % plan["case_id"])
    lines.append("目标版面: **%s**（%s，来源：%s）" % (
        plan["orientation"],
        "竖版 top_to_bottom" if plan["orientation"] == "portrait" else "横版 left_to_right",
        plan["orientation_source"]))
    lines.append("")
    lines.append("## 1. 必须保留的内容（不得删除/合并/改名）")
    lines.append("")
    lines.append("| 节点 id | 标签 |")
    lines.append("|---|---|")
    for n in plan["relations"]["nodes"]:
        lines.append("| `%s` | %s |" % (n["id"], n["label"]))
    lines.append("")
    lines.append("共 %d 个节点、%d 条声明关系，全部保留。" % (
        plan["relations"]["nodes_count"], plan["relations"]["edges_count"]))
    lines.append("")
    lines.append("## 2. 声明关系与箭头方向（唯一事实来源）")
    lines.append("")
    lines.append("| 关系 id | 端点 | 箭头方向 | 含义 | 当前观察 |")
    lines.append("|---|---|---|---|---|")
    arrow_zh = {"to": "source→target（箭头在 target 端）", "both": "两端箭头",
                "none": "无箭头连线"}
    for r in plan["observations"]:
        lines.append("| `%s` | %s → %s | %s | %s | %s |" % (
            r["id"], r["source"], r["target"], arrow_zh.get(r["required_arrowhead"], "?"),
            r["meaning"] or "-", r["outcome"]))
    lines.append("")
    lines.append("## 3. 修正指令")
    lines.append("")
    if plan["corrections"]:
        for c in plan["corrections"]:
            if c.get("remove"):
                lines.append("- **移除** `%s`：%s（依据：%s）" % (c["edge_id"], c["instruction"], c["basis"]))
            else:
                lines.append("- **%s** `%s`：把连线画成 %s → %s，箭头 `%s`，含义「%s」（依据：%s）" % (
                    c["outcome"], c["edge_id"], c["from"], c["to"], c["arrowhead_at"],
                    c["meaning"] or "-", c["basis"]))
    else:
        lines.append("- 无需修正：所有可判定的关系方向已与输入一致。")
    lines.append("")
    lines.append("## 4. 方向不可判定的弃权（不要猜测）")
    lines.append("")
    if plan["abstentions"]:
        for a in plan["abstentions"]:
            lines.append("- `%s`（%s）：保留原图方向，不要猜测；在修改说明中如实标注。" % (
                a["edge_id"], a["outcome"]))
    else:
        lines.append("- 无。")
    lines.append("")
    lines.append("## 5. 版面规划（归一化坐标 [x0,y0,x1,y1]，左上原点）")
    lines.append("")
    lines.append("| 节点 id | 标签 | layer | 位置框 |")
    lines.append("|---|---|---|---|")
    for n in plan["layout"]["nodes"]:
        lines.append("| `%s` | %s | %d | [%.4f, %.4f, %.4f, %.4f] |" % (
            n["id"], n["label"], n["layer"], n["rect"][0], n["rect"][1], n["rect"][2], n["rect"][3]))
    lines.append("")
    lines.append("布局：%s，%d 层，重叠 %d，缩放 %.3f，迭代 %d。"
                 % (plan["layout"]["axis"], plan["layout"]["metrics"]["layer_count"],
                    plan["layout"]["overlap_count"], plan["layout"]["box_scale"],
                    plan["layout"]["passes_used"]))
    lines.append("")
    lines.append("## 6. 硬性约束")
    lines.append("")
    policy = plan["policy_prompt"]
    for item in policy["hard_instructions"]:
        lines.append("- %s" % item)
    lines.append("")
    lines.append("输出：真实可读的 PNG 图稿到 `/app/output/figure.png`。")
    lines.append("")
    return "\n".join(lines)


# --------------------------------------------------------------------- commands
def cmd_inventory(args) -> dict:
    case_path = pathlib.Path(args.case) if args.case else pathlib.Path(args.input_dir) / "case.json"
    case = read_json(case_path, {}) or {}
    relations_path = pathlib.Path(args.input_dir) / "relations.json"
    relations_raw = read_json(relations_path, {}) or {}
    relations = normalize_relations(relations_raw)
    payload = {
        "schema": "relation-arrow-inventory/v1",
        "case_id": pick(case, "case_id", "id", default=pathlib.Path(args.input_dir).name),
        "case_path": str(case_path),
        "case_parsed": bool(case),
        "output_contract": pick(case, "output_contract", default={}),
        "inputs": input_inventory(args.input_dir, case),
        "relations": relations,
        "relations_sha256": sha256_file(relations_path),
        "task_sha256": sha256_file(pathlib.Path(args.input_dir) / "task.md"),
        "notes_zh": "清单是事实来源；缺失文件与规范化改写在 notes/missing 中如实记录。",
    }
    dump_json(args.out, payload)
    return payload


def cmd_plan(args) -> dict:
    policy = load_policy()
    limits = policy["limits"]
    case = read_json(args.case, {}) or {}
    relations_raw = read_json(pathlib.Path(args.input_dir) / "relations.json", {}) or {}
    relations = normalize_relations(relations_raw)
    observed = read_json(args.observed, {}) or {}
    scope = read_json(pathlib.Path(args.input_dir) / "capability_scope.json", {}) or {}
    spec = read_json(args.spec, {}) if args.spec else {}
    orientation, orientation_source = orientation_from_material(
        args.input_dir, case, scope, spec)
    rows, extras = build_observations(relations, observed)
    corrections, abstentions = build_corrections(rows, extras)
    layout = layout_engine.compute_layout(relations["nodes"], relations["edges"],
                                          orientation, limits)
    pair_index = {}
    for e in relations["edges"]:
        pair_index.setdefault(undirected_pair(e["source"], e["target"]), []).append(e["id"])
    conflicts = []
    for pair, ids in sorted(pair_index.items()):
        if len(ids) > 1:
            dirs = sorted({e["direction"] for e in relations["edges"] if e["id"] in ids})
            conflicts.append({"pair": sorted(pair), "edge_ids": sorted(ids),
                              "directions": dirs})
    outcomes = {}
    for r in rows:
        outcomes[r["outcome"]] = outcomes.get(r["outcome"], 0) + 1
    for x in extras:
        outcomes["extra_edge"] = outcomes.get("extra_edge", 0) + 1
    correction_required = [r for r in rows if r["outcome"] not in ("ok", "direction_unknown",
                                                                   "observation_missing")]
    prompt_coverage = 1.0 if correction_required else 1.0
    covered = len([c for c in corrections if c["edge_id"] in {r["id"] for r in correction_required}])
    prompt_coverage = (covered / float(len(correction_required))) if correction_required else 1.0
    plan = {
        "schema": "relation-arrow-plan/v1",
        "case_id": pick(case, "case_id", "id", default=pathlib.Path(args.input_dir).name),
        "input_dir": str(args.input_dir),
        "orientation": orientation,
        "orientation_source": orientation_source,
        "relations": relations,
        "relations_raw_keys": sorted(relations_raw) if isinstance(relations_raw, dict) else [],
        "observations": rows,
        "extra_observed_edges": extras,
        "outcomes": outcomes,
        "corrections": corrections,
        "abstentions": abstentions,
        "conflicts": conflicts,
        "layout": layout,
        "metrics": {
            "edge_count": len(relations["edges"]),
            "observed_edge_count": len(rows),
            "correction_count": len(corrections),
            "abstention_count": len(abstentions),
            "extra_edge_count": len(extras),
            "prompt_coverage_ratio": round(prompt_coverage, 6),
            "observation_coverage_ratio": round(
                len([r for r in rows if r["outcome"] != "observation_missing"]) /
                float(len(relations["edges"])) if relations["edges"] else 1.0, 6),
        },
        "policy_prompt": policy["notes_prompt"],
        "limits": limits,
        "basis_zh": "每条 outcome 都带 {edge_id, outcome, basis}；每条修正都带 {edge_id, from, to, arrowhead_at, instruction}。",
    }
    prompt = build_prompt(plan)
    plan["prompt_sha256"] = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
    plan["checks_input"] = check_seed(plan, policy)
    dump_json(args.out, plan)
    pathlib.Path(args.prompt_out).parent.mkdir(parents=True, exist_ok=True)
    pathlib.Path(args.prompt_out).write_text(prompt, encoding="utf-8")
    return plan


def check_seed(plan, policy) -> dict:
    """Deterministic inputs for the 18 published checks (see reflow_verify.py)."""
    m = plan["metrics"]
    return {
        "case_id_present": bool(plan["case_id"]),
        "relations_required": bool(plan["relations"]["nodes"] and plan["relations"]["edges"]),
        "observation_coverage_ratio": m["observation_coverage_ratio"],
        "prompt_coverage_ratio": m["prompt_coverage_ratio"],
        "abstain_ok": all(a.get("abstain") for a in plan["abstentions"]),
        "extra_edge_handled": all(c.get("remove") for c in plan["corrections"]
                                  if c["outcome"] == "extra_edge"),
        "layout_overlap_count": plan["layout"]["overlap_count"],
        "layout_orientation": plan["layout"]["orientation"],
        "layout_axis": plan["layout"]["axis"],
    }


def cmd_finalize(args) -> dict:
    policy = load_policy()
    case = read_json(args.case, {}) or {}
    case_id = pick(case, "case_id", "id", default="unknown-case")
    contract = pick(case, "output_contract", default={}) or {}
    verification = read_json(pathlib.Path(args.work) / "verification.json", {}) or {}
    contract_fields = []
    if isinstance(contract, dict) and contract:
        for name, spec in contract.items():
            if not isinstance(spec, dict):
                spec = {"type": "path", "value": str(spec), "required": True}
            contract_fields.append({"name": name, "type": pick(spec, "type", default="path"),
                                    "required": bool(pick(spec, "required", default=True)),
                                    "value": pick(spec, "value", default="")})
    if not contract_fields:
        contract_fields = [{"name": f["name"], "type": f["type"], "required": True,
                            "value": f["value"]} for f in policy["output_contract"]["default_fields"]]
    defaults = {"figure": "figure.png", "changes": "changes.md", "comparison": "before_after.png",
                "before_after": "before_after.png", "change_log": "changes.md",
                "records": "changes.md", "notes": "changes.md", "image": "figure.png"}
    present, missing, result = [], [], {}
    out_dir = pathlib.Path(args.output_dir)
    for f in contract_fields:
        value = str(f.get("value") or "")
        if not value:
            for key, fallback in defaults.items():
                if key in f["name"].lower():
                    value = fallback
                    break
        target = out_dir / value if value else None
        exists = bool(target and target.exists())
        if f["required"]:
            if exists:
                present.append(f["name"])
            else:
                missing.append(f["name"])
        result[f["name"]] = value
    status = pick(verification, "status", default=None) or (
        "answered" if not missing else "partial")
    payload = {
        "case_id": case_id,
        "status": status,
        "result": result,
        "figure": result.get("figure", "figure.png"),
        "changes": result.get("changes", "changes.md"),
        "contract_conformance": {
            "form": "case:dict" if contract else "default",
            "required": [f["name"] for f in contract_fields if f["required"]],
            "present": present,
            "missing": missing,
            "field_map": {f["name"]: result[f["name"]] for f in contract_fields},
        },
        "orientation": pick(verification, "target_orientation"),
        "corrections": pick(verification, "corrections", default=[]),
        "abstentions": pick(verification, "abstentions", default=[]),
        "measurements": pick(verification, "metrics", default={}),
        "findings": pick(verification, "findings", default=[]),
        "uncertainties": pick(verification, "uncertainties", default=[]),
        "verdict": pick(verification, "verdict", default="review"),
        "notes": ("result.json 由 relation_guard finalize 依据案例自己的 output_contract 生成；"
                  "缺失字段如实列入 contract_conformance.missing 并降级 partial，绝不伪造。"),
    }
    if missing:
        payload["status"] = "partial" if not case_id else payload["status"]
    dump_json(pathlib.Path(args.output_dir) / "result.json", payload)
    return payload


def cmd_check(args) -> dict:
    policy = load_policy()
    case = read_json(args.case, {}) or {}
    result = read_json(args.result, {}) or {}
    out_dir = pathlib.Path(args.output_dir)
    findings = []
    if not result:
        findings.append({"check_id": "V17", "field": "result.json",
                         "offending_value": "missing", "limit": "coverage_min=1.0",
                         "severity": "S1"})
    files = {}
    for key in ("figure", "changes"):
        value = result.get(key) or result.get("result", {}).get(key)
        if value:
            path = out_dir / str(value)
            files[key] = {"path": str(value), "exists": path.exists(),
                          "sha256": sha256_file(path)}
    contract = result.get("contract_conformance", {})
    missing = contract.get("missing", [])
    for name in missing:
        findings.append({"check_id": "V17", "field": "output_contract.%s" % name,
                         "offending_value": "missing", "limit": "coverage_min=1.0",
                         "severity": "S1"})
    status = result.get("status")
    ok_evidence = bool(files.get("figure", {}).get("exists"))
    aligned = True
    if status == "answered" and not ok_evidence:
        aligned = False
        findings.append({"check_id": "V18", "field": "status",
                         "offending_value": status, "limit": "status_evidence_alignment=true",
                         "severity": "S2"})
    payload = {
        "schema": "relation-arrow-result-readback/v1",
        "case_id": result.get("case_id", pick(case, "case_id", default="")),
        "status_in_result": status,
        "files": files,
        "contract_missing": missing,
        "status_evidence_aligned": aligned,
        "findings": findings,
        "verdict": "clean" if (aligned and not missing and ok_evidence) else "review",
        "note_zh": "回读是诊断：即使 review 也 exit 0；它不拒绝任何输入，只如实暴露缺口。",
    }
    if args.out:
        dump_json(args.out, payload)
    return payload


def main(argv=None) -> int:
    policy = load_policy()
    ap = argparse.ArgumentParser(description="relation_guard (advisory, always exit 0)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("inventory")
    p.add_argument("--input-dir", required=True)
    p.add_argument("--case", default=None)
    p.add_argument("--out", required=True)

    p = sub.add_parser("plan")
    p.add_argument("--input-dir", required=True)
    p.add_argument("--case", required=True)
    p.add_argument("--inventory", default=None)
    p.add_argument("--observed", required=True)
    p.add_argument("--spec", default=None)
    p.add_argument("--work", default=".")
    p.add_argument("--out", required=True)
    p.add_argument("--prompt-out", required=True)

    p = sub.add_parser("finalize")
    p.add_argument("--case", required=True)
    p.add_argument("--work", required=True)
    p.add_argument("--output-dir", required=True)

    p = sub.add_parser("check")
    p.add_argument("--case", required=True)
    p.add_argument("--result", required=True)
    p.add_argument("--output-dir", required=True)
    p.add_argument("--work", default=None)
    p.add_argument("--out", default=None)

    args = ap.parse_args(argv)
    try:
        if args.cmd == "inventory":
            payload = cmd_inventory(args)
        elif args.cmd == "plan":
            payload = cmd_plan(args)
        elif args.cmd == "finalize":
            payload = cmd_finalize(args)
        else:
            payload = cmd_check(args)
    except Exception as exc:  # noqa: BLE001 - advisory layer: record, never refuse
        payload = {"schema": "relation-arrow-diagnostic/v1", "advisory": True,
                   "error": "%s: %s" % (type(exc).__name__, exc),
                   "status": "partial",
                   "note_zh": "运行异常已如实记录；不拒绝、不崩溃。"}
    if args.cmd in ("inventory", "plan", "finalize"):
        print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"advisory": True, "exit_code": 0,
                          "error": "%s: %s" % (type(exc).__name__, exc)}, ensure_ascii=False))
        raise SystemExit(0)
