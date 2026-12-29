"""SVG document model for the XRD figure audit.

Pure geometry / DOM helpers: transforms, path parsing, text boxes, colours.
Only stdlib + Pillow (optional, for metrics) are required here.
"""
from __future__ import annotations

import math
import re
from lxml import etree

from . import textmetrics as tm

SKIP_TAGS = {
    "defs", "clippath", "mask", "symbol", "marker", "pattern",
    "lineargradient", "radialgradient", "style", "metadata", "title",
    "desc", "namedview", "filter", "script",
}
SHAPE_TAGS = {"path", "line", "polyline", "polygon", "rect", "circle", "ellipse"}

NUM_RE = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"


def local(tag):
    if not isinstance(tag, str):
        return ""
    return tag.rsplit("}", 1)[-1].lower()


# ---------------------------------------------------------------------------
# matrices: (a, b, c, d, e, f) with x' = a*x + c*y + e ; y' = b*x + d*y + f
# ---------------------------------------------------------------------------
IDENT = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def mat_mul(m2, m1):
    """Return m2 * m1 (apply m1 first, then m2)."""
    a2, b2, c2, d2, e2, f2 = m2
    a1, b1, c1, d1, e1, f1 = m1
    return (
        a2 * a1 + c2 * b1,
        b2 * a1 + d2 * b1,
        a2 * c1 + c2 * d1,
        b2 * c1 + d2 * d1,
        a2 * e1 + c2 * f1 + e2,
        b2 * e1 + d2 * f1 + f2,
    )


def mat_inv(m):
    a, b, c, d, e, f = m
    det = a * d - b * c
    if abs(det) < 1e-15:
        return IDENT
    ia, ib, ic, id_ = d / det, -b / det, -c / det, a / det
    ie = -(ia * e + ic * f)
    if_ = -(ib * e + id_ * f)
    return (ia, ib, ic, id_, ie, if_)


def mat_point(m, x, y):
    a, b, c, d, e, f = m
    return (a * x + c * y + e, b * x + d * y + f)


def mat_scale(m):
    return math.sqrt(abs(m[0] * m[3] - m[1] * m[2])) or 1.0


_TRANS_RE = re.compile(r"(matrix|translate|scale|rotate|skewX|skewY)\s*\(([^)]*)\)", re.I)


def parse_transform(s):
    m = IDENT
    if not s:
        return m
    for name, arg in _TRANS_RE.findall(s):
        vals = [float(v) for v in re.findall(NUM_RE, arg)]
        name = name.lower()
        if name == "matrix" and len(vals) >= 6:
            t = tuple(vals[:6])
        elif name == "translate":
            tx = vals[0] if vals else 0.0
            ty = vals[1] if len(vals) > 1 else 0.0
            t = (1.0, 0.0, 0.0, 1.0, tx, ty)
        elif name == "scale":
            sx = vals[0] if vals else 1.0
            sy = vals[1] if len(vals) > 1 else sx
            t = (sx, 0.0, 0.0, sy, 0.0, 0.0)
        elif name == "rotate":
            ang = math.radians(vals[0] if vals else 0.0)
            ca, sa = math.cos(ang), math.sin(ang)
            r = (ca, sa, -sa, ca, 0.0, 0.0)
            if len(vals) >= 3:
                cx, cy = vals[1], vals[2]
                t1 = (1.0, 0.0, 0.0, 1.0, cx, cy)
                t2 = (1.0, 0.0, 0.0, 1.0, -cx, -cy)
                t = mat_mul(t1, mat_mul(r, t2))
            else:
                t = r
        elif name == "skewx":
            t = (1.0, 0.0, math.tan(math.radians(vals[0] if vals else 0.0)), 1.0, 0.0, 0.0)
        elif name == "skewy":
            t = (1.0, math.tan(math.radians(vals[0] if vals else 0.0)), 0.0, 1.0, 0.0, 0.0)
        else:
            continue
        m = mat_mul(m, t)
    return m


# ---------------------------------------------------------------------------
# path data
# ---------------------------------------------------------------------------
_PATH_TOKEN_RE = re.compile(r"[MmLlHhVvCcSsQqTtAaZz]|" + NUM_RE)


