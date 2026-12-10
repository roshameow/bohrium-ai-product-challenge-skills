#!/usr/bin/env python3
"""Safe, standard-library-only SVG inspection and style rewriting.

This module deliberately does not move, add or delete elements.  It parses an
editable SVG, resolves presentation attributes, inline CSS and simple <style>
rules, and exposes deterministic helpers for role-based colour, typography and
stroke normalisation while keeping geometry frozen.
"""
from __future__ import annotations

import hashlib
import json
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

SVG_NS = "http://www.w3.org/2000/svg"
XLINK_NS = "http://www.w3.org/1999/xlink"
XML_NS = "http://www.w3.org/XML/1998/namespace"
MAX_SVG_BYTES = 8 * 1024 * 1024

TRACKED_PROPS = {
    "fill", "stroke", "color", "stroke-width", "stroke-dasharray",
    "stroke-linecap", "stroke-linejoin", "stroke-miterlimit", "fill-opacity",
    "stroke-opacity", "opacity", "font-family", "font-size", "font-weight",
    "font-style", "letter-spacing", "text-anchor", "dominant-baseline",
    "visibility", "display", "marker-start", "marker-mid", "marker-end",
    "marker", "paint-order", "vector-effect",
}

INHERITED_PROPS = {
    "fill", "stroke", "color", "stroke-width", "stroke-dasharray",
    "stroke-linecap", "stroke-linejoin", "stroke-miterlimit", "fill-opacity",
    "stroke-opacity", "font-family", "font-size", "font-weight", "font-style",
    "letter-spacing", "text-anchor", "dominant-baseline", "visibility",
    "marker-start", "marker-mid", "marker-end", "paint-order",
}

DEFAULT_VALUES = {
    "fill": "black",
    "stroke": "none",
    "color": "black",
    "stroke-width": "1",
    "stroke-dasharray": "none",
    "stroke-linecap": "butt",
    "stroke-linejoin": "miter",
    "stroke-miterlimit": "4",
    "fill-opacity": "1",
    "stroke-opacity": "1",
    "opacity": "1",
    "font-family": "sans-serif",
    "font-size": "16",
    "font-weight": "400",
    "font-style": "normal",
    "letter-spacing": "0",
    "text-anchor": "start",
    "dominant-baseline": "auto",
    "visibility": "visible",
    "display": "inline",
    "marker-start": "none",
    "marker-mid": "none",
    "marker-end": "none",
    "paint-order": "normal",
    "vector-effect": "none",
}

STYLE_ATTRS = {
    "fill", "stroke", "color", "stroke-width", "stroke-dasharray",
    "stroke-linecap", "stroke-linejoin", "stroke-miterlimit", "fill-opacity",
    "stroke-opacity", "opacity", "font-family", "font-size", "font-weight",
    "font-style", "letter-spacing", "text-anchor", "dominant-baseline",
    "visibility", "display", "marker-start", "marker-mid", "marker-end",
    "marker", "paint-order", "vector-effect", "style",
}

# Attributes that carry scientific geometry, identity, semantic role or asset
# correspondence.  They are hashed before and after normalisation.
PROTECTED_ATTRS = {
    "id", "class", "d", "points", "transform", "viewBox", "preserveAspectRatio",
    "x", "y", "width", "height", "cx", "cy", "r", "rx", "ry", "x1", "y1",
    "x2", "y2", "pathLength", "offset", "gradientUnits", "gradientTransform",
    "patternUnits", "patternContentUnits", "patternTransform", "spreadMethod",
    "markerWidth", "markerHeight", "refX", "refY", "orient", "markerUnits",
    "clip-path", "mask", "filter", "clip-rule", "fill-rule", "text-anchor",
    "writing-mode", "direction", "dominant-baseline", "alignment-baseline",
    "baseline-shift", "startOffset", "textLength", "lengthAdjust", "rotate",
    "data-role", "data-semantic-role", "data-category", "data-asset",
    "data-object", "data-object-id", "data-panel", "data-panel-label",
    "data-panel-id", "data-figure", "aria-label", "role", "aria-roledescription",
}

ENTITY_RE = re.compile(r"<!\s*(DOCTYPE|ENTITY)\b", re.IGNORECASE)
XML_STYLESHEET_RE = re.compile(r"<\?\s*xml-stylesheet\b", re.IGNORECASE)
EXTERNAL_SCHEME_RE = re.compile(
    r"^\s*(?!(?:data):)(?:[A-Za-z][A-Za-z0-9+.-]*:|//)", re.IGNORECASE
)
URL_FUNC_RE = re.compile(r"url\(\s*(['\"]?)([^)'\"]*)\1\s*\)", re.IGNORECASE)
CSS_VAR_RE = re.compile(r"var\(\s*(--[A-Za-z_][\w-]*)(?:\s*,\s*([^()]*))?\s*\)")

