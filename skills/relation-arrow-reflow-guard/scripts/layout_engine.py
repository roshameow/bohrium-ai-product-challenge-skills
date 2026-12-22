#!/usr/bin/env python3
"""layout_engine — deterministic layered layout for relation diagrams.

Pure standard library, no randomness, no clock: the same relations + target
orientation always produce the same normalised node boxes. The layout is a
*plan* handed to the image model; it is not a renderer.

Rules (all constants come from `resources/relation-policy.json -> limits`):
  * directed edges give precedence constraints; layers = longest path from roots
    (Kahn with a deterministic tie-break by node id);
  * cycle members are placed in one extra layer and flagged `cycle_detected`;
  * within a layer, nodes are ordered by the mean previous-layer slot of their
    neighbours (barycenter) then by id;
  * node box width grows with the estimated label width (CJK chars wider than
    ASCII) and is capped by `layout_node_max_w`;
  * box sizes are shrunk by 0.9 per pass (max `layout_max_passes`) until no two
    boxes overlap more than `layout_overlap_tolerance_frac`; if passes run out
    the boxes are clamped to `layout_node_fill_max` of their slot cell.

`orientations`: portrait -> layers go top_to_bottom; landscape -> left_to_right.
Normalised coordinates are [x0, y0, x1, y1] in [0, 1], origin top-left.
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import heapq

AXIS_FOR_ORIENTATION = {"portrait": "top_to_bottom", "landscape": "left_to_right"}


def label_text_width(label: str, limits: dict) -> float:
    cjk = float(limits["layout_char_w_cjk"])
    ascii_w = float(limits["layout_char_w_ascii"])
    total = 0.0
    for ch in str(label or ""):
        total += cjk if ord(ch) > 127 else ascii_w
    return total


def _rect_overlap_area(a, b) -> float:
    x0 = max(a[0], b[0])
    y0 = max(a[1], b[1])
    x1 = min(a[2], b[2])
    y1 = min(a[3], b[3])
    if x1 <= x0 or y1 <= y0:
        return 0.0
    return (x1 - x0) * (y1 - y0)


def _rect_area(a) -> float:
    return max(0.0, a[2] - a[0]) * max(0.0, a[3] - a[1])


def _find_overlaps(rects: dict, tolerance: float) -> list:
    ids = sorted(rects)
    overlaps = []
    for i in range(len(ids)):
        for j in range(i + 1, len(ids)):
            a, b = rects[ids[i]], rects[ids[j]]
            area = _rect_overlap_area(a, b)
            if area <= 0.0:
                continue
            denom = max(1e-9, min(_rect_area(a), _rect_area(b)))
            if (area / denom) > tolerance:
                overlaps.append([ids[i], ids[j]])
    return overlaps


def _layer_nodes(nodes, edges):
    """Return (layers: list[list[str]], cycle_detected: bool)."""
    ids = [n["id"] for n in nodes]
    idset = set(ids)
    out_adj = {i: [] for i in ids}
    indeg = {i: 0 for i in ids}
    for e in edges:
        if e.get("direction") != "directed":
            continue
        s, t = e.get("source"), e.get("target")
        if s in idset and t in idset and s != t:
            out_adj[s].append(t)
            indeg[t] += 1
    layer = {i: 0 for i in ids}
    ready = [(0, i) for i in ids if indeg[i] == 0]
    heapq.heapify(ready)
    processed = set()
    while ready:
        lv, u = heapq.heappop(ready)
        if u in processed:
            continue
        processed.add(u)
        layer[u] = max(layer[u], lv)
        for v in sorted(out_adj[u]):
            indeg[v] -= 1
            nxt = layer[u] + 1
            if indeg[v] == 0:
                heapq.heappush(ready, (max(layer[v], nxt), v))
            else:
                layer[v] = max(layer[v], nxt)
    remaining = [i for i in ids if i not in processed]
    cycle = bool(remaining)
    if remaining:
        extra = max(layer.values(), default=-1) + 1
        for i in sorted(remaining):
            layer[i] = extra
    max_layer = max(layer.values()) if layer else 0
    layers = []
    for lv in range(max_layer + 1):
        members = [i for i in ids if layer[i] == lv]
        if members:
            layers.append(members)
    return layers, cycle


def compute_layout(nodes, edges, orientation: str, limits: dict) -> dict:
    """Deterministic layout plan. nodes: [{id,label}], edges: normalised edges."""
    orientation = orientation if orientation in AXIS_FOR_ORIENTATION else "landscape"
    axis = AXIS_FOR_ORIENTATION[orientation]
    clean_nodes = []
    for n in sorted(nodes, key=lambda x: str(x.get("id", ""))):
        nid = str(n.get("id", ""))
        if not nid:
            continue
        clean_nodes.append({"id": nid, "label": str(n.get("label", nid) or nid)})
    if not clean_nodes:
        return {"orientation": orientation, "axis": axis, "layers": [],
                "cycle_detected": False, "passes_used": 0, "box_scale": 0.0,
                "clamped_to_cell": False, "nodes": [], "overlaps": [],
                "overlap_count": 0,
                "metrics": {"node_count": 0, "edge_count": len(edges),
                            "overlap_count": 0, "layer_count": 0,
                            "divergence_max": 0}}
    layers, cycle = _layer_nodes(clean_nodes, edges)
    labels = {n["id"]: n["label"] for n in clean_nodes}
    m = float(limits["layout_margin"])
    area = max(0.05, 1.0 - 2.0 * m)
    min_w = float(limits["layout_node_min_w"])
    min_h = float(limits["layout_node_min_h"])
    max_w = float(limits["layout_node_max_w"])
    pad_w = float(limits["layout_label_pad_w"])
    max_passes = int(limits["layout_max_passes"])
    min_scale = float(limits["layout_min_box_scale"])
    tol = float(limits["layout_overlap_tolerance_frac"])
    fill_max = float(limits["layout_node_fill_max"])

    neighbor_map = {n["id"]: set() for n in clean_nodes}
    for e in edges:
        s, t = e.get("source"), e.get("target")
        if s in neighbor_map and t in neighbor_map and s != t:
            neighbor_map[s].add(t)
            neighbor_map[t].add(s)

    slot_of = {}
    ordered_layers = []
    for li, members in enumerate(layers):
        def sort_key(nid, li=li):
            prior = [slot_of[w] for w in neighbor_map[nid] if w in slot_of]
            bary = sum(prior) / float(len(prior)) if prior else 0.5
            return (round(bary, 6), nid)
        ordered = sorted(members, key=sort_key)
        ordered_layers.append(ordered)
        for si, nid in enumerate(ordered):
            slot_of[nid] = si

    base_w = {}
    base_h = {}
    for n in clean_nodes:
        tw = label_text_width(labels[n["id"]], limits)
        base_w[n["id"]] = max(min_w, min(max_w, tw + pad_w))
        base_h[n["id"]] = min_h

    def build_rects(scale: float, clamp_cell: bool):
        rects = {}
        n_layers = len(ordered_layers)
        for li, ordered in enumerate(ordered_layers):
            n_cross = len(ordered)
            main_center = m + (li + 0.5) * area / n_layers
            cell_main = area / n_layers
            cell_cross = area / max(1, n_cross)
            for si, nid in enumerate(ordered):
                cross_center = m + (si + 0.5) * area / max(1, n_cross)
                bw = base_w[nid] * scale
                bh = base_h[nid] * scale
                if clamp_cell:
                    bw = min(bw, cell_cross * fill_max)
                    bh = min(bh, cell_main * fill_max)
                else:
                    bw = min(bw, max_w)
                if axis == "top_to_bottom":
                    cx, cy = cross_center, main_center
                    half_w, half_h = bw / 2.0, bh / 2.0
                else:
                    cx, cy = main_center, cross_center
                    half_w, half_h = bw / 2.0, bh / 2.0
                x0 = round(max(0.0, cx - half_w), 6)
                y0 = round(max(0.0, cy - half_h), 6)
                x1 = round(min(1.0, cx + half_w), 6)
                y1 = round(min(1.0, cy + half_h), 6)
                rects[nid] = [x0, y0, x1, y1]
        return rects

    scale = 1.0
    passes = 0
    rects = build_rects(scale, False)
    overlaps = _find_overlaps(rects, tol)
    clamped = False
    while overlaps and passes < max_passes and scale * 0.9 >= min_scale:
        passes += 1
        scale = round(scale * 0.9, 6)
        rects = build_rects(scale, False)
        overlaps = _find_overlaps(rects, tol)
    if overlaps:
        clamped = True
        rects = build_rects(scale, True)
        overlaps = _find_overlaps(rects, tol)
    if overlaps:
        rects = build_rects(min(scale, min_scale) * 0.99, True)
        overlaps = _find_overlaps(rects, tol)

    divergence = 0.0
    for e in edges:
        s, t = e.get("source"), e.get("target")
        if e.get("direction") != "directed" or s not in rects or t not in rects:
            continue
        cs = ((rects[s][0] + rects[s][2]) / 2.0, (rects[s][1] + rects[s][3]) / 2.0)
        ct = ((rects[t][0] + rects[t][2]) / 2.0, (rects[t][1] + rects[t][3]) / 2.0)
        if axis == "top_to_bottom":
            divergence = max(divergence, ct[1] - cs[1])
        else:
            divergence = max(divergence, ct[0] - cs[0])

    node_rows = []
    layer_of = {}
    for li, ordered in enumerate(ordered_layers):
        for si, nid in enumerate(ordered):
            layer_of[nid] = li
            node_rows.append({
                "id": nid, "label": labels[nid], "rect": rects[nid],
                "layer": li, "slot": si, "box_w": round(rects[nid][2] - rects[nid][0], 6),
                "box_h": round(rects[nid][3] - rects[nid][1], 6),
            })
    node_rows.sort(key=lambda r: r["id"])
    return {
        "orientation": orientation,
        "axis": axis,
        "layers": ordered_layers,
        "cycle_detected": cycle,
        "passes_used": passes,
        "box_scale": round(scale, 6),
        "clamped_to_cell": clamped,
        "nodes": node_rows,
        "overlaps": overlaps,
        "overlap_count": len(overlaps),
        "metrics": {
            "node_count": len(node_rows),
            "edge_count": len(edges),
            "overlap_count": len(overlaps),
            "layer_count": len(ordered_layers),
            "divergence_max": round(divergence, 6),
        },
    }