def parse_path_points(d):
    """Parse SVG path data into a list of absolute polylines (local coords).

    Cubic/quadratic segments are sampled; arcs fall back to their endpoint.
    """
    tokens = _PATH_TOKEN_RE.findall(d or "")
    i = 0
    n = len(tokens)
    subpaths = []
    cur = []
    cx = cy = 0.0
    sx = sy = 0.0
    last_ctrl = None
    last_cmd = ""

    def num():
        nonlocal i
        v = float(tokens[i])
        i += 1
        return v

    def flush(close=False):
        nonlocal cur
        if cur:
            if close and (cur[-1] != cur[0]):
                cur.append(cur[0])
            subpaths.append(cur)
        cur = []

    cmd = None
    while i < n:
        tok = tokens[i]
        if re.match(r"^[A-Za-z]$", tok):
            cmd = tok
            i += 1
            if cmd in "Zz":
                flush(close=True)
                cx, cy = sx, sy
                last_ctrl = None
                last_cmd = cmd
                continue
        elif cmd is None:
            i += 1
            continue
        # implicit repetition of command (M -> L)
        c = cmd
        rel = c.islower()
        C = c.upper()
        if C == "M":
            if i + 1 >= n:
                break
            x, y = num(), num()
            if rel:
                x += cx
                y += cy
            flush()
            cx, cy = x, y
            sx, sy = x, y
            cur = [(cx, cy)]
            last_ctrl = None
            cmd = "l" if rel else "L"
        elif C == "L":
            if i + 1 >= n:
                break
            x, y = num(), num()
            if rel:
                x += cx
                y += cy
            cx, cy = x, y
            cur.append((cx, cy))
            last_ctrl = None
        elif C == "H":
            x = num()
            if rel:
                x += cx
            cx = x
            cur.append((cx, cy))
            last_ctrl = None
        elif C == "V":
            y = num()
            if rel:
                y += cy
            cy = y
            cur.append((cx, cy))
            last_ctrl = None
        elif C in ("C", "S", "Q", "T"):
            if C == "C":
                if i + 5 >= n:
                    break
                x1, y1, x2, y2, x, y = (num() for _ in range(6))
                if rel:
                    x1 += cx; y1 += cy; x2 += cx; y2 += cy; x += cx; y += cy
                p0 = (cx, cy)
                for k in range(1, 9):
                    t = k / 8.0
                    mt = 1 - t
                    px = mt**3 * p0[0] + 3 * mt**2 * t * x1 + 3 * mt * t**2 * x2 + t**3 * x
                    py = mt**3 * p0[1] + 3 * mt**2 * t * y1 + 3 * mt * t**2 * y2 + t**3 * y
                    cur.append((px, py))
                last_ctrl = (x2, y2)
                cx, cy = x, y
            elif C == "S":
                if i + 3 >= n:
                    break
                x2, y2, x, y = (num() for _ in range(4))
                if rel:
                    x2 += cx; y2 += cy; x += cx; y += cy
                if last_ctrl is not None and last_cmd.upper() in ("C", "S"):
                    x1, y1 = 2 * cx - last_ctrl[0], 2 * cy - last_ctrl[1]
                else:
                    x1, y1 = cx, cy
                p0 = (cx, cy)
                for k in range(1, 9):
                    t = k / 8.0
                    mt = 1 - t
                    px = mt**3 * p0[0] + 3 * mt**2 * t * x1 + 3 * mt * t**2 * x2 + t**3 * x
                    py = mt**3 * p0[1] + 3 * mt**2 * t * y1 + 3 * mt * t**2 * y2 + t**3 * y
                    cur.append((px, py))
                last_ctrl = (x2, y2)
                cx, cy = x, y
            elif C == "Q":
                if i + 3 >= n:
                    break
                x1, y1, x, y = (num() for _ in range(4))
                if rel:
                    x1 += cx; y1 += cy; x += cx; y += cy
                p0 = (cx, cy)
                for k in range(1, 9):
                    t = k / 8.0
                    mt = 1 - t
                    px = mt * mt * p0[0] + 2 * mt * t * x1 + t * t * x
                    py = mt * mt * p0[1] + 2 * mt * t * y1 + t * t * y
                    cur.append((px, py))
                last_ctrl = (x1, y1)
                cx, cy = x, y
            else:  # T
                if i + 1 >= n:
                    break
                x, y = num(), num()
                if rel:
                    x += cx; y += cy
                if last_ctrl is not None and last_cmd.upper() in ("Q", "T"):
                    x1, y1 = 2 * cx - last_ctrl[0], 2 * cy - last_ctrl[1]
                else:
                    x1, y1 = cx, cy
                p0 = (cx, cy)
                for k in range(1, 9):
                    t = k / 8.0
                    mt = 1 - t
                    px = mt * mt * p0[0] + 2 * mt * t * x1 + t * t * x
                    py = mt * mt * p0[1] + 2 * mt * t * y1 + t * t * y
                    cur.append((px, py))
                last_ctrl = (x1, y1)
                cx, cy = x, y
        elif C == "A":
            if i + 6 >= n:
                break
            rx, ry, rot, laf, sf, x, y = (num() for _ in range(7))
            if rel:
                x += cx; y += cy
            cx, cy = x, y
            cur.append((cx, cy))
            last_ctrl = None
        else:
            i += 1
        last_cmd = c
    flush()
    return subpaths