NAMED_COLORS = {
    "aliceblue": "#f0f8ff", "antiquewhite": "#faebd7", "aqua": "#00ffff",
    "aquamarine": "#7fffd4", "azure": "#f0ffff", "beige": "#f5f5dc",
    "bisque": "#ffe4c4", "black": "#000000", "blanchedalmond": "#ffebcd",
    "blue": "#0000ff", "blueviolet": "#8a2be2", "brown": "#a52a2a",
    "burlywood": "#deb887", "cadetblue": "#5f9ea0", "chartreuse": "#7fff00",
    "chocolate": "#d2691e", "coral": "#ff7f50", "cornflowerblue": "#6495ed",
    "cornsilk": "#fff8dc", "crimson": "#dc143c", "cyan": "#00ffff",
    "darkblue": "#00008b", "darkcyan": "#008b8b", "darkgoldenrod": "#b8860b",
    "darkgray": "#a9a9a9", "darkgreen": "#006400", "darkgrey": "#a9a9a9",
    "darkkhaki": "#bdb76b", "darkmagenta": "#8b008b", "darkolivegreen": "#556b2f",
    "darkorange": "#ff8c00", "darkorchid": "#9932cc", "darkred": "#8b0000",
    "darksalmon": "#e9967a", "darkseagreen": "#8fbc8f", "darkslateblue": "#483d8b",
    "darkslategray": "#2f4f4f", "darkslategrey": "#2f4f4f", "darkturquoise": "#00ced1",
    "darkviolet": "#9400d3", "deeppink": "#ff1493", "deepskyblue": "#00bfff",
    "dimgray": "#696969", "dimgrey": "#696969", "dodgerblue": "#1e90ff",
    "firebrick": "#b22222", "floralwhite": "#fffaf0", "forestgreen": "#228b22",
    "fuchsia": "#ff00ff", "gainsboro": "#dcdcdc", "ghostwhite": "#f8f8ff",
    "gold": "#ffd700", "goldenrod": "#daa520", "gray": "#808080",
    "green": "#008000", "greenyellow": "#adff2f", "grey": "#808080",
    "honeydew": "#f0fff0", "hotpink": "#ff69b4", "indianred": "#cd5c5c",
    "indigo": "#4b0082", "ivory": "#fffff0", "khaki": "#f0e68c",
    "lavender": "#e6e6fa", "lavenderblush": "#fff0f5", "lawngreen": "#7cfc00",
    "lemonchiffon": "#fffacd", "lightblue": "#add8e6", "lightcoral": "#f08080",
    "lightcyan": "#e0ffff", "lightgoldenrodyellow": "#fafad2", "lightgray": "#d3d3d3",
    "lightgreen": "#90ee90", "lightgrey": "#d3d3d3", "lightpink": "#ffb6c1",
    "lightsalmon": "#ffa07a", "lightseagreen": "#20b2aa", "lightskyblue": "#87cefa",
    "lightslategray": "#778899", "lightslategrey": "#778899", "lightsteelblue": "#b0c4de",
    "lightyellow": "#ffffe0", "lime": "#00ff00", "limegreen": "#32cd32",
    "linen": "#faf0e6", "magenta": "#ff00ff", "maroon": "#800000",
    "mediumaquamarine": "#66cdaa", "mediumblue": "#0000cd", "mediumorchid": "#ba55d3",
    "mediumpurple": "#9370db", "mediumseagreen": "#3cb371", "mediumslateblue": "#7b68ee",
    "mediumspringgreen": "#00fa9a", "mediumturquoise": "#48d1cc", "mediumvioletred": "#c71585",
    "midnightblue": "#191970", "mintcream": "#f5fffa", "mistyrose": "#ffe4e1",
    "moccasin": "#ffe4b5", "navajowhite": "#ffdead", "navy": "#000080",
    "oldlace": "#fdf5e6", "olive": "#808000", "olivedrab": "#6b8e23",
    "orange": "#ffa500", "orangered": "#ff4500", "orchid": "#da70d6",
    "palegoldenrod": "#eee8aa", "palegreen": "#98fb98", "paleturquoise": "#afeeee",
    "palevioletred": "#db7093", "papayawhip": "#ffefd5", "peachpuff": "#ffdab9",
    "peru": "#cd853f", "pink": "#ffc0cb", "plum": "#dda0dd",
    "powderblue": "#b0e0e6", "purple": "#800080", "rebeccapurple": "#663399",
    "red": "#ff0000", "rosybrown": "#bc8f8f", "royalblue": "#4169e1",
    "saddlebrown": "#8b4513", "salmon": "#fa8072", "sandybrown": "#f4a460",
    "seagreen": "#2e8b57", "seashell": "#fff5ee", "sienna": "#a0522d",
    "silver": "#c0c0c0", "skyblue": "#87ceeb", "slateblue": "#6a5acd",
    "slategray": "#708090", "slategrey": "#708090", "snow": "#fffafa",
    "springgreen": "#00ff7f", "steelblue": "#4682b4", "tan": "#d2b48c",
    "teal": "#008080", "thistle": "#d8bfd8", "tomato": "#ff6347",
    "turquoise": "#40e0d0", "violet": "#ee82ee", "wheat": "#f5deb3",
    "white": "#ffffff", "whitesmoke": "#f5f5f5", "yellow": "#ffff00",
    "yellowgreen": "#9acd32", "transparent": "none",
}


class SvgError(ValueError):
    """Base class for rejected SVG input."""


class UnsafeSvgError(SvgError):
    """Raised for DTDs, scripts, symlinks or path escapes."""


class ExternalReferenceError(SvgError):
    """Raised when an SVG refers to a network or absolute external resource."""


def local_name(tag: Any) -> str:
    if not isinstance(tag, str):
        return ""
    if tag.startswith("{"):
        return tag.split("}", 1)[1]
    return tag


def namespace_of(tag: Any) -> str:
    if isinstance(tag, str) and tag.startswith("{"):
        return tag[1:].split("}", 1)[0]
    return ""


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return sha256_bytes(text.encode("utf-8"))


