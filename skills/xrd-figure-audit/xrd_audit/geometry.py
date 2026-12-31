"""Geometry helpers: panel coordinate recovery, curve evaluation, overlap."""
from __future__ import annotations

import math
import statistics

from .svgdom import local


KNOWN_ID_PATTERNS = (
    "curve-a", "curve-b", "sticks-", "card-", "name-", "plabel-",
    "legend-", "leghandle-", "xtick-a", "xtick-b", "xlabel-a",
    "xlabel-b", "ylabel-a", "ylabel-b", "panel-a", "panel-b",
)


def is_known_element_id(eid):
    return bool(eid) and any(eid.startswith(p) for p in KNOWN_ID_PATTERNS)


class PanelMap:
    def __init__(self, name, xmin, xmax, x_left, x_right, source):
        self.name = name
        self.xmin = float(xmin)
        self.xmax = float(xmax)
        self.x_left = float(x_left)
        self.x_right = float(x_right)
        self.source = source
        self.scale = (self.x_right - self.x_left) / (self.xmax - self.xmin or 1.0)

    def to_x(self, t):
        return self.x_left + (t - self.xmin) * self.scale

    def to_t(self, x):
        return self.xmin + (x - self.x_left) / self.scale if self.scale else self.xmin

    def __repr__(self):
        return (f"PanelMap({self.name}, t=[{self.xmin},{self.xmax}], "
                f"x=[{self.x_left:.2f},{self.x_right:.2f}], src={self.source})")


def _axis_segments(doc):
    """Stroked segments not belonging to audited element groups."""
    segs = []
    for el in doc._iter_shapes():
        eid = doc.nearest_id(el)
        if is_known_element_id(eid):
            continue
        if not doc.shape_visible_stroke(el):
            continue
        s, _ = doc.shape_geometry(el)
        segs.extend(s)
    return segs


def _horizontal_intervals(segs, canvas, min_frac=0.12):
    cx, cy, cw, ch = canvas
    ivs = []
    for x1, y1, x2, y2 in segs:
        if abs(y2 - y1) > max(0.2, 0.002 * ch):
            continue
        L = abs(x2 - x1)
        if L < min_frac * cw:
            continue
        ivs.append((min(x1, x2), max(x1, x2), (y1 + y2) / 2.0))
    # dedupe intervals with close x extents (top/bottom spines)
    uniq = []
    for l, r, y in sorted(ivs, key=lambda t: (-(t[1] - t[0]), t[0])):
        found = False
        for u in uniq:
            if abs(u[0] - l) < max(0.8, 0.005 * cw) and abs(u[1] - r) < max(0.8, 0.005 * cw):
                found = True
                break
        if not found:
            uniq.append((l, r, y))
    uniq = [u for u in uniq if (u[1] - u[0]) > 0.15 * cw]
    uniq.sort(key=lambda t: t[0])
    return [(u[0], u[1]) for u in uniq]