def fmt_num(v):
    if abs(v) < 1e-9:
        return "0"
    s = f"{v:.6g}"
    if "e" in s or "E" in s:
        s = f"{v:.6f}".rstrip("0").rstrip(".")
    return s


def points_to_path(subpaths):
    parts = []
    for sp in subpaths:
        if not sp:
            continue
        pts = sp if len(sp) < 2 else sp
        parts.append("M " + " L ".join(f"{fmt_num(x)},{fmt_num(y)}" for x, y in pts))
    return " ".join(parts)


# ---------------------------------------------------------------------------
# lengths / colours
# ---------------------------------------------------------------------------
def _float_prefix(s):
    if s is None:
        return None
    m = re.match(r"\s*(" + NUM_RE + ")", str(s))
    return float(m.group(1)) if m else None


def length_to_user(s, default=0.0):
    """Parse an SVG length into user units (CSS 96 dpi conventions)."""
    if s is None:
        return default
    m = re.match(r"\s*(" + NUM_RE + r")\s*([a-zA-Z%]*)", str(s))
    if not m:
        return default
    v = float(m.group(1))
    u = m.group(2).lower()
    if u in ("", "px"):
        return v
    if u == "pt":
        return v * 96.0 / 72.0
    if u == "pc":
        return v * 16.0
    if u == "in":
        return v * 96.0
    if u == "cm":
        return v * 96.0 / 2.54
    if u == "mm":
        return v * 96.0 / 25.4
    return v


def length_to_pt(s, default=None):
    if s is None:
        return default
    m = re.match(r"\s*(" + NUM_RE + r")\s*([a-zA-Z%]*)", str(s))
    if not m:
        return default
    v = float(m.group(1))
    u = m.group(2).lower()
    if u == "cm":
        return v / 2.54 * 72.0
    if u == "mm":
        return v / 25.4 * 72.0
    if u == "in":
        return v * 72.0
    if u == "pt":
        return v
    if u == "pc":
        return v * 12.0
    return v * 0.75  # px / unitless -> CSS px at 96 dpi


def style_dict(el):
    out = {}
    st = el.get("style")
    if st:
        for part in st.split(";"):
            if ":" in part:
                k, v = part.split(":", 1)
                out[k.strip().lower()] = v.strip()
    return out


def set_style_prop(el, prop, value):
    st = el.get("style")
    if st is None:
        return False
    changed = False
    parts = []
    found = False
    for part in st.split(";"):
        if ":" in part:
            k, v = part.split(":", 1)
            if k.strip().lower() == prop:
                parts.append(f"{k.strip()}: {value}")
                found = True
                changed = True
                continue
        parts.append(part.strip())
    if found:
        el.set("style", "; ".join(p for p in parts if p))
        return changed
    return False


def computed_prop(el, prop):
    """Inherited presentation property (style wins over attribute)."""
    node = el
    while node is not None:
        sd = style_dict(node)
        if prop in sd:
            return sd[prop]
        if node.get(prop) is not None:
            return node.get(prop)
        node = node.getparent()
    return None


_NAMED = {
    "black": "#000000", "white": "#ffffff", "red": "#ff0000", "green": "#008000",
    "blue": "#0000ff", "yellow": "#ffff00", "cyan": "#00ffff", "magenta": "#ff00ff",
    "gray": "#808080", "grey": "#808080", "orange": "#ffa500", "purple": "#800080",
    "brown": "#a52a2a", "pink": "#ffc0cb", "navy": "#000080", "teal": "#008080",
    "olive": "#808000", "maroon": "#800000", "lime": "#00ff00", "silver": "#c0c0c0",
    "darkblue": "#00008b", "darkred": "#8b0000", "darkgreen": "#006400",
    "darkorange": "#ff8c00", "darkviolet": "#9400d3", "dimgray": "#696969",
    "darkgray": "#a9a9a9", "lightgray": "#d3d3d3", "lightgrey": "#d3d3d3",
}