def _first_number(value: Optional[str]) -> Optional[float]:
    if value is None:
        return None
    match = re.search(r"[-+]?(?:\d*\.\d+|\d+)(?:[eE][-+]?\d+)?", str(value))
    if not match:
        return None
    try:
        return float(match.group(0))
    except ValueError:
        return None


def parse_length(value: Optional[str]) -> Optional[float]:
    return _first_number(value)


def parse_css_length(value: Optional[str]) -> Tuple[Optional[float], str]:
    """Return an absolute CSS/SVG length in px plus its source unit."""
    if value is None:
        return None, ""
    match = re.fullmatch(r"\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+))(px|pt|pc|mm|cm|in|q)?\s*", value, re.I)
    if not match:
        return None, ""
    number = float(match.group(1))
    unit = (match.group(2) or "").lower()
    factors = {"": 1.0, "px": 1.0, "pt": 96.0 / 72.0, "pc": 16.0,
               "in": 96.0, "cm": 96.0 / 2.54, "mm": 96.0 / 25.4, "q": 96.0 / 101.6}
    return number * factors[unit], unit


def parse_viewbox(value: Optional[str]) -> Optional[List[float]]:
    if not value:
        return None
    parts = re.split(r"[\s,]+", value.strip())
    if len(parts) != 4:
        return None
    try:
        return [float(v) for v in parts]
    except ValueError:
        return None


def parse_color(value: Any) -> Optional[Tuple[int, int, int, float]]:
    """Parse a solid CSS/SVG colour.  Return None for none/url()/context paints."""
    if value is None:
        return None
    text = str(value).strip()
    if not text or text.lower() in {"none", "transparent", "currentcolor", "inherit"}:
        return None
    if text.lower().startswith("url("):
        return None
    if text.startswith("#"):
        raw = text[1:]
        if len(raw) in {3, 4}:
            raw = "".join(ch * 2 for ch in raw)
        if len(raw) not in {6, 8} or not re.fullmatch(r"[0-9a-fA-F]+", raw):
            return None
        r, g, b = int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16)
        a = int(raw[6:8], 16) / 255.0 if len(raw) == 8 else 1.0
        return (r, g, b, a)
    match = re.fullmatch(r"rgba?\((.*)\)", text, re.IGNORECASE)
    if match:
        body = match.group(1).replace("/", " ").replace(",", " ")
        parts = [p for p in body.split() if p]
        if len(parts) < 3:
            return None
        try:
            channels = []
            for part in parts[:3]:
                channels.append(round(float(part[:-1]) * 2.55) if part.endswith("%") else int(round(float(part))))
            alpha = 1.0
            if len(parts) >= 4:
                alpha = float(parts[3][:-1]) / 100.0 if parts[3].endswith("%") else float(parts[3])
            return (max(0, min(255, channels[0])), max(0, min(255, channels[1])), max(0, min(255, channels[2])), max(0.0, min(1.0, alpha)))
        except ValueError:
            return None
    named = NAMED_COLORS.get(text.lower())
    if named:
        return parse_color(named)
    return None


def color_to_hex(color: Tuple[int, int, int, float], keep_alpha: bool = True) -> str:
    r, g, b, a = color
    base = f"#{r:02x}{g:02x}{b:02x}"
    if keep_alpha and a < 0.999:
        return base + f"{round(a * 255):02x}"
    return base


