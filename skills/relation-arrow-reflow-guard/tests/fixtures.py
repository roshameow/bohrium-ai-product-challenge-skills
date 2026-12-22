#!/usr/bin/env python3
"""fixtures — deterministic synthetic relation diagrams + example material.

The synthetic raster is rendered at run time (the submission package ships text
files only) from a `figure-spec.json` description:
  nodes: normalised rects + fill colour (+ id/label)
  edges: drawn_from / drawn_to (node ids) + arrowhead_at in to/from/both/none/unknown
The shipped examples EX01/EX02 are AUTHOR-MADE synthetic examples, NOT organizer
fixed cases and NOT official answers. Their expected metrics are measured by
running the real pipeline on the rendered synthetic figure.
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import json
import pathlib

HERE = pathlib.Path(__file__).resolve().parent
PKG_ROOT = HERE.parent
sys.path.insert(0, str(PKG_ROOT / "scripts"))
import pngkit  # noqa: E402

PALETTE = [(232, 240, 254), (252, 232, 230), (232, 245, 233), (255, 248, 225),
           (243, 229, 245), (224, 242, 241)]


def _set_px(pix, w, h, x, y, rgb):
    if 0 <= x < w and 0 <= y < h:
        i = 4 * (y * w + x)
        pix[i], pix[i + 1], pix[i + 2], pix[i + 3] = rgb[0], rgb[1], rgb[2], 255


def _fill_rect(pix, w, h, x0, y0, x1, y1, rgb):
    for y in range(max(0, y0), min(h, y1)):
        for x in range(max(0, x0), min(w, x1)):
            _set_px(pix, w, h, x, y, rgb)


def _thick_line(pix, w, h, p0, p1, rgb, thickness=3):
    x0, y0 = p0
    x1, y1 = p1
    steps = max(1, int(max(abs(x1 - x0), abs(y1 - y0))))
    r = max(0, thickness // 2)
    for k in range(steps + 1):
        t = k / float(steps)
        x = int(round(x0 + t * (x1 - x0)))
        y = int(round(y0 + t * (y1 - y0)))
        for dy in range(-r, r + 1):
            for dx in range(-r, r + 1):
                _set_px(pix, w, h, x + dx, y + dy, rgb)


def _fill_triangle(pix, w, h, a, b, c, rgb):
    minx = int(max(0, min(a[0], b[0], c[0])))
    maxx = int(min(w - 1, max(a[0], b[0], c[0])))
    miny = int(max(0, min(a[1], b[1], c[1])))
    maxy = int(min(h - 1, max(a[1], b[1], c[1])))
    def sign(p, q, r):
        return (p[0] - r[0]) * (q[1] - r[1]) - (q[0] - r[0]) * (p[1] - r[1])
    for y in range(miny, maxy + 1):
        for x in range(minx, maxx + 1):
            p = (x + 0.5, y + 0.5)
            d1 = sign(p, a, b)
            d2 = sign(p, b, c)
            d3 = sign(p, c, a)
            neg = d1 < 0 or d2 < 0 or d3 < 0
            pos = d1 > 0 or d2 > 0 or d3 > 0
            if not (neg and pos):
                _set_px(pix, w, h, x, y, rgb)


def _arrowhead(pix, w, h, at_pt, dir_pt, rgb):
    dx = dir_pt[0] - at_pt[0]
    dy = dir_pt[1] - at_pt[1]
    length = max(1e-6, (dx * dx + dy * dy) ** 0.5)
    ux, uy = dx / length, dy / length
    px_, py_ = -uy, ux
    size = 11.0
    half = 5.5
    tip = (at_pt[0] + ux * size / 2.0, at_pt[1] + uy * size / 2.0)
    base = (at_pt[0] - ux * size / 2.0, at_pt[1] - uy * size / 2.0)
    b1 = (base[0] + px_ * half, base[1] + py_ * half)
    b2 = (base[0] - px_ * half, base[1] - py_ * half)
    _fill_triangle(pix, w, h, tip, b1, b2, rgb)


def render_figure(spec: dict, path) -> dict:
    w = int(spec["width"])
    h = int(spec["height"])
    pix = bytearray(w * h * 4)
    for i in range(w * h):
        pix[4 * i:4 * i + 4] = bytes((255, 255, 255, 255))
    node_rects = {}
    for idx, node in enumerate(spec.get("nodes", [])):
        x0, y0, x1, y1 = node["rect"]
        px0, py0 = int(round(x0 * w)), int(round(y0 * h))
        px1, py1 = int(round(x1 * w)), int(round(y1 * h))
        color = tuple(node.get("color") or PALETTE[idx % len(PALETTE)])
        border = tuple(int(c * 0.55) for c in color)
        _fill_rect(pix, w, h, px0, py0, px1, py1, color)
        _fill_rect(pix, w, h, px0, py0, px1, min(py1, py0 + 2), border)
        _fill_rect(pix, w, h, px0, max(py0, py1 - 2), px1, py1, border)
        _fill_rect(pix, w, h, px0, py0, min(px1, px0 + 2), py1, border)
        _fill_rect(pix, w, h, max(px0, px1 - 2), py0, px1, py1, border)
        node_rects[node["id"]] = (px0, py0, px1, py1)
    for edge in spec.get("edges", []):
        a = edge.get("drawn_from") or edge.get("source")
        b = edge.get("drawn_to") or edge.get("target")
        if a not in node_rects or b not in node_rects:
            continue
        ra, rb = node_rects[a], node_rects[b]
        pa = ((ra[0] + ra[2]) / 2.0, (ra[1] + ra[3]) / 2.0)
        pb = ((rb[0] + rb[2]) / 2.0, (rb[1] + rb[3]) / 2.0)
        color = (60, 60, 70)
        _thick_line(pix, w, h, pa, pb, color, thickness=int(spec.get("line_thickness", 3)))
        kind = edge.get("arrowhead_at", "to")
        if kind in ("to", "both"):
            pt = (pa[0] + 0.66 * (pb[0] - pa[0]), pa[1] + 0.66 * (pb[1] - pa[1]))
            _arrowhead(pix, w, h, pt, pa, color)
        if kind in ("from", "both"):
            pt = (pa[0] + 0.34 * (pb[0] - pa[0]), pa[1] + 0.34 * (pb[1] - pa[1]))
            _arrowhead(pix, w, h, pt, pb, color)
    pngkit.write_png(pathlib.Path(path), w, h, pix)
    return {"path": str(path), "width": w, "height": h,
            "nodes": len(spec.get("nodes", [])), "edges": len(spec.get("edges", []))}


# --------------------------------------------------------------------- examples
TASK_EX01 = """# EX01（作者自编 synthetic 示例，不是组织方案例）