def parse_color(raw):
    if raw is None:
        return None
    s = raw.strip().lower()
    if not s or s in ("none", "transparent", "inherit", "currentcolor", "initial"):
        return None
    if s.startswith("url("):
        return None
    m = re.match(r"rgba?\(([^)]+)\)", s)
    if m:
        parts = [p.strip() for p in re.split(r"[,\s/]+", m.group(1)) if p.strip()]
        try:
            vals = []
            for p in parts[:3]:
                if p.endswith("%"):
                    vals.append(int(round(float(p[:-1]) * 2.55)))
                else:
                    vals.append(int(round(float(p))))
            return "#{:02x}{:02x}{:02x}".format(*vals)
        except Exception:
            return None
    if s in _NAMED:
        return _NAMED[s]
    m = re.match(r"#([0-9a-f]{3,8})$", s)
    if m:
        h = m.group(1)
        if len(h) == 3:
            h = "".join(c * 2 for c in h)
        elif len(h) == 4:
            h = "".join(c * 2 for c in h[:3])
        elif len(h) >= 6:
            h = h[:6]
        return "#" + h
    return None


# ---------------------------------------------------------------------------
# document
# ---------------------------------------------------------------------------
class TextRec:
    __slots__ = (
        "id", "el", "visual", "raw_anchor", "anchor", "ctm", "scale",
        "size_pt", "size_user", "raw_font_size", "font_owner", "pts",
        "bbox", "center", "poly", "fill", "font_family",
    )

    def __init__(self, **kw):
        for k in self.__slots__:
            setattr(self, k, kw.get(k))