def color_luma(color: Tuple[int, int, int, float]) -> float:
    r, g, b, _ = color
    return (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255.0


def color_chroma(color: Tuple[int, int, int, float]) -> float:
    r, g, b, _ = color
    return (max(r, g, b) - min(r, g, b)) / 255.0


def apply_alpha(value: str, alpha: float) -> str:
    parsed = parse_color(value)
    if parsed is None or alpha >= 0.999:
        return value
    r, g, b, _ = parsed
    return f"rgba({r},{g},{b},{alpha:.3f})"


def split_style(value: Optional[str]) -> List[Tuple[str, str, bool]]:
    """Return ordered (property, value, important) declarations."""
    if not value:
        return []
    out: List[Tuple[str, str, bool]] = []
    for chunk in value.split(";"):
        if ":" not in chunk:
            continue
        prop, val = chunk.split(":", 1)
        prop = prop.strip()
        val = val.strip()
        important = False
        if val.lower().endswith("!important"):
            important = True
            val = val[: -len("!important")].strip()
        if prop:
            out.append((prop, val, important))
    return out


def join_style(decls: Sequence[Tuple[str, str, bool]]) -> str:
    parts = []
    for prop, val, important in decls:
        parts.append(f"{prop}:{val}{' !important' if important else ''}")
    return ";".join(parts)


@dataclass
class ElementRef:
    path: str
    tag: str
    element_id: Optional[str]
    classes: List[str]

    def label(self) -> str:
        if self.element_id:
            return f"#{self.element_id}"
        if self.classes:
            return "." + ".".join(self.classes)
        return self.path


def element_paths(root: ET.Element) -> Dict[ET.Element, str]:
    paths: Dict[ET.Element, str] = {}

    def walk(element: ET.Element, prefix: str) -> None:
        children = [child for child in list(element) if isinstance(child.tag, str)]
        for index, child in enumerate(children):
            path = f"{prefix}/{index}" if prefix else str(index)
            paths[child] = path
            walk(child, path)

    if isinstance(root.tag, str):
        paths[root] = "0"
    walk(root, "0")
    return paths


def ref_for(element: ET.Element, paths: Dict[ET.Element, str]) -> ElementRef:
    classes = [c for c in (element.get("class") or "").split() if c]
    return ElementRef(paths.get(element, "?"), local_name(element.tag), element.get("id"), classes)


def _namespace_prefixes(raw: str) -> Dict[str, str]:
    prefixes: Dict[str, str] = {}
    head = raw[:8192]
    for match in re.finditer(r"xmlns(?::([A-Za-z_][\w.-]*))?\s*=\s*(['\"])(.*?)\2", head):
        prefix = match.group(1) or ""
        uri = match.group(3)
        prefixes[prefix] = uri
    return prefixes


def _check_static_safety(raw: str) -> None:
    if ENTITY_RE.search(raw):
        raise UnsafeSvgError("DOCTYPE/ENTITY declarations are rejected")
    if XML_STYLESHEET_RE.search(raw):
        raise UnsafeSvgError("xml-stylesheet processing instructions are rejected")
    lowered = raw.lower()
    if "<script" in lowered:
        raise UnsafeSvgError("script elements are rejected")
    if re.search(r"\son[a-z]+\s*=", lowered):
        raise UnsafeSvgError("event-handler attributes are rejected")


def check_external_reference(value: str, where: str) -> None:
    """Reject network/absolute references while permitting ledgered local assets.

    Relative URLs are resolved later against the input root, hashed, copied and
    rewritten.  This keeps legitimate stylesheet/raster references usable without
    weakening the path-escape checks in the inventory stage.
    """
    text = value.strip()
    if EXTERNAL_SCHEME_RE.match(text):
        raise ExternalReferenceError(f"external reference at {where}: {text[:160]}")
    for match in URL_FUNC_RE.finditer(text):
        target = match.group(2).strip()
        if not target or target.startswith("#") or target.lower().startswith("data:"):
            continue
        if EXTERNAL_SCHEME_RE.match(target) or target.startswith(("/", "\\")):
            raise ExternalReferenceError(f"external url() at {where}: {target[:160]}")


@dataclass
class SvgDoc:
    path: Any
    raw: str
    root: ET.Element
    prefixes: Dict[str, str]
    element_count: int
    tag_counts: Dict[str, int]
    warnings: List[str]

    def serialize(self) -> str:
        ET.indent  # keep attribute presence stable; indentation is intentionally not applied
        data = ET.tostring(self.root, encoding="utf-8", xml_declaration=True)
        text = data.decode("utf-8")
        if not text.endswith("\n"):
            text += "\n"
        return text

    def text_sha256(self) -> str:
        return sha256_text(self.serialize())


def parse_svg(path: Any) -> SvgDoc:
    from pathlib import Path

    path = Path(path)
    if path.is_symlink():
        raise UnsafeSvgError(f"symlinked SVG is rejected: {path}")
    data = path.read_bytes()
    if len(data) > MAX_SVG_BYTES:
        raise UnsafeSvgError(f"SVG exceeds {MAX_SVG_BYTES} bytes: {path}")
    try:
        raw = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise SvgError(f"SVG is not valid UTF-8: {path}: {exc}") from exc
    _check_static_safety(raw)

    prefixes = _namespace_prefixes(raw)
    for prefix, uri in prefixes.items():
        try:
            ET.register_namespace(prefix, uri)
        except ValueError:
            pass
    try:
        parser = ET.XMLParser(target=ET.TreeBuilder(insert_comments=True, insert_pis=True))
        root = ET.fromstring(raw, parser=parser)
    except ET.ParseError as exc:
        raise SvgError(f"malformed SVG/XML: {path}: {exc}") from exc

    if local_name(root.tag).lower() != "svg":
        raise SvgError(f"root element is not <svg>: {path}")
    if namespace_of(root.tag) not in {"", SVG_NS}:
        raise UnsafeSvgError(f"unexpected SVG namespace: {namespace_of(root.tag)}")

    warnings: List[str] = []
    for element in root.iter():
        if not isinstance(element.tag, str):
            continue
        tag = local_name(element.tag).lower()
        if tag == "script":
            raise UnsafeSvgError("script elements are rejected")
        if tag == "foreignobject":
            warnings.append("foreignObject present; its HTML/CSS is preserved but not normalised")
        for attr, value in list(element.attrib.items()):
            if attr.lower().startswith("on"):
                raise UnsafeSvgError(f"event-handler attribute rejected: {attr}")
            if "href" in attr.lower() or attr.lower() in {"src", "data", "poster"}:
                check_external_reference(value, f"{path.name}:{local_name(element.tag)}@{attr}")
            if "url(" in value.lower():
                check_external_reference(value, f"{path.name}:{local_name(element.tag)}@{attr}")
    for style_el in [e for e in root.iter() if isinstance(e.tag, str) and local_name(e.tag).lower() == "style"]:
        css = "".join(style_el.itertext())
        if "@import" in css.lower():
            raise ExternalReferenceError(f"@import is rejected in {path.name}")
        check_external_reference(css, f"{path.name}:style")

    element_count = sum(1 for e in root.iter() if isinstance(e.tag, str))
    tag_counts: Dict[str, int] = {}
    for element in root.iter():
        if isinstance(element.tag, str):
            tag = local_name(element.tag)
            tag_counts[tag] = tag_counts.get(tag, 0) + 1

    return SvgDoc(path=path, raw=raw, root=root, prefixes=prefixes,
                  element_count=element_count, tag_counts=tag_counts, warnings=warnings)


# ---------------------------------------------------------------------------
# CSS support (simple, deterministic subset)


@dataclass
class CssRule:
    selector: str
    declarations: List[Tuple[str, str, bool]]
    specificity: Tuple[int, int, int]
    order: int
    compound: Any


def _split_selector(selector: str) -> List[Tuple[str, Optional[str]]]:
    """Return [(combinator, compound)] with combinators ' ', '>'."""
    text = selector.strip()
    if not text:
        return []
    tokens: List[Tuple[str, Optional[str]]] = []
    buffer = ""
    pending_comb = " "
    i = 0
    while i < len(text):
        ch = text[i]
        if ch.isspace():
            if buffer:
                tokens.append((pending_comb, buffer))
                buffer = ""
                pending_comb = " "
            while i < len(text) and text[i].isspace():
                i += 1
            continue
        if ch == ">":
            if buffer:
                tokens.append((pending_comb, buffer))
                buffer = ""
            pending_comb = ">"
            i += 1
            while i < len(text) and text[i].isspace():
                i += 1
            continue
        buffer += ch
        i += 1
    if buffer:
        tokens.append((pending_comb, buffer))
    return tokens


def _parse_compound(compound: str) -> Optional[Dict[str, Any]]:
    root_only = False
    if compound == ":root":
        compound, root_only = "*", True
    elif compound.endswith(":root") and compound.count(":") == 1:
        compound, root_only = compound[:-5], True
    if any(ch in compound for ch in ":()+"):
        return None
    pattern = re.compile(r"[#.]?[A-Za-z_][\w-]*|\[[^\]]+\]|\*")
    parts = pattern.findall(compound)
    if "".join(parts) != compound:
        return None
    parsed: Dict[str, Any] = {"tag": None, "id": None, "classes": [], "attrs": [], "root": root_only}
    for part in parts:
        if part == "*":
            continue
        if part.startswith("#"):
            parsed["id"] = part[1:]
        elif part.startswith("."):
            parsed["classes"].append(part[1:])
        elif part.startswith("["):
            body = part[1:-1]
            if "=" in body:
                key, val = body.split("=", 1)
                val = val.strip().strip("'\"")
                parsed["attrs"].append((key.strip(), val))
            else:
                parsed["attrs"].append((body.strip(), None))
        else:
            parsed["tag"] = part
    return parsed


def _compound_matches(element: ET.Element, compound: Dict[str, Any], is_root: bool = False) -> bool:
    if compound.get("root") and not is_root:
        return False
    if compound["tag"] and local_name(element.tag) != compound["tag"]:
        return False
    if compound["id"] and element.get("id") != compound["id"]:
        return False
    classes = set((element.get("class") or "").split())
    if any(cls not in classes for cls in compound["classes"]):
        return False
    for key, value in compound["attrs"]:
        actual = element.get(key)
        if actual is None:
            return False
        if value is not None and actual != value:
            return False
    return True


def _selector_matches(element: ET.Element, ancestry: Sequence[ET.Element], selector: str) -> bool:
    tokens = _split_selector(selector)
    if not tokens:
        return False
    parsed = []
    for comb, compound in tokens:
        item = _parse_compound(compound)
        if item is None:
            return False
        parsed.append((comb, item))
    comb, compound = parsed[-1]
    if not _compound_matches(element, compound, is_root=not ancestry):
        return False
    index = len(parsed) - 2
    current_ancestors = list(ancestry)
    while index >= 0:
        comb_next = parsed[index + 1][0]
        target = parsed[index][1]
        matched = False
        if comb_next == ">":
            if current_ancestors and _compound_matches(
                    current_ancestors[-1], target, is_root=len(current_ancestors) == 1):
                current_ancestors = current_ancestors[:-1]
                matched = True
        else:
            for pos in range(len(current_ancestors) - 1, -1, -1):
                if _compound_matches(current_ancestors[pos], target, is_root=pos == 0):
                    current_ancestors = current_ancestors[:pos]
                    matched = True
                    break
        if not matched:
            return False
        index -= 1
    return True


def matches_selector(element: ET.Element, ancestry: Sequence[ET.Element], selector: str) -> bool:
    """Public wrapper used by the role mapper for organiser-supplied selectors."""
    return _selector_matches(element, ancestry, selector)


def _specificity(selector: str) -> Tuple[int, int, int]:
    ids = len(re.findall(r"#[\w-]+", selector))
    classes = len(re.findall(r"\.[\w-]+", selector)) + len(re.findall(r"\[[^\]]+\]", selector))
    tags = len(re.findall(r"(?:^|[\s>])([A-Za-z_][\w-]*)", selector))
    return (ids, classes, tags)


def parse_css(rules_text: str, start_order: int = 0) -> Tuple[List[CssRule], List[str]]:
    rules: List[CssRule] = []
    unsupported: List[str] = []
    text = re.sub(r"/\*.*?\*/", "", rules_text, flags=re.S)
    order = start_order
    for match in re.finditer(r"([^{}]+)\{([^{}]*)\}", text):
        selector_text = match.group(1).strip()
        body = match.group(2)
        if selector_text.startswith("@"):
            unsupported.append(f"at-rule ignored: {selector_text[:80]}")
            continue
        declarations = split_style(body)
        if not declarations:
            continue
        for selector in [s.strip() for s in selector_text.split(",") if s.strip()]:
            compound_tokens = _split_selector(selector)
            if not compound_tokens:
                continue
            compounds = []
            valid = True
            for _, comp in compound_tokens:
                item = _parse_compound(comp)
                if item is None:
                    valid = False
                    break
                compounds.append(item)
            if not valid:
                unsupported.append(f"selector ignored: {selector[:80]}")
                continue
            rules.append(CssRule(selector=selector, declarations=declarations,
                                 specificity=_specificity(selector), order=order,
                                 compound=compounds))
            order += 1
    return rules, unsupported


class StyleResolver:
    """Resolve simple CSS + presentation attributes + inline style per element."""

    def __init__(self, doc: SvgDoc):
        self.doc = doc
        self.rules: List[CssRule] = []
        self.unsupported: List[str] = list(doc.warnings)
        order = 0
        for element in doc.root.iter():
            if isinstance(element.tag, str) and local_name(element.tag).lower() == "style":
                rules, bad = parse_css("".join(element.itertext()), order)
                self.rules.extend(rules)
                order += len(rules)
                self.unsupported.extend(bad)
        self.paths = element_paths(doc.root)
        self.ancestry: Dict[ET.Element, List[ET.Element]] = {}
        self.parent: Dict[ET.Element, Optional[ET.Element]] = {}
        self.computed: Dict[ET.Element, Dict[str, str]] = {}
        self.own: Dict[ET.Element, Dict[str, Tuple[str, str]]] = {}
        self.css_props: Dict[ET.Element, set] = {}
        self._walk(doc.root, [], {}, None)

    def _own_declarations(self, element: ET.Element, ancestry: Sequence[ET.Element]) -> Tuple[Dict[str, Tuple[str, str]], set]:
        best: Dict[str, Tuple[Tuple[int, int, int, int], str, str]] = {}
        for prop in TRACKED_PROPS:
            value = element.get(prop)
            if value is not None:
                best[prop] = ((0, 0, 0, 0, -1), value, "attribute")
        css_props: set = set()
        for rule in self.rules:
            if _selector_matches(element, ancestry, rule.selector):
                for prop, value, important in rule.declarations:
                    prop = prop.strip()
                    prop = prop if prop.startswith("--") else prop.lower()
                    if prop not in TRACKED_PROPS and not prop.startswith("--"):
                        if prop not in {"font", "marker"}:
                            continue
                        self.unsupported.append(f"shorthand property ignored: {prop}")
                        continue
                    css_props.add(prop)
                    key = (1 if important else 0, 1, rule.specificity[0], rule.specificity[1], rule.specificity[2], rule.order)
                    current = best.get(prop)
                    if current is None or key > current[0]:
                        best[prop] = (key, value, "css")
        style_value = element.get("style")
        for prop, value, important in split_style(style_value):
            prop = prop.strip()
            prop = prop if prop.startswith("--") else prop.lower()
            if prop not in TRACKED_PROPS and not prop.startswith("--"):
                if prop in {"font", "marker"}:
                    self.unsupported.append(f"shorthand property ignored: {prop}")
                continue
            key = (1 if important else 0, 2, 0, 0, 0, 0)
            current = best.get(prop)
            if current is None or key > current[0]:
                best[prop] = (key, value, "style")
        return {prop: (value, source) for prop, (_, value, source) in best.items()}, css_props

    def _expand_vars(self, value: str, variables: Dict[str, str]) -> str:
        current = value
        for _ in range(12):
            changed = False
            def replace(match: re.Match) -> str:
                nonlocal changed
                name, fallback = match.group(1), match.group(2)
                if name in variables:
                    changed = True
                    return variables[name]
                if fallback is not None:
                    changed = True
                    return fallback.strip()
                return match.group(0)
            expanded = CSS_VAR_RE.sub(replace, current)
            current = expanded
            if not changed:
                break
        return current

    def _resolve_value(self, value: str, prop: str, parent: Optional[Dict[str, str]],
                       variables: Optional[Dict[str, str]] = None) -> str:
        lowered = value.strip().lower()
        if lowered == "inherit":
            return (parent or {}).get(prop, DEFAULT_VALUES.get(prop, ""))
        if lowered == "unset":
            if prop in INHERITED_PROPS:
                return (parent or {}).get(prop, DEFAULT_VALUES.get(prop, ""))
            return DEFAULT_VALUES.get(prop, "")
        if lowered == "initial":
            return DEFAULT_VALUES.get(prop, "")
        return self._expand_vars(value, variables or {})

    def _walk(self, element: ET.Element, ancestry: List[ET.Element], parent_computed: Dict[str, str], parent: Optional[ET.Element]) -> None:
        self.parent[element] = parent
        own, css_props = self._own_declarations(element, ancestry)
        self.own[element] = own
        self.css_props[element] = css_props
        computed: Dict[str, str] = {k: v for k, v in parent_computed.items() if k.startswith("--")}
        for prop, (raw, _) in own.items():
            if prop.startswith("--"):
                computed[prop] = self._expand_vars(raw, computed)
        variables = {k: v for k, v in computed.items() if k.startswith("--")}
        for prop in TRACKED_PROPS:
            if prop in own:
                value = self._resolve_value(own[prop][0], prop, parent_computed, variables)
            elif prop in INHERITED_PROPS and prop in parent_computed:
                value = parent_computed[prop]
            else:
                value = DEFAULT_VALUES.get(prop, "")
            computed[prop] = self._expand_vars(value, variables)
        self.computed[element] = computed
        for child in list(element):
            if isinstance(child.tag, str):
                self._walk(child, ancestry + [element], computed, element)

    def get(self, element: ET.Element, prop: str) -> str:
        return self.computed.get(element, {}).get(prop, DEFAULT_VALUES.get(prop, ""))

    def source(self, element: ET.Element, prop: str) -> Optional[str]:
        item = self.own.get(element, {}).get(prop)
        return item[1] if item else None

    def has_css(self, element: ET.Element, prop: str) -> bool:
        return prop in self.css_props.get(element, set())


def set_property(resolver: StyleResolver, element: ET.Element, prop: str, value: str,
                 force_important: bool = False) -> Dict[str, str]:
    """Set a style property without changing element order or geometry."""
    before = resolver.get(element, prop)
    style = element.get("style")
    declarations = split_style(style)
    replaced = False
    for index, (decl_prop, decl_value, important) in enumerate(declarations):
        if decl_prop == prop:
            keep_important = important or force_important
            declarations[index] = (prop, value, keep_important)
            replaced = True
            break
    if replaced:
        element.set("style", join_style(declarations))
    elif style is not None:
        declarations.append((prop, value, force_important))
        element.set("style", join_style(declarations))
    elif resolver.has_css(element, prop) or force_important:
        # A presentation attribute is weaker than any matching CSS rule.
        declarations.append((prop, value, True))
        element.set("style", join_style(declarations))
    else:
        element.set(prop, value)
    resolver.own.setdefault(element, {})[prop] = (value, "style" if "style" in element.attrib else "attribute")
    resolver.computed.setdefault(element, {})[prop] = value
    return {"property": prop, "before": before, "after": resolver.get(element, prop)}


# ---------------------------------------------------------------------------
# Fingerprints


def _attr_value(element: ET.Element, name: str) -> Optional[str]:
    if name in element.attrib:
        return element.attrib[name]
    for key, value in element.attrib.items():
        if local_name(key) == name:
            return value
    return None


def _protected_attributes(element: ET.Element) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for attr, value in element.attrib.items():
        name = local_name(attr)
        if name in PROTECTED_ATTRS and not name.startswith("data-style"):
            out[name] = value
    return out


def _is_panel_container(element: ET.Element) -> bool:
    if local_name(element.tag).lower() not in {"g", "svg", "a", "symbol"}:
        return False
    values = [element.get("id") or "", element.get("class") or "",
              element.get("data-panel") or "", element.get("data-panel-id") or "",
              element.get("aria-label") or ""]
    for value in values:
        for token in re.split(r"\s+", value.lower().strip()):
            if token == "panel":
                return True
            if re.fullmatch(r"panel[-_](?!label|letter)[a-z0-9]+", token):
                return True
    return False


def _is_panel_label(element: ET.Element) -> bool:
    marker = " ".join(filter(None, [
        element.get("id") or "",
        element.get("class") or "",
        element.get("data-panel-label") or "",
        element.get("data-role") or "",
        element.get("data-semantic-role") or "",
    ])).lower()
    return bool(re.search(r"panel[-_ ]?(?:label|letter)|panellabel|panelletter", marker))


def panel_label_elements(root: ET.Element) -> List[ET.Element]:
    """Find explicit labels and one conservative top-left label per panel."""
    parent = {child: element for element in root.iter() for child in list(element)
              if isinstance(getattr(child, "tag", None), str)}
    labels: List[ET.Element] = [element for element in text_elements(root) if _is_panel_label(element)]
    labelled_panels = set()
    for label in labels:
        current = parent.get(label)
        while current is not None:
            if _is_panel_container(current):
                labelled_panels.add(current)
                break
            current = parent.get(current)
    viewbox = parse_viewbox(root.get("viewBox"))
    if viewbox:
        left_limit = viewbox[0] + viewbox[2] * 0.22
        top_limit = viewbox[1] + viewbox[3] * 0.28
    else:
        left_limit = top_limit = None
    for panel in [e for e in root.iter() if isinstance(e.tag, str) and _is_panel_container(e)]:
        if panel in labelled_panels:
            continue
        candidates: List[ET.Element] = []
        for element in panel.iter():
            if element is panel or element not in text_elements(panel):
                continue
            text = panel_label_text(element)
            match = re.fullmatch(r"\s*(\(?[A-Za-z][0-9]*\)?[.):]?)\s*", text)
            if not match:
                continue
            punctuated = any(ch in text for ch in "().:")
            x = parse_length(element.get("x"))
            y = parse_length(element.get("y"))
            top_left = (left_limit is not None and top_limit is not None and x is not None and y is not None
                        and x <= left_limit and y <= top_limit)
            if punctuated or top_left:
                candidates.append(element)
        if candidates:
            labels.append(candidates[0])
    return labels


def panel_sequence(root: ET.Element) -> List[Dict[str, Any]]:
    labels = set(panel_label_elements(root))
    sequence: List[Dict[str, Any]] = []
    for element in root.iter():
        if not isinstance(element.tag, str) or not _is_panel_container(element):
            continue
        panel_labels = [panel_label_text(child) for child in element.iter() if child in labels]
        sequence.append({
            "id": element.get("id"), "class": element.get("class"),
            "data_panel": element.get("data-panel"),
            "labels": panel_labels,
        })
    return sequence


def fingerprint(root: ET.Element) -> Dict[str, Any]:
    paths = element_paths(root)
    structure: List[Any] = []
    geometry: List[Any] = []
    text: List[Any] = []
    assets: List[Any] = []
    tag_counts: Dict[str, int] = {}
    panel_labels = set(panel_label_elements(root))
    panel_label_count = 0
    text_char_count = 0
    for element in root.iter():
        if not isinstance(element.tag, str):
            continue
        tag = local_name(element.tag)
        tag_counts[tag] = tag_counts.get(tag, 0) + 1
        identity = {
            "path": paths.get(element),
            "tag": tag,
            "id": element.get("id"),
            "class": element.get("class"),
        }
        structure.append(identity)
        geometry.append({"path": paths.get(element), "attrs": _protected_attributes(element)})
        if element in panel_labels:
            panel_label_count += 1
            continue
        tag_lower = tag.lower()
        direct = element.text or ""
        tail = element.tail or ""
        if tag_lower != "style" and (direct.strip() or tail.strip()):
            text.append({"path": paths.get(element), "text": direct, "tail": tail})
            text_char_count += len(direct) + len(tail)
    assets.extend({"path": item.get("element_path"), "attr": item.get("attr"),
                   "value": item.get("value"), "reference_type": item.get("reference_type")}
                  for item in href_targets(root))
    payload = {
        "structure": structure,
        "geometry": geometry,
        "text": text,
        "assets": assets,
        "tag_counts": tag_counts,
    }
    return {
        "element_count": len(structure),
        "tag_counts": tag_counts,
        "panel_label_count": panel_label_count,
        "text_char_count": text_char_count,
        "structure_sha256": sha256_text(json.dumps(structure, sort_keys=True, ensure_ascii=False)),
        "geometry_sha256": sha256_text(json.dumps(geometry, sort_keys=True, ensure_ascii=False)),
        "text_sha256": sha256_text(json.dumps(text, sort_keys=True, ensure_ascii=False)),
        "asset_sha256": sha256_text(json.dumps(assets, sort_keys=True, ensure_ascii=False)),
        "scientific_sha256": sha256_text(json.dumps(payload, sort_keys=True, ensure_ascii=False)),
    }


def href_targets(root: ET.Element) -> List[Dict[str, str]]:
    """Return direct hrefs and CSS url(...) resources in deterministic order."""
    out: List[Dict[str, str]] = []
    paths = element_paths(root)
    for element in root.iter():
        if not isinstance(element.tag, str):
            continue
        tag = local_name(element.tag)
        element_path = paths.get(element, "")
        for attr, value in element.attrib.items():
            attr_name = local_name(attr)
            if "href" in attr_name.lower() and value.strip():
                out.append({"tag": tag, "attr": attr_name, "value": value,
                            "id": element.get("id") or "", "element_path": element_path,
                            "semantic_role": element.get("data-role") or element.get("data-semantic-role") or "",
                            "stage": element.get("data-stage") or element.get("data-panel") or "",
                            "reference_type": "href"})
            if "url(" in value.lower():
                for match in URL_FUNC_RE.finditer(value):
                    target = match.group(2).strip()
                    if target:
                        out.append({"tag": tag, "attr": attr_name, "value": target,
                                    "id": element.get("id") or "", "element_path": element_path,
                                    "semantic_role": element.get("data-role") or element.get("data-semantic-role") or "",
                                    "stage": element.get("data-stage") or element.get("data-panel") or "",
                                    "reference_type": "css-attribute"})
        if tag.lower() == "style":
            css = "".join(element.itertext())
            for match in URL_FUNC_RE.finditer(css):
                target = match.group(2).strip()
                if target:
                    out.append({"tag": tag, "attr": "text", "value": target,
                                "id": element.get("id") or "", "element_path": element_path,
                                "reference_type": "css-stylesheet"})
    return out


def ids_in(root: ET.Element) -> List[str]:
    return [e.get("id") for e in root.iter() if isinstance(e.tag, str) and e.get("id")]


def text_elements(root: ET.Element) -> List[ET.Element]:
    return [e for e in root.iter() if isinstance(e.tag, str) and local_name(e.tag).lower() in {"text", "tspan", "textpath"}]


def panel_label_text(element: ET.Element) -> str:
    return "".join(element.itertext()).strip()


def normalize_panel_label(value: str, style: str = "upper", fmt: str = "letter") -> str:
    text = value.strip()
    match = re.fullmatch(r"\(?([A-Za-z])([0-9]*)\)?[.:]?", text)
    if not match:
        return text
    letter = match.group(1)
    digits = match.group(2)
    if style == "upper":
        letter = letter.upper()
    elif style == "lower":
        letter = letter.lower()
    if fmt == "letter":
        return letter + digits
    if fmt == "letter_paren":
        return f"({letter}{digits})"
    if fmt == "letter_dot":
        return f"{letter}{digits}."
    return letter + digits


def numeric_width(value: str) -> Optional[float]:
    match = re.match(r"^\s*([0-9]*\.?[0-9]+)", value or "")
    if not match:
        return None
    try:
        return float(match.group(1))
    except ValueError:
        return None


def dash_values(value: str) -> Optional[List[float]]:
    if value is None:
        return None
    text = value.strip().lower()
    if text in {"none", ""}:
        return []
    parts = [p for p in re.split(r"[\s,]+", text) if p]
    try:
        values = [float(p) for p in parts]
    except ValueError:
        return None
    if not values or any(v < 0 for v in values):
        return None
    return values


def marker_size(element: ET.Element) -> Optional[float]:
    value = element.get("markerWidth") or element.get("markerHeight")
    return numeric_width(value) if value else None