def recover_panels(doc, data):
    panels = {}
    samples = data.get("samples", [])
    axis_segs = _axis_segments(doc)
    intervals = _horizontal_intervals(axis_segs, doc.canvas)

    curve_ext = {}
    for p in ("a", "b"):
        pr = data.get("panels", {}).get(p)
        if pr is None:
            continue
        xs_min, xs_max, centers = [], [], []
        for i in range(1, len(samples) + 1):
            eid = f"curve-{p}{i}"
            _, polys = doc.lines_of_id(eid)
            if not polys:
                continue
            pts = [pt for poly in polys for pt in poly]
            if not pts:
                continue
            xmn = min(q[0] for q in pts)
            xmx = max(q[0] for q in pts)
            xs_min.append(xmn)
            xs_max.append(xmx)
            centers.append((xmn + xmx) / 2.0)
        if xs_min:
            curve_ext[p] = (statistics.median(xs_min), statistics.median(xs_max),
                            statistics.median(centers) if centers else None)

    # assign intervals to panels via curve centres and tick centres
    assignment = {}
    for p in ("a", "b"):
        if p not in curve_ext:
            continue
        center = curve_ext[p][2]
        best = None
        for l, r in intervals:
            if l - 0.05 * (r - l) <= center <= r + 0.05 * (r - l):
                if best is None or (r - l) > (best[1] - best[0]):
                    best = (l, r)
        if best is not None:
            assignment[p] = best
    # ticks can disambiguate / confirm
    for p in ("a", "b"):
        xs = []
        for k in range(1, 30):
            eid = f"xtick-{p}{k}"
            if eid not in doc.by_id:
                continue
            rec = doc.text_rec(eid)
            if rec:
                xs.append(rec.center[0])
        if xs:
            # The raw midpoint of a clipped zoom trace can fall inside the
            # neighbouring axes. Require a unique, well-supported tick interval.
            medx = statistics.median(xs)
            votes = []
            for l,r in intervals:
                pad = .05*(r-l)
                inside = [x for x in xs if l-pad <= x <= r+pad]
                if inside and l-pad <= medx <= r+pad:
                    votes.append((len(inside),(l,r)))
            votes.sort(reverse=True)
            if votes and (len(votes)==1 or votes[0][0]>votes[1][0]):
                count,iv=votes[0]
                if p not in assignment or (len(set(xs))>=3 and count*3>=len(xs)*2):
                    assignment[p]=iv

    # if two intervals and no/partial assignment, use spatial order
    if len(intervals) == 2:
        used = set(assignment.values())
        for p in ("a", "b"):
            if p not in assignment:
                for iv in intervals:
                    if iv not in used:
                        assignment[p] = iv
                        used.add(iv)
                        break

    for p in ("a", "b"):
        pr = data.get("panels", {}).get(p)
        if pr is None:
            continue
        xr = pr.get("x_range")
        if not xr or len(xr) != 2:
            continue
        xmin, xmax = float(xr[0]), float(xr[1])
        chosen = assignment.get(p)
        if chosen is not None and p in curve_ext:
            # sanity: tick centres should not all be outside the interval
            tick_xs = []
            for k in range(1, 30):
                eid = f"xtick-{p}{k}"
                if eid in doc.by_id:
                    rec = doc.text_rec(eid)
                    if rec:
                        tick_xs.append(rec.center[0])
            l, r = chosen
            w = r - l
            inside = [x for x in tick_xs if l - 0.25 * w <= x <= r + 0.25 * w]
            if tick_xs and len(inside) < max(1, len(tick_xs) // 2):
                chosen = None
        if chosen is None and p in curve_ext:
            chosen = (curve_ext[p][0], curve_ext[p][1])
            src = "curve"
        elif chosen is not None:
            src = "axis"
        else:
            continue
        panels[p] = PanelMap(p, xmin, xmax, chosen[0], chosen[1], src)
    return panels, axis_segs


# ---------------------------------------------------------------------------
# curve evaluation
# ---------------------------------------------------------------------------
def polyline_bbox(poly):
    xs = [p[0] for p in poly]
    ys = [p[1] for p in poly]
    return min(xs), min(ys), max(xs), max(ys)


def longest_polyline(polys):
    if not polys:
        return None
    return max(polys, key=lambda sp: len(sp))


def y_at_x(poly, x):
    """Interpolate y on a polyline (points need not be sorted; segments all tested)."""
    if not poly:
        return None
    best = None
    for (x1, y1), (x2, y2) in zip(poly[:-1], poly[1:]):
        if x1 == x2:
            if abs(x - x1) < 1e-9:
                y = min(y1, y2)
                best = y if best is None else min(best, y)
            continue
        lo, hi = (x1, x2) if x1 < x2 else (x2, x1)
        if lo - 1e-9 <= x <= hi + 1e-9:
            t = (x - x1) / (x2 - x1)
            y = y1 + t * (y2 - y1)
            best = y if best is None else min(best, y)
    if best is None:
        # clamp to nearest endpoint
        nearest = min(poly, key=lambda p: abs(p[0] - x))
        return nearest[1]
    return best


def min_y_in_window(poly, x_lo, x_hi):
    ys = []
    pts = sorted(poly, key=lambda p: p[0])
    for x, y in pts:
        if x_lo <= x <= x_hi:
            ys.append(y)
    # include interpolated boundary values
    for xb in (x_lo, x_hi):
        y = y_at_x(poly, xb)
        if y is not None:
            ys.append(y)
    return min(ys) if ys else None


def right_end(poly):
    """(x, y) of the curve's right-most point (max x, min y among ties)."""
    if not poly:
        return None
    mx = max(p[0] for p in poly)
    ys = [p[1] for p in poly if abs(p[0] - mx) < 1e-6]
    return mx, (min(ys) if ys else poly[-1][1])


# ---------------------------------------------------------------------------
# overlap geometry
# ---------------------------------------------------------------------------
def shrink_box(box, m):
    x0, y0, x1, y1 = box
    x0 += m; y0 += m; x1 -= m; y1 -= m
    if x1 <= x0:
        x0 = (box[0] + box[2]) / 2.0
        x1 = x0
    if y1 <= y0:
        y0 = (box[1] + box[3]) / 2.0
        y1 = y0
    return x0, y0, x1, y1


def boxes_overlap(a, b):
    ox = min(a[2], b[2]) - max(a[0], b[0])
    oy = min(a[3], b[3]) - max(a[1], b[1])
    return ox > 0 and oy > 0, max(0.0, ox), max(0.0, oy)


def seg_hits_box(seg, box):
    x1, y1, x2, y2 = seg
    bx0, by0, bx1, by1 = box
    if bx1 <= bx0 or by1 <= by0:
        return False
    # quick reject
    if max(x1, x2) < bx0 or min(x1, x2) > bx1 or max(y1, y2) < by0 or min(y1, y2) > by1:
        return False
    # endpoint inside
    if (bx0 <= x1 <= bx1 and by0 <= y1 <= by1) or (bx0 <= x2 <= bx1 and by0 <= y2 <= by1):
        return True
    # segment intersects any of the 4 box edges
    edges = [
        (bx0, by0, bx1, by0), (bx1, by0, bx1, by1),
        (bx1, by1, bx0, by1), (bx0, by1, bx0, by0),
    ]
    for e in edges:
        if _seg_seg_intersect(seg, e):
            return True
    return False


def _orient(ax, ay, bx, by, cx, cy):
    v = (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)
    if abs(v) < 1e-12:
        return 0
    return 1 if v > 0 else -1


def _on_seg(ax, ay, bx, by, cx, cy):
    return (min(ax, bx) - 1e-9 <= cx <= max(ax, bx) + 1e-9
            and min(ay, by) - 1e-9 <= cy <= max(ay, by) + 1e-9)


def _seg_seg_intersect(s1, s2):
    ax, ay, bx, by = s1
    cx, cy, dx, dy = s2
    o1 = _orient(ax, ay, bx, by, cx, cy)
    o2 = _orient(ax, ay, bx, by, dx, dy)
    o3 = _orient(cx, cy, dx, dy, ax, ay)
    o4 = _orient(cx, cy, dx, dy, bx, by)
    if o1 != o2 and o3 != o4:
        return True
    if o1 == 0 and _on_seg(ax, ay, bx, by, cx, cy):
        return True
    if o2 == 0 and _on_seg(ax, ay, bx, by, dx, dy):
        return True
    if o3 == 0 and _on_seg(cx, cy, dx, dy, ax, ay):
        return True
    if o4 == 0 and _on_seg(cx, cy, dx, dy, bx, by):
        return True
    return False


def box_inside_canvas(box, canvas, tol=0.0):
    cx, cy, cw, ch = canvas
    return (box[0] >= cx - tol and box[1] >= cy - tol
            and box[2] <= cx + cw + tol and box[3] <= cy + ch + tol)


# ---------------------------------------------------------------------------
# clipping helpers (curve paths may extend beyond the visible panel)
# ---------------------------------------------------------------------------
def clip_segment(x1, y1, x2, y2, rect):
    """Liang-Barsky segment clip. rect=(xmin, ymin, xmax, ymax)."""
    xmin, ymin, xmax, ymax = rect
    dx, dy = x2 - x1, y2 - y1
    p = [-dx, dx, -dy, dy]
    q = [x1 - xmin, xmax - x1, y1 - ymin, ymax - y1]
    u1, u2 = 0.0, 1.0
    for pi, qi in zip(p, q):
        if abs(pi) < 1e-15:
            if qi < 0:
                return None
            continue
        t = qi / pi
        if pi < 0:
            if t > u2:
                return None
            if t > u1:
                u1 = t
        else:
            if t < u1:
                return None
            if t < u2:
                u2 = t
    ax = x1 + u1 * dx
    ay = y1 + u1 * dy
    bx = x1 + u2 * dx
    by = y1 + u2 * dy
    return (ax, ay, bx, by)


def clip_polyline(poly, rect):
    """Return ordered points of a polyline clipped to rect."""
    if not poly or len(poly) < 2:
        return []
    out = []
    for (x1, y1), (x2, y2) in zip(poly[:-1], poly[1:]):
        seg = clip_segment(x1, y1, x2, y2, rect)
        if seg is None:
            continue
        ax, ay, bx, by = seg
        if not out or abs(out[-1][0] - ax) > 1e-7 or abs(out[-1][1] - ay) > 1e-7:
            out.append((ax, ay))
        out.append((bx, by))
    return out