class Doc:
    def __init__(self, path, data_width_cm=None):
        parser = etree.XMLParser(remove_blank_text=False, recover=False, resolve_entities=False, load_dtd=False, no_network=True)
        self.tree = etree.parse(str(path), parser)
        self.root = self.tree.getroot()
        for node in self.root.iter():
            if local(node.tag) in ('script', 'image', 'foreignobject'):
                raise ValueError('Unsupported non-template element')
            for key, value in node.attrib.items():
                if local(key).startswith('on') or (local(key)=='href' and not value.startswith('#')):
                    raise ValueError('Template must contain only local references')
        self.raw_bytes = open(path, "rb").read()
        self.parents = {}
        for p in self.root.iter():
            for c in p:
                if isinstance(c.tag, str):
                    self.parents[c] = p
        self.by_id = {}
        for el in self.root.iter():
            if not isinstance(el.tag, str):
                continue
            eid = el.get("id")
            if eid and eid not in self.by_id:
                self.by_id[eid] = el

        # root geometry
        vb = self.root.get("viewBox")
        self.viewbox = None
        if vb:
            vals = [float(v) for v in re.findall(NUM_RE, vb)]
            if len(vals) == 4 and vals[2] > 0 and vals[3] > 0:
                self.viewbox = tuple(vals)
        w_attr = self.root.get("width")
        h_attr = self.root.get("height")
        if self.viewbox:
            self.canvas = self.viewbox
        else:
            self.canvas = (0.0, 0.0, length_to_user(w_attr, 100.0), length_to_user(h_attr, 100.0))
        width_pt = length_to_pt(w_attr)
        if width_pt is None or width_pt <= 0:
            if data_width_cm:
                width_pt = float(data_width_cm) / 2.54 * 72.0
            else:
                width_pt = self.canvas[2]
        self.width_pt = width_pt
        self.pt_per_unit = width_pt / self.canvas[2] if self.canvas[2] else 1.0
        self.root_per_pt = 1.0 / self.pt_per_unit if self.pt_per_unit else 1.0
        self.width_cm = width_pt / 72.0 * 2.54
        self._ctm_cache = {}
        self._text_cache = {}
        self._shape_cache = None

    # -- hierarchy helpers -------------------------------------------------
    def parent(self, el):
        return self.parents.get(el)

    def is_descendant(self, el, ancestor):
        node = el
        while node is not None:
            if node is ancestor:
                return True
            node = self.parents.get(node)
        return False

    def ctm(self, el):
        if el in self._ctm_cache:
            return self._ctm_cache[el]
        chain = []
        node = el
        while node is not None:
            chain.append(node)
            node = self.parents.get(node)
        m = IDENT
        for node in reversed(chain):
            t = node.get("transform")
            if t:
                m = mat_mul(m, parse_transform(t))
        if not isinstance(el.tag, str) or local(el.tag) != "svg":
            # root <svg> x/y are not transforms in root coordinates
            pass
        self._ctm_cache[el] = m
        return m

    def nearest_id(self, el):
        node = el
        while node is not None and node is not self.root:
            eid = node.get("id")
            if eid:
                return eid
            node = self.parents.get(node)
        return None

    # -- shapes -------------------------------------------------------------
    def _iter_shapes(self):
        if self._shape_cache is not None:
            return self._shape_cache
        out = []
        for el in self.root.iter():
            if not isinstance(el.tag, str):
                continue
            tag = local(el.tag)
            if tag in SKIP_TAGS:
                continue
            if tag not in SHAPE_TAGS:
                continue
            # skip if inside defs/clipPath etc.
            node = el
            skip = False
            while node is not None:
                if local(node.tag) in SKIP_TAGS:
                    skip = True
                    break
                node = self.parents.get(node)
            if skip:
                continue
            out.append(el)
        self._shape_cache = out
        return out

    def shape_geometry(self, el):
        """Return (segments, polylines) in root coordinates for a shape."""
        tag = local(el.tag)
        ctm = self.ctm(el)
        polylines = []
        if tag == "line":
            x1 = length_to_user(el.get("x1"), 0.0)
            y1 = length_to_user(el.get("y1"), 0.0)
            x2 = length_to_user(el.get("x2"), 0.0)
            y2 = length_to_user(el.get("y2"), 0.0)
            polylines.append([mat_point(ctm, x1, y1), mat_point(ctm, x2, y2)])
        elif tag in ("polyline", "polygon"):
            nums = [float(v) for v in re.findall(NUM_RE, el.get("points", ""))]
            pts = [mat_point(ctm, nums[i], nums[i + 1]) for i in range(0, len(nums) - 1, 2)]
            if tag == "polygon" and pts:
                pts.append(pts[0])
            polylines.append(pts)
        elif tag == "path":
            for sp in parse_path_points(el.get("d", "")):
                polylines.append([mat_point(ctm, x, y) for x, y in sp])
        elif tag == "rect":
            x = length_to_user(el.get("x"), 0.0)
            y = length_to_user(el.get("y"), 0.0)
            w = length_to_user(el.get("width"), 0.0)
            h = length_to_user(el.get("height"), 0.0)
            pts = [(x, y), (x + w, y), (x + w, y + h), (x, y + h), (x, y)]
            polylines.append([mat_point(ctm, px, py) for px, py in pts])
        elif tag in ("circle", "ellipse"):
            cx = length_to_user(el.get("cx"), 0.0)
            cy = length_to_user(el.get("cy"), 0.0)
            if tag == "circle":
                rx = ry = length_to_user(el.get("r"), 0.0)
            else:
                rx = length_to_user(el.get("rx"), 0.0)
                ry = length_to_user(el.get("ry"), 0.0)
            pts = []
            for k in range(25):
                a = 2 * math.pi * k / 24
                pts.append(mat_point(ctm, cx + rx * math.cos(a), cy + ry * math.sin(a)))
            polylines.append(pts)
        segments = []
        for pts in polylines:
            for a, b in zip(pts[:-1], pts[1:]):
                segments.append((a[0], a[1], b[0], b[1]))
        return segments, polylines

    def shape_visible_stroke(self, el):
        """Whether a shape contributes a visible stroked line."""
        if local(el.tag) == "rect":
            # background rectangles without explicit stroke are not lines
            pass
        stroke = computed_prop(el, "stroke")
        if stroke is None:
            # default stroke is none
            return False
        if parse_color(stroke) is None:
            return False
        sw = computed_prop(el, "stroke-width")
        if sw is not None:
            try:
                if float(re.match(NUM_RE, sw).group(0)) <= 0:
                    return False
            except Exception:
                pass
        op = computed_prop(el, "opacity")
        if op is not None:
            try:
                if float(op) <= 0.01:
                    return False
            except Exception:
                pass
        return True

    def stroke_color(self, el):
        return parse_color(computed_prop(el, "stroke"))

    def fill_color(self, el):
        raw = computed_prop(el, "fill")
        if raw is None:
            # SVG default fill is black; text without an explicit fill inherits it.
            return "#000000"
        return parse_color(raw)

    # -- shapes inside an element id ---------------------------------------
    def shapes_in(self, id_or_el):
        el = self.by_id.get(id_or_el) if isinstance(id_or_el, str) else id_or_el
        if el is None:
            return []
        out = []
        for node in el.iter():
            if not isinstance(node.tag, str):
                continue
            if local(node.tag) in SHAPE_TAGS:
                out.append(node)
        return out

    def lines_of_id(self, eid):
        """All polylines / segments under an id group (root coords)."""
        el = self.by_id.get(eid)
        if el is None:
            return [], []
        segs, polys = [], []
        for sh in self.shapes_in(el):
            s, p = self.shape_geometry(sh)
            segs.extend(s)
            polys.extend(p)
        return segs, polys

    def stroke_colors_of_id(self, eid):
        el = self.by_id.get(eid)
        if el is None:
            return []
        cols = []
        for sh in self.shapes_in(el):
            c = self.stroke_color(sh)
            if c:
                cols.append(c)
        return cols

    def fill_colors_of_id(self, eid):
        el = self.by_id.get(eid)
        if el is None:
            return []
        cols = []
        if local(el.tag) == "text":
            c = self.fill_color(el)
            if c:
                cols.append(c)
        for node in el.iter():
            if isinstance(node.tag, str) and local(node.tag) == "text":
                c = self.fill_color(node)
                if c:
                    cols.append(c)
        return cols

    # -- text ---------------------------------------------------------------
    def text_el_of(self, eid):
        el = self.by_id.get(eid)
        if el is None:
            return None
        if local(el.tag) == "text":
            return el
        for node in el.iter():
            if isinstance(node.tag, str) and local(node.tag) == "text":
                return node
        return None

    def _is_sub_tspan(self, node, parent_size):
        sd = style_dict(node)
        for prop in ("baseline-shift", "vertical-align"):
            val = sd.get(prop, node.get(prop))
            if val:
                v = str(val).strip().lower()
                if v in ("sub", "subscript") or v.startswith("sub"):
                    return True
                if v in ("super", "superscript"):
                    return "super"
        dy = node.get("dy")
        if dy is not None:
            try:
                dyv = float(re.match(r"\s*(" + NUM_RE + ")", dy).group(1))
            except Exception:
                dyv = 0.0
            fs = node.get("font-size") or style_dict(node).get("font-size")
            smaller = False
            try:
                fsv = float(re.match(r"\s*(" + NUM_RE + ")", str(fs)).group(1)) if fs else parent_size
                if parent_size and fsv < parent_size * 0.92:
                    smaller = True
            except Exception:
                pass
            if dyv > 0 and (smaller or dyv < parent_size * 0.6):
                return True
            if dyv < 0 and smaller:
                return "super"
        return False

    def visual_text(self, text_el):
        parts = []

        def conv(s, mode):
            if mode is True:
                return tm.to_subscript(s)
            if mode == "super":
                return s
            return s

        def walk(node, mode):
            if node.text:
                parts.append(conv(node.text, mode))
            for ch in node:
                if not isinstance(ch.tag, str):
                    if ch.tail:
                        parts.append(conv(ch.tail, mode))
                    continue
                tag = local(ch.tag)
                if tag == "tspan":
                    try:
                        psize = float(re.match(r"\s*(" + NUM_RE + ")", str(
                            computed_prop(node, "font-size") or "1")).group(1))
                    except Exception:
                        psize = 1.0
                    sub = self._is_sub_tspan(ch, psize)
                    walk(ch, sub if sub else mode)
                elif tag in ("title", "desc"):
                    pass
                else:
                    walk(ch, mode)
                if ch.tail:
                    parts.append(conv(ch.tail, mode))

        walk(text_el, False)
        return "".join(parts)

    def text_rec(self, eid, canvas=False, fresh=False):
        key = (eid, canvas)
        if not fresh and key in self._text_cache:
            return self._text_cache[key]
        el = self.by_id.get(eid)
        if el is None:
            return None
        text_el = self.text_el_of(eid)
        if text_el is None:
            return None
        ctm = self.ctm(text_el)
        scale = mat_scale(ctm)
        font_raw = computed_prop(text_el, "font-size")
        if font_raw is None:
            font_raw = "12"
        font_raw = str(font_raw).strip()
        # raw value in local user units
        m = re.match(r"\s*(" + NUM_RE + r")\s*([a-zA-Z%]*)", font_raw)
        if m:
            fv = float(m.group(1))
            fu = m.group(2).lower()
            if fu in ("", "px"):
                fs_local = fv
            elif fu == "pt":
                fs_local = fv * 96.0 / 72.0
            elif fu == "pc":
                fs_local = fv * 16.0
            elif fu == "in":
                fs_local = fv * 96.0
            elif fu == "cm":
                fs_local = fv * 96.0 / 2.54
            elif fu == "mm":
                fs_local = fv * 96.0 / 25.4
            else:
                fs_local = fv
        else:
            fs_local = 12.0
        size_user = fs_local * scale  # root user units
        size_pt = size_user * self.pt_per_unit
        # x / y
        xa = text_el.get("x")
        ya = text_el.get("y")
        if xa is None or ya is None:
            for ch in text_el:
                if isinstance(ch.tag, str) and local(ch.tag) == "tspan":
                    if xa is None and ch.get("x") is not None:
                        xa = ch.get("x")
                    if ya is None and ch.get("y") is not None:
                        ya = ch.get("y")
                    break
        ax = _float_prefix(xa) if xa is not None else 0.0
        ay = _float_prefix(ya) if ya is not None else 0.0
        ax = ax or 0.0
        ay = ay or 0.0
        dx = _float_prefix(text_el.get("dx")) or 0.0
        dy = _float_prefix(text_el.get("dy")) or 0.0
        ax += dx
        ay += dy
        anchor = computed_prop(text_el, "text-anchor")
        anchor = (anchor or "start").strip().lower()
        if anchor not in ("start", "middle", "end"):
            anchor = "start"
        visual = self.visual_text(text_el)
        w_em = tm.measure_width_em(visual)
        w_local = w_em * fs_local
        if anchor == "middle":
            xl = ax - w_local / 2.0
        elif anchor == "end":
            xl = ax - w_local
        else:
            xl = ax
        asc = (tm.ASCENT_EM_CANVAS if canvas else tm.ASCENT_EM) * fs_local
        desc = (tm.DESCENT_EM_CANVAS if canvas else tm.DESCENT_EM) * fs_local
        yt = ay - asc
        yb = ay + desc
        corners = [
            mat_point(ctm, xl, yt), mat_point(ctm, xl + w_local, yt),
            mat_point(ctm, xl + w_local, yb), mat_point(ctm, xl, yb),
        ]
        xs = [p[0] for p in corners]
        ys = [p[1] for p in corners]
        bbox = (min(xs), min(ys), max(xs), max(ys))
        center = ((bbox[0] + bbox[2]) / 2.0, (bbox[1] + bbox[3]) / 2.0)
        rec = TextRec(
            id=eid, el=text_el, visual=visual, raw_anchor=anchor, anchor=anchor,
            ctm=ctm, scale=scale, size_pt=size_pt, size_user=size_user,
            raw_font_size=font_raw, font_owner=text_el, pts=corners, bbox=bbox,
            center=center, poly=corners, fill=self.fill_color(text_el),
            font_family=computed_prop(text_el, "font-family"),
        )
        self._text_cache[key] = rec
        return rec

    def invalidate_text(self, eid=None):
        self._text_cache.clear()

    # -- text mutation ------------------------------------------------------
    def set_text_string(self, text_el, s):
        for ch in list(text_el):
            if isinstance(ch.tag, str):
                tag = local(ch.tag)
                if tag == "tspan":
                    # keep tail text by appending? names are single-line
                    text_el.remove(ch)
                elif tag in ("title", "desc"):
                    continue
                else:
                    text_el.remove(ch)
        text_el.text = s

    def set_font_size_pt(self, eid, target_pt):
        text_el = self.text_el_of(eid)
        rec = self.text_rec(eid)
        if text_el is None or rec is None:
            return False
        scale = rec.scale
        # local user units needed for target_pt
        local_val = target_pt / (self.pt_per_unit * scale)
        # remove style font-size if present, else keep attr
        removed = False
        st = text_el.get("style")
        if st and re.search(r"(^|;)\s*font-size\s*:", st, re.I):
            new_parts = []
            for part in st.split(";"):
                if ":" in part:
                    k, v = part.split(":", 1)
                    if k.strip().lower() == "font-size":
                        removed = True
                        continue
                new_parts.append(part.strip())
            text_el.set("style", "; ".join(p for p in new_parts if p))
        text_el.set("font-size", fmt_num(local_val))
        self.invalidate_text(eid)
        return True

    def set_anchor(self, eid, anchor):
        text_el = self.text_el_of(eid)
        if text_el is None:
            return
        if not set_style_prop(text_el, "text-anchor", anchor):
            text_el.set("text-anchor", anchor)
        self.invalidate_text(eid)

    def set_paint(self, el, prop, hexcolor):
        if el is None or hexcolor is None:
            return
        if not set_style_prop(el, prop, hexcolor):
            el.set(prop, hexcolor)

    def set_text_fill(self, eid, hexcolor):
        el = self.by_id.get(eid)
        if el is None:
            return
        if local(el.tag) == "text":
            self.set_paint(el, "fill", hexcolor)
        text_el = self.text_el_of(eid)
        if text_el is not None:
            self.set_paint(text_el, "fill", hexcolor)

    def set_stroke_of_id(self, eid, hexcolor):
        el = self.by_id.get(eid)
        if el is None:
            return
        for sh in self.shapes_in(el):
            if self.stroke_color(sh) is not None:
                self.set_paint(sh, "stroke", hexcolor)
        # also group-level stroke if no shapes define their own
        if local(el.tag) != "text":
            st = style_dict(el)
            if "stroke" in st or el.get("stroke") is not None:
                self.set_paint(el, "stroke", hexcolor)

    def shift_text_root(self, eid, dx_root, dy_root):
        rec = self.text_rec(eid)
        if rec is None:
            return
        text_el = rec.el
        inv = mat_inv(rec.ctm)
        # linear part only
        ldx = inv[0] * dx_root + inv[2] * dy_root
        ldy = inv[1] * dx_root + inv[3] * dy_root
        xa = text_el.get("x")
        ya = text_el.get("y")
        cur_x = (_float_prefix(xa) if xa is not None else 0.0) or 0.0
        cur_y = (_float_prefix(ya) if ya is not None else 0.0) or 0.0
        text_el.set("x", fmt_num(cur_x + ldx))
        text_el.set("y", fmt_num(cur_y + ldy))
        self.invalidate_text(eid)

    # -- shape mutation -----------------------------------------------------
    def rewrite_shape_with_root_matrix(self, shape_el, root_mat):
        """Apply root-space affine matrix to a shape's geometry."""
        ctm = self.ctm(shape_el)
        lmat = mat_mul(mat_inv(ctm), mat_mul(root_mat, ctm))
        tag = local(shape_el.tag)
        if tag == "line":
            x1 = length_to_user(shape_el.get("x1"), 0.0)
            y1 = length_to_user(shape_el.get("y1"), 0.0)
            x2 = length_to_user(shape_el.get("x2"), 0.0)
            y2 = length_to_user(shape_el.get("y2"), 0.0)
            nx1, ny1 = mat_point(lmat, x1, y1)
            nx2, ny2 = mat_point(lmat, x2, y2)
            shape_el.set("x1", fmt_num(nx1))
            shape_el.set("y1", fmt_num(ny1))
            shape_el.set("x2", fmt_num(nx2))
            shape_el.set("y2", fmt_num(ny2))
        elif tag == "path":
            sps = parse_path_points(shape_el.get("d", ""))
            new_sps = [[mat_point(lmat, x, y) for x, y in sp] for sp in sps]
            shape_el.set("d", points_to_path(new_sps))
        elif tag in ("polyline", "polygon"):
            nums = [float(v) for v in re.findall(NUM_RE, shape_el.get("points", ""))]
            pts = [mat_point(lmat, nums[i], nums[i + 1]) for i in range(0, len(nums) - 1, 2)]
            shape_el.set("points", " ".join(f"{fmt_num(x)},{fmt_num(y)}" for x, y in pts))
        self._shape_cache = None
        # geometry changed; text cache unaffected

    def remove_all_shapes_of_id_keep_one_path(self, eid):
        el = self.by_id.get(eid)
        if el is None:
            return None
        shapes = self.shapes_in(el)
        if not shapes:
            return None
        first = shapes[0]
        return first


    def resolve_clip_rect(self, el):
        """Return root-space clip rectangle from clip-path="url(#...)" if any."""
        node = el
        while node is not None and node is not self.root:
            cp = None
            sd = style_dict(node)
            if "clip-path" in sd:
                cp = sd["clip-path"]
            elif node.get("clip-path") is not None:
                cp = node.get("clip-path")
            if cp:
                m = re.search(r"url\(\s*#([^)\s]+)\s*\)", cp)
                if m:
                    cid = m.group(1)
                    cel = self.by_id.get(cid)
                    if cel is not None:
                        rects = []
                        for ch in cel.iter():
                            if isinstance(ch.tag, str) and local(ch.tag) == "rect":
                                rx = length_to_user(ch.get("x"), 0.0)
                                ry = length_to_user(ch.get("y"), 0.0)
                                rw = length_to_user(ch.get("width"), 0.0)
                                rh = length_to_user(ch.get("height"), 0.0)
                                ctm = mat_mul(self.ctm(node), self.ctm(ch))
                                pts = [mat_point(ctm, rx, ry), mat_point(ctm, rx + rw, ry),
                                       mat_point(ctm, rx + rw, ry + rh), mat_point(ctm, rx, ry + rh)]
                                xs = [q[0] for q in pts]; ys = [q[1] for q in pts]
                                rects.append((min(xs), min(ys), max(xs), max(ys)))
                        if rects:
                            return (min(r[0] for r in rects), min(r[1] for r in rects),
                                    max(r[2] for r in rects), max(r[3] for r in rects))
            node = self.parents.get(node)
        return None

    # -- signatures ---------------------------------------------------------
    def id_signature(self, eid):
        el = self.by_id.get(eid)
        if el is None:
            return None
        return etree.tostring(el, encoding="unicode")

    def all_known_ids(self):
        return set(self.by_id.keys())

    def serialize(self):
        return etree.tostring(
            self.tree, xml_declaration=True, encoding="UTF-8", pretty_print=False
        )