原图为横版 TFEE 机制关系图。正确关系见 `relations.json`。
请修正错误连线与箭头方向（不要改变横版布局），保留所有节点、标签与关系含义。
若某条连线方向无法从图中判定，请保留原方向并在修改说明中如实标注。
`observed.json` 是观察者对原图的逐条观察记录。
"""

TASK_EX02 = """# EX02（作者自编 synthetic 示例，不是组织方案例）

原图为横版信号通路关系图。正确关系见 `relations.json`。
请修正错误连线与箭头方向，并把版面由横版改为**竖版**（自上而下），节点与标签不得遮挡。
保留所有节点、标签与关系含义，不得删除内容腾空间。
`observed.json` 是观察者对原图的逐条观察记录。
"""

EX01_FIGURE_SPEC = {
    "width": 320, "height": 220, "line_thickness": 3,
    "nodes": [
        {"id": "N1", "label": "TFEE", "rect": [0.05, 0.36, 0.21, 0.50]},
        {"id": "N2", "label": "受体", "rect": [0.05, 0.68, 0.21, 0.82]},
        {"id": "N3", "label": "通路A", "rect": [0.34, 0.36, 0.52, 0.50]},
        {"id": "N4", "label": "通路B", "rect": [0.34, 0.68, 0.52, 0.82]},
        {"id": "N5", "label": "结局", "rect": [0.68, 0.50, 0.84, 0.64]},
    ],
    "edges": [
        {"id": "E1", "drawn_from": "N1", "drawn_to": "N3", "arrowhead_at": "to"},
        {"id": "E2", "drawn_from": "N2", "drawn_to": "N3", "arrowhead_at": "from"},
        {"id": "E3", "drawn_from": "N3", "drawn_to": "N5", "arrowhead_at": "to"},
        {"id": "E4", "drawn_from": "N4", "drawn_to": "N5", "arrowhead_at": "both"},
        {"id": "E5", "drawn_from": "N1", "drawn_to": "N5", "arrowhead_at": "unknown"},
        {"id": "X1", "drawn_from": "N1", "drawn_to": "N2", "arrowhead_at": "to"},
    ],
}

EX01_RELATIONS = {
    "diagram_id": "EX01",
    "nodes": [
        {"id": "N1", "label": "TFEE"},
        {"id": "N2", "label": "受体"},
        {"id": "N3", "label": "通路A"},
        {"id": "N4", "label": "通路B"},
        {"id": "N5", "label": "结局"},
    ],
    "edges": [
        {"id": "E1", "source": "N1", "target": "N3", "direction": "directed", "meaning": "激活"},
        {"id": "E2", "source": "N2", "target": "N3", "direction": "directed", "meaning": "激活"},
        {"id": "E3", "source": "N3", "target": "N4", "direction": "directed", "meaning": "促进"},
        {"id": "E4", "source": "N4", "target": "N5", "direction": "directed", "meaning": "导致"},
        {"id": "E5", "source": "N1", "target": "N5", "direction": "directed", "meaning": "抑制"},
        {"id": "E6", "source": "N2", "target": "N4", "direction": "directed", "meaning": "调控"},
    ],
}

EX01_SCOPE = {
    "case_id": "EX01",
    "allowed_modifications": ["arrow_direction", "arrow_endpoint", "edge_add_remove_declared"],
    "forbidden_modifications": ["drop_node", "drop_label", "drop_relation", "invent_node", "invent_relation", "change_meaning"],
    "preserve": ["all_nodes", "all_labels", "all_relations", "meanings"],
    "target_layout": {"orientation": "landscape", "reading_order": "left_to_right"},
}

EX01_OBSERVED = {
    "case_id": "EX01",
    "basis": "Agent 目视检查原图（synthetic 渲染自 figure-spec.json），逐条记录端点与箭头",
    "observations": [
        {"edge_id": "E1", "drawn_from": "N1", "drawn_to": "N3", "arrowhead_at": "to", "basis": "箭头在 N3 端"},
        {"edge_id": "E2", "drawn_from": "N2", "drawn_to": "N3", "arrowhead_at": "from", "basis": "箭头指向 N2，与声明 N2→N3 相反"},
        {"edge_id": "E3", "drawn_from": "N3", "drawn_to": "N5", "arrowhead_at": "to", "basis": "连线连到 N5，而声明端点是 N4"},
        {"edge_id": "E4", "drawn_from": "N4", "drawn_to": "N5", "arrowhead_at": "both", "basis": "两端都有箭头，而声明为单向"},
        {"edge_id": "E5", "drawn_from": "N1", "drawn_to": "N5", "arrowhead_at": "unknown", "basis": "箭头与连线重叠，方向无法判定"},
        {"edge_id": "E6", "present": False, "basis": "原图中未找到 N2→N4 的连线"},
        {"edge_id": "X1", "drawn_from": "N1", "drawn_to": "N2", "arrowhead_at": "to", "basis": "未在 relations.json 中声明的多余连线"},
    ],
}

EX01_READBACK = {
    "case_id": "EX01",
    "basis": "Agent 目视检查产物 figure.png 后逐条读回（与渲染规格一致）",
    "nodes_present": ["N1", "N2", "N3", "N4", "N5"],
    "labels_present": ["TFEE", "受体", "通路A", "通路B", "结局"],
    "edges": [
        {"edge_id": "E1", "drawn_from": "N1", "drawn_to": "N3", "arrowhead_at": "to", "basis": "箭头在 N3 端"},
        {"edge_id": "E2", "drawn_from": "N2", "drawn_to": "N3", "arrowhead_at": "to", "basis": "已翻转为 N2→N3"},
        {"edge_id": "E3", "drawn_from": "N3", "drawn_to": "N4", "arrowhead_at": "to", "basis": "已重连到声明端点 N4"},
        {"edge_id": "E4", "drawn_from": "N4", "drawn_to": "N5", "arrowhead_at": "to", "basis": "已改为单向箭头"},
        {"edge_id": "E5", "drawn_from": "N1", "drawn_to": "N5", "arrowhead_at": "unknown", "basis": "方向不可判定，按弃权保留原方向"},
        {"edge_id": "E6", "drawn_from": "N2", "drawn_to": "N4", "arrowhead_at": "to", "basis": "已补画声明连线"},
    ],
    "overlap_pairs": [],
    "label_clipped": [],
}

EX01_CASE = {
    "case_id": "EX01",
    "topic_id": "G02",
    "title": "TFEE 机制图反向汇聚箭头校正（横版保持；作者自编 synthetic 示例）",
    "task_file": "/input/task.md",
    "output_contract": {
        "figure": {"type": "path", "required": True, "value": "figure.png"},
        "changes": {"type": "path", "required": True, "value": "changes.md"},
    },
    "output_root": "/app/output",
    "case_schema": "author-synthetic-example-v1",
}

EX02_FIGURE_SPEC = {
    "width": 340, "height": 230, "line_thickness": 3,
    "nodes": [
        {"id": "N1", "label": "配体", "rect": [0.04, 0.40, 0.17, 0.52]},
        {"id": "N2", "label": "受体", "rect": [0.24, 0.40, 0.38, 0.52]},
        {"id": "N3", "label": "激酶A", "rect": [0.46, 0.18, 0.60, 0.30]},
        {"id": "N4", "label": "激酶B", "rect": [0.46, 0.62, 0.60, 0.74]},
        {"id": "N5", "label": "转录因子", "rect": [0.68, 0.40, 0.84, 0.52]},
        {"id": "N6", "label": "靶基因", "rect": [0.86, 0.62, 0.98, 0.74]},
    ],
    "edges": [
        {"id": "E1", "drawn_from": "N1", "drawn_to": "N2", "arrowhead_at": "to"},
        {"id": "E2", "drawn_from": "N2", "drawn_to": "N3", "arrowhead_at": "from"},
        {"id": "E3", "drawn_from": "N2", "drawn_to": "N4", "arrowhead_at": "to"},
        {"id": "E4", "drawn_from": "N3", "drawn_to": "N6", "arrowhead_at": "to"},
        {"id": "E5", "drawn_from": "N4", "drawn_to": "N5", "arrowhead_at": "both"},
        {"id": "E6", "drawn_from": "N5", "drawn_to": "N6", "arrowhead_at": "to"},
        {"id": "E7", "drawn_from": "N1", "drawn_to": "N6", "arrowhead_at": "both"},
    ],
}

EX02_RELATIONS = {
    "diagram_id": "EX02",
    "nodes": [
        {"id": "N1", "label": "配体"},
        {"id": "N2", "label": "受体"},
        {"id": "N3", "label": "激酶A"},
        {"id": "N4", "label": "激酶B"},
        {"id": "N5", "label": "转录因子"},
        {"id": "N6", "label": "靶基因"},
    ],
    "edges": [
        {"id": "E1", "source": "N1", "target": "N2", "direction": "directed", "meaning": "结合"},
        {"id": "E2", "source": "N2", "target": "N3", "direction": "directed", "meaning": "磷酸化"},
        {"id": "E3", "source": "N2", "target": "N4", "direction": "directed", "meaning": "招募"},
        {"id": "E4", "source": "N3", "target": "N5", "direction": "directed", "meaning": "激活"},
        {"id": "E5", "source": "N4", "target": "N5", "direction": "directed", "meaning": "抑制"},
        {"id": "E6", "source": "N5", "target": "N6", "direction": "directed", "meaning": "启动转录"},
        {"id": "E7", "source": "N1", "target": "N6", "direction": "both", "meaning": "反馈"},
    ],
}

EX02_SCOPE = {
    "case_id": "EX02",
    "allowed_modifications": ["arrow_direction", "arrow_endpoint", "layout_reflow"],
    "forbidden_modifications": ["drop_node", "drop_label", "drop_relation", "invent_node", "invent_relation", "change_meaning"],
    "preserve": ["all_nodes", "all_labels", "all_relations", "meanings"],
    "target_layout": {"orientation": "portrait", "reading_order": "top_to_bottom"},
}

EX02_OBSERVED = {
    "case_id": "EX02",
    "basis": "Agent 目视检查原图（synthetic 渲染自 figure-spec.json），逐条记录端点与箭头",
    "observations": [
        {"edge_id": "E1", "drawn_from": "N1", "drawn_to": "N2", "arrowhead_at": "to", "basis": "箭头在 N2 端"},
        {"edge_id": "E2", "drawn_from": "N2", "drawn_to": "N3", "arrowhead_at": "from", "basis": "箭头指向 N2，与声明 N2→N3 相反"},
        {"edge_id": "E3", "drawn_from": "N2", "drawn_to": "N4", "arrowhead_at": "to", "basis": "箭头在 N4 端"},
        {"edge_id": "E4", "drawn_from": "N3", "drawn_to": "N6", "arrowhead_at": "to", "basis": "连线连到 N6，而声明端点是 N5"},
        {"edge_id": "E5", "drawn_from": "N4", "drawn_to": "N5", "arrowhead_at": "both", "basis": "两端都有箭头，而声明为单向"},
        {"edge_id": "E6", "drawn_from": "N5", "drawn_to": "N6", "arrowhead_at": "to", "basis": "箭头在 N6 端"},
        {"edge_id": "E7", "drawn_from": "N1", "drawn_to": "N6", "arrowhead_at": "both", "basis": "两端箭头，与声明双向一致"},
    ],
}

EX02_READBACK = {
    "case_id": "EX02",
    "basis": "Agent 目视检查产物 figure.png（竖版）后逐条读回（与渲染规格一致）",
    "nodes_present": ["N1", "N2", "N3", "N4", "N5", "N6"],
    "labels_present": ["配体", "受体", "激酶A", "激酶B", "转录因子", "靶基因"],
    "edges": [
        {"edge_id": "E1", "drawn_from": "N1", "drawn_to": "N2", "arrowhead_at": "to", "basis": "箭头在 N2 端"},
        {"edge_id": "E2", "drawn_from": "N2", "drawn_to": "N3", "arrowhead_at": "to", "basis": "已翻转：箭头在 N3 端"},
        {"edge_id": "E3", "drawn_from": "N2", "drawn_to": "N4", "arrowhead_at": "to", "basis": "箭头在 N4 端"},
        {"edge_id": "E4", "drawn_from": "N3", "drawn_to": "N5", "arrowhead_at": "to", "basis": "已重连到 N5"},
        {"edge_id": "E5", "drawn_from": "N4", "drawn_to": "N5", "arrowhead_at": "to", "basis": "已改为单向箭头"},
        {"edge_id": "E6", "drawn_from": "N5", "drawn_to": "N6", "arrowhead_at": "to", "basis": "箭头在 N6 端"},
        {"edge_id": "E7", "drawn_from": "N1", "drawn_to": "N6", "arrowhead_at": "both", "basis": "两端箭头保持一致"},
    ],
    "overlap_pairs": [],
    "label_clipped": [],
}

EX02_CASE = {
    "case_id": "EX02",
    "topic_id": "G02",
    "title": "信号通路图箭头校正与横改竖重排（作者自编 synthetic 示例）",
    "task_file": "/input/task.md",
    "output_contract": {
        "figure": {"type": "path", "required": True, "value": "figure.png"},
        "changes": {"type": "path", "required": True, "value": "changes.md"},
    },
    "output_root": "/app/output",
    "case_schema": "author-synthetic-example-v1",
}

EXAMPLES = {
    "EX01": {"case": EX01_CASE, "relations": EX01_RELATIONS, "capability_scope": EX01_SCOPE,
             "task_md": TASK_EX01, "figure_spec": EX01_FIGURE_SPEC,
             "observed": EX01_OBSERVED, "readback": EX01_READBACK},
    "EX02": {"case": EX02_CASE, "relations": EX02_RELATIONS, "capability_scope": EX02_SCOPE,
             "task_md": TASK_EX02, "figure_spec": EX02_FIGURE_SPEC,
             "observed": EX02_OBSERVED, "readback": EX02_READBACK},
}


def example_dir(name: str) -> pathlib.Path:
    return PKG_ROOT / "examples" / "example-case" / name


def load_example_input(name: str) -> dict:
    base = example_dir(name) / "input"
    return {
        "case": json.loads((base / "case.json").read_text(encoding="utf-8")),
        "relations": json.loads((base / "relations.json").read_text(encoding="utf-8")),
        "capability_scope": json.loads((base / "capability_scope.json").read_text(encoding="utf-8")),
        "task_md": (base / "task.md").read_text(encoding="utf-8"),
        "figure_spec": json.loads((base / "figure-spec.json").read_text(encoding="utf-8")),
        "observed": json.loads((base / "observed.json").read_text(encoding="utf-8")),
        "readback": json.loads((base / "readback.json").read_text(encoding="utf-8")),
    }


def output_spec(name: str, plan: dict, readback: dict) -> dict:
    """Synthetic 'image-model output' spec: corrected arrows + (EX02) portrait layout.

    EX01 keeps the original landscape node rects and same canvas size;
    EX02 takes the deterministic layout plan's normalised rects and a portrait canvas.
    """
    if name == "EX01":
        base = load_example_input("EX01")["figure_spec"]
        spec = {"width": base["width"], "height": base["height"],
                "line_thickness": base.get("line_thickness", 3),
                "nodes": [dict(n) for n in base["nodes"]], "edges": []}
    else:
        spec = {"width": 240, "height": 360, "line_thickness": 3,
                "nodes": [{"id": n["id"], "label": n["label"], "rect": n["rect"]}
                          for n in plan["layout"]["nodes"]], "edges": []}
    for e in readback.get("edges", []):
        kind = e.get("arrowhead_at", "to")
        spec["edges"].append({"id": e.get("edge_id"),
                              "drawn_from": e.get("drawn_from"),
                              "drawn_to": e.get("drawn_to"),
                              "arrowhead_at": "none" if kind == "unknown" else kind})
    return spec
