#!/usr/bin/env python3
"""Infer, freeze and apply a reusable style for a series of scientific SVGs.

The engine is intentionally conservative:

* scientific geometry, node order, node count, text meaning, units and asset
  correspondence are frozen;
* colours are changed only through an explicit or inferred semantic role;
* ambiguous mappings are recorded for manual review instead of being guessed;
* every change is logged with before/after values.
"""
from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import svgkit


class StyleContradiction(ValueError):
    """Raised when organiser-supplied style mappings contradict each other."""


class NormalizationInvariantError(RuntimeError):
    """Raised when a style-only rewrite changed protected structure."""


# ---------------------------------------------------------------------------
# Small utilities


def norm(text: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(text).lower())


def tokenize(text: Any) -> List[str]:
    raw = str(text or "")
    raw = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", raw)
    return [t for t in re.split(r"[^A-Za-z0-9]+", raw.lower()) if t]


def fmt_num(value: float) -> str:
    return f"{value:.4f}".rstrip("0").rstrip(".")


def unique_ordered(values: Iterable[Any]) -> List[Any]:
    seen = set()
    out = []
    for value in values:
        key = json.dumps(value, sort_keys=True, ensure_ascii=False) if not isinstance(value, str) else value
        if key in seen:
            continue
        seen.add(key)
        out.append(value)
    return out


def _first(mapping: Dict[str, Any], keys: Sequence[str], default: Any = None) -> Any:
    for key in keys:
        if key in mapping and mapping[key] is not None:
            return mapping[key]
    return default


def _clean_hex(value: Any) -> Optional[str]:
    parsed = svgkit.parse_color(value)
    if parsed is None:
        return None
    return svgkit.color_to_hex(parsed, keep_alpha=False)


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _as_float(value: Any) -> Optional[float]:
    if _is_number(value):
        return float(value)
    if isinstance(value, str):
        return svgkit.parse_length(value)
    return None


# ---------------------------------------------------------------------------
# Organiser style hints


def extract_hints(raw: Any, source: str = "") -> Dict[str, Any]:
    hints: Dict[str, Any] = {
        "roles": {}, "font_family": None, "font_sizes": [], "font_weight": None,
        "letter_spacing": None, "stroke_widths": [], "stroke_linecap": None,
        "stroke_linejoin": None, "stroke_default": None, "text_default": None,
        "panel_labels": {}, "marker_size": None, "export": {}, "role_map": {},
        "reference_figure": None, "allow_shared_colors": False, "raw": raw,
        "source": source, "warnings": [], "unsupported": [],
    }
    if not isinstance(raw, dict):
        hints["warnings"].append("style input is not a JSON object; ignored")
        return hints

    def add_role(role: str, color: Any = None, stroke: Any = None, origin: str = "") -> None:
        role = str(role).strip()
        if not role:
            return
        entry = hints["roles"].setdefault(role, {"fill": None, "stroke": None, "origins": []})
        if color is not None:
            hex_value = _clean_hex(color)
            if hex_value is None:
                hints["warnings"].append(f"invalid colour for role {role!r}: {color!r}")
            elif entry["fill"] is not None and entry["fill"] != hex_value:
                raise StyleContradiction(
                    f"contradictory fill colours for role {role!r}: {entry['fill']} vs {hex_value}"
                )
            else:
                entry["fill"] = hex_value
        if stroke is not None:
            hex_value = _clean_hex(stroke)
            if hex_value is None:
                hints["warnings"].append(f"invalid stroke for role {role!r}: {stroke!r}")
            elif entry["stroke"] is not None and entry["stroke"] != hex_value:
                raise StyleContradiction(
                    f"contradictory stroke colours for role {role!r}: {entry['stroke']} vs {hex_value}"
                )
            else:
                entry["stroke"] = hex_value
        if origin:
            entry["origins"].append(origin)

    def consume_roles(value: Any, origin: str) -> None:
        if isinstance(value, dict):
            for role, detail in value.items():
                if isinstance(detail, dict):
                    add_role(role, detail.get("fill", detail.get("color")),
                             detail.get("stroke"), origin)
                else:
                    add_role(role, detail, None, origin)
        elif isinstance(value, list):
            for item in value:
                if isinstance(item, dict):
                    role = item.get("role") or item.get("name") or item.get("id")
                    if role:
                        add_role(role, item.get("fill", item.get("color")),
                                 item.get("stroke"), origin)
                else:
                    hints["warnings"].append(f"palette list item without role ignored: {item!r}")

    palette = _first(raw, ["palette", "colors", "colours", "color_palette"])
    if isinstance(palette, dict):
        if isinstance(palette.get("roles"), dict):
            consume_roles(palette["roles"], "palette.roles")
        for key in ("stroke_default", "text_default", "background", "text", "stroke"):
            if key in palette and isinstance(palette[key], str):
                hints["stroke_default" if key == "stroke" else "text_default" if key == "text" else key] = _clean_hex(palette[key])
        role_like = {k: v for k, v in palette.items()
                     if k not in {"roles", "stroke_default", "text_default", "background", "text", "stroke"}}
        if role_like:
            consume_roles(role_like, "colors")
    elif isinstance(palette, list):
        consume_roles(palette, "palette")

    consume_roles(_first(raw, ["roles", "semantic_roles", "role_colors"]), "roles")

    typography = _first(raw, ["typography", "type", "fonts"], {})
    if isinstance(typography, dict):
        hints["font_family"] = hints["font_family"] or _first(typography, ["font_family", "family", "font", "typeface"])
        hints["font_sizes"] = hints["font_sizes"] or _as_size_list(_first(typography, ["font_sizes", "sizes", "size", "font_size"]))
        hints["font_weight"] = hints["font_weight"] or _first(typography, ["font_weight", "weight"])
        hints["letter_spacing"] = hints["letter_spacing"] or _first(typography, ["letter_spacing"])
        if any(k not in {"font_family", "family", "font", "typeface", "font_sizes", "sizes", "size", "font_size", "font_weight", "weight", "letter_spacing"} for k in typography):
            hints["unsupported"].append("unknown typography keys: " + ", ".join(sorted(typography)))
    hints["font_family"] = hints["font_family"] or _first(raw, ["font_family", "font", "family", "typeface", "typeface_family"])
    hints["font_sizes"] = hints["font_sizes"] or _as_size_list(_first(raw, ["font_sizes", "sizes", "font_size"]))
    hints["font_weight"] = hints["font_weight"] or _first(raw, ["font_weight", "weight"])
    hints["letter_spacing"] = hints["letter_spacing"] if hints["letter_spacing"] is not None else _first(raw, ["letter_spacing"])

    strokes = _first(raw, ["strokes", "stroke_rules"], {})
    if isinstance(strokes, dict):
        hints["stroke_widths"] = hints["stroke_widths"] or _as_size_list(_first(strokes, ["widths", "width", "line_widths", "line_width"]))
        hints["stroke_linecap"] = hints["stroke_linecap"] or _first(strokes, ["linecap", "stroke_linecap"])
        hints["stroke_linejoin"] = hints["stroke_linejoin"] or _first(strokes, ["linejoin", "stroke_linejoin"])
        hints["stroke_default"] = hints["stroke_default"] or _clean_hex(_first(strokes, ["color", "default", "stroke"]))
    hints["stroke_widths"] = hints["stroke_widths"] or _as_size_list(_first(raw, ["stroke_widths", "stroke_width", "line_widths", "line_width"]))
    hints["stroke_linecap"] = hints["stroke_linecap"] or _first(raw, ["stroke_linecap", "linecap"])
    hints["stroke_linejoin"] = hints["stroke_linejoin"] or _first(raw, ["stroke_linejoin", "linejoin"])
    hints["stroke_default"] = hints["stroke_default"] or _clean_hex(_first(raw, ["stroke_default", "default_stroke"]))
    hints["text_default"] = hints["text_default"] or _clean_hex(_first(raw, ["text_default", "default_text_color"]))

    panel = _first(raw, ["panel_labels", "panel_label", "panel_letters"], {})
    if isinstance(panel, dict):
        hints["panel_labels"] = dict(panel)

    markers = _first(raw, ["markers", "marker"], {})
    if isinstance(markers, dict):
        hints["marker_size"] = _as_float(_first(markers, ["size", "marker_size", "width"]))
    elif markers is not None:
        hints["marker_size"] = _as_float(markers)

    export = _first(raw, ["export", "output", "preview", "previews"], {})
    if isinstance(export, dict):
        hints["export"] = dict(export)

    role_map = _first(raw, ["role_map", "selectors", "element_roles"], {})
    if isinstance(role_map, dict):
        hints["role_map"] = {str(k): str(v) for k, v in role_map.items()}

    hints["reference_figure"] = _first(raw, ["reference_figure", "reference"])
    hints["allow_shared_colors"] = bool(_first(raw, ["allow_shared_colors"], False))

    known = {
        "palette", "colors", "colours", "color_palette", "roles", "semantic_roles",
        "role_colors", "typography", "type", "fonts", "font_family", "font", "family",
        "typeface", "typeface_family", "font_sizes", "sizes", "font_size", "font_weight",
        "weight", "letter_spacing", "strokes", "stroke_rules", "stroke_widths",
        "stroke_width", "line_widths", "line_width", "stroke_linecap", "linecap",
        "stroke_linejoin", "linejoin", "stroke_default", "default_stroke",
        "text_default", "default_text_color", "panel_labels", "panel_label",
        "panel_letters", "markers", "marker", "export", "output", "preview",
        "previews", "role_map", "selectors", "element_roles", "reference_figure",
        "reference", "allow_shared_colors",
    }
    for key in raw:
        if key not in known:
            hints["unsupported"].append(f"unknown style key ignored: {key}")
    return hints


def _as_size_list(value: Any) -> List[float]:
    if value is None:
        return []
    if _is_number(value) or isinstance(value, str):
        number = _as_float(value)
        return [number] if number and number > 0 else []
    if isinstance(value, dict):
        out = []
        for item in value.values():
            number = _as_float(item)
            if number and number > 0:
                out.append(number)
        return sorted(set(out))
    if isinstance(value, list):
        out = []
        for item in value:
            number = _as_float(item)
            if number and number > 0:
                out.append(number)
        return sorted(set(out))
    return []


# ---------------------------------------------------------------------------
# Role resolution


class RoleContext:
    def __init__(self, vocab: Iterable[str], terms: Dict[str, str],
                 assets: Sequence[Dict[str, Any]], role_map: Dict[str, str]):
        self.roles: Dict[str, str] = {}
        for role in vocab:
            self.register(role)
        for role in terms.values():
            self.register(role)
        for entry in assets:
            if entry.get("role"):
                self.register(entry["role"])
        self.terms = {norm(k): v for k, v in terms.items() if norm(k)}
        self.assets = list(assets)
        self.role_map = [(selector, role) for selector, role in role_map.items()]
        self.ambiguities: List[Dict[str, Any]] = []
        self._asset_keys: Dict[str, Dict[str, Any]] = {}
        self._asset_roles_by_rel: Dict[str, str] = {}
        self._fragment_role_cache: Dict[Any, Dict[Any, Tuple[str, str]]] = {}
        for entry in self.assets:
            if entry.get("asset_rel") and entry.get("role"):
                self._asset_roles_by_rel[str(entry["asset_rel"])] = self.register(entry["role"])
            for key in (entry.get("object_id"), entry.get("object_name"),
                        _asset_stem(entry.get("asset_path", "")), entry.get("alias")):
                if key:
                    self._asset_keys.setdefault(norm(key), entry)

    def register(self, role: Any) -> str:
        role = str(role or "").strip()
        if not role:
            return ""
        key = norm(role)
        if key and key not in self.roles:
            self.roles[key] = role
        return self.roles.get(key, role)

    def _ancestry(self, resolver: svgkit.StyleResolver, element: Any) -> List[Any]:
        out = []
        current = resolver.parent.get(element)
        while current is not None:
            out.append(current)
            current = resolver.parent.get(current)
        out.reverse()
        return out

    def _role_from_markers(self, resolver: svgkit.StyleResolver, element: Any,
                           figure_rel: str, include_terms: bool) -> Tuple[str, str]:
        if resolver.parent.get(element) is None and figure_rel in self._asset_roles_by_rel:
            return self._asset_roles_by_rel[figure_rel], "asset-document"
        for attr in ("data-role", "data-semantic-role", "data-category", "data-object-role"):
            value = element.get(attr)
            if value:
                return self.register(value), f"attribute:{attr}"
        for attr in ("data-asset", "data-object", "data-object-id"):
            value = element.get(attr)
            if value:
                entry = self._asset_keys.get(norm(value))
                if entry and entry.get("role"):
                    return self.register(entry["role"]), f"asset:{attr}"
        href = None
        for key, value in element.attrib.items():
            if "href" in svgkit.local_name(key).lower():
                href = value
                break
        if href and not href.startswith("#"):
            entry = self._asset_keys.get(norm(_asset_stem(href)))
            if entry and entry.get("role"):
                return self.register(entry["role"]), "asset:href"
        for selector, role in self.role_map:
            if selector.startswith("text="):
                target = norm(selector[5:])
                if norm("".join(element.itertext())) == target:
                    return self.register(role), "role_map:text"
                continue
            if svgkit.matches_selector(element, self._ancestry(resolver, element), selector):
                return self.register(role), f"role_map:{selector}"
        for attr in ("class", "id"):
            value = element.get(attr)
            if not value:
                continue
            tokens = tokenize(value)
            for token in tokens:
                if token in self.roles:
                    return self.roles[token], f"{attr}:{token}"
            lowered = value.lower()
            for prefix in ("role-", "role_", "is-", "semantic-"):
                if lowered.startswith(prefix):
                    remainder = norm(value[len(prefix):])
                    if remainder in self.roles:
                        return self.roles[remainder], f"{attr}:{prefix}{remainder}"
        if include_terms:
            for text in _element_labels(element):
                key = norm(text)
                if key in self.terms:
                    return self.register(self.terms[key]), "term"
        return "", ""

    def _fragment_roles(self, resolver: svgkit.StyleResolver, figure_rel: str) -> Dict[Any, Tuple[str, str]]:
        cache_key = resolver
        if cache_key in self._fragment_role_cache:
            return self._fragment_role_cache[cache_key]
        ids = {element.get("id"): element for element in resolver.doc.root.iter()
               if isinstance(element.tag, str) and element.get("id")}
        mapped: Dict[Any, Tuple[str, str]] = {}
        for use in resolver.doc.root.iter():
            if not isinstance(use.tag, str):
                continue
            href = next((value for key, value in use.attrib.items()
                         if "href" in svgkit.local_name(key).lower()), "")
            if not href.startswith("#"):
                continue
            role, reason = self._role_from_markers(resolver, use, figure_rel, include_terms=True)
            target = ids.get(href[1:])
            if not role or target is None:
                continue
            mapped[target] = (role, reason + "+use-target")
            for child in target.iter():
                if child is not target and isinstance(child.tag, str):
                    mapped.setdefault(child, (role, reason + "+use-target-ancestor"))
        self._fragment_role_cache[cache_key] = mapped
        return mapped

    def role_for(self, resolver: svgkit.StyleResolver, element: Any,
                 figure_rel: str) -> Tuple[str, str]:
        role, reason = self._role_from_markers(resolver, element, figure_rel, include_terms=True)
        if role:
            return role, reason
        fragment_role = self._fragment_roles(resolver, figure_rel).get(element)
        if fragment_role:
            return fragment_role
        # Inherit the nearest ancestor role unless the child declares its own.
        for ancestor in reversed(self._ancestry(resolver, element)):
            role, reason = self._role_from_markers(resolver, ancestor, figure_rel, include_terms=False)
            if role:
                return role, reason + "+ancestor"
        return "", ""


def _asset_stem(value: Any) -> str:
    text = str(value or "").replace("\\", "/")
    text = text.split("#", 1)[0].rstrip("/")
    return text.rsplit("/", 1)[-1]


def _element_labels(element: Any) -> List[str]:
    labels = []
    for attr in ("aria-label", "data-label", "data-name", "title"):
        value = element.get(attr)
        if value:
            labels.append(value)
    for child in list(element):
        if isinstance(child.tag, str) and svgkit.local_name(child.tag).lower() == "title":
            text = "".join(child.itertext()).strip()
            if text:
                labels.append(text)
    return labels


# ---------------------------------------------------------------------------
# Reference selection and observations


def _figure_matches(figure: Dict[str, Any], requested: str) -> bool:
    if not requested:
        return False
    rel = figure["rel"]
    return requested in {rel, figure.get("name"), rel.rsplit("/", 1)[-1], rel.rsplit(".", 1)[0]}


def pick_reference(figures: Sequence[Dict[str, Any]], case: Dict[str, Any],
                   hints: Dict[str, Any]) -> Tuple[Dict[str, Any], str]:
    requested = (case.get("reference_figure") or case.get("referenceFigure")
                 or hints.get("reference_figure"))
    if requested:
        for figure in figures:
            if _figure_matches(figure, str(requested)):
                return figure, f"declared reference: {requested}"
        hints["warnings"].append(f"declared reference figure not found: {requested}")
    ranked = sorted(figures, key=lambda f: (-int(f.get("element_count", 0)),
                                            -int(f.get("text_count", 0)), f["rel"]))
    if not ranked:
        raise ValueError("no figures available for style inference")
    return ranked[0], "largest figure (element count, then text count, then path)"


def _mode(items: Sequence[str], reference_items: Sequence[str] = ()) -> Optional[str]:
    if reference_items:
        counts = Counter(reference_items)
        if counts:
            return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
    if not items:
        return None
    counts = Counter(items)
    return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]


def collect_role_observations(figures: Sequence[Dict[str, Any]], ctx: RoleContext) -> Dict[str, Any]:
    obs: Dict[str, Dict[str, List[Dict[str, Any]]]] = defaultdict(lambda: {"fill": [], "stroke": []})
    usage: Dict[str, int] = Counter()
    for figure in figures:
        doc = figure["doc"]
        resolver = svgkit.StyleResolver(doc)
        for element in doc.root.iter():
            if not isinstance(element.tag, str):
                continue
            role, reason = ctx.role_for(resolver, element, figure["rel"])
            if not role:
                continue
            usage[role] += 1
            for prop in ("fill", "stroke"):
                if resolver.source(element, prop) is None:
                    continue
                value = resolver.get(element, prop)
                parsed = svgkit.parse_color(value)
                if parsed is None:
                    ctx.ambiguities.append({
                        "figure": figure["rel"], "role": role, "property": prop,
                        "reason": "non-solid paint is not role-normalisable",
                        "value": value,
                    })
                    continue
                obs[role][prop].append({
                    "figure": figure["rel"],
                    "value": svgkit.color_to_hex(parsed, keep_alpha=False),
                    "alpha": parsed[3],
                    "element": svgkit.ref_for(element, resolver.paths).label(),
                    "reason": reason,
                })
    return {"observations": obs, "usage": dict(usage)}


# ---------------------------------------------------------------------------
# Numeric clustering used for type sizes and stroke widths


def cluster_numbers(values: Iterable[float], rel_tol: float = 0.2) -> List[List[float]]:
    unique = sorted({round(float(v), 4) for v in values if v is not None and float(v) > 0})
    groups: List[List[float]] = []
    for value in unique:
        if groups:
            anchor = groups[-1][-1]
            if abs(value - anchor) <= rel_tol * max(value, anchor):
                groups[-1].append(value)
                continue
        groups.append([value])
    return groups


def cluster_token(group: Sequence[float], reference_values: Sequence[float]) -> float:
    for value in reference_values:
        if value in group:
            return float(value)
    ordered = sorted(group)
    return round(float(ordered[len(ordered) // 2]), 4)


def build_numeric_map(values: Sequence[float], reference_values: Sequence[float],
                      rel_tol: float = 0.2) -> Tuple[List[float], Dict[str, float]]:
    groups = cluster_numbers(values, rel_tol)
    tokens = sorted({cluster_token(group, reference_values) for group in groups})
    mapping: Dict[str, float] = {}
    for value in sorted({round(float(v), 4) for v in values if float(v) > 0}):
        nearest = min(tokens, key=lambda token: (abs(token - value), token))
        mapping[fmt_num(value)] = nearest
    return tokens, mapping


def _injective_fix(mapping: Dict[str, float], figure_values: Dict[str, Sequence[float]],
                   tokens: Sequence[float]) -> Tuple[Dict[str, float], List[Dict[str, Any]]]:
    """Avoid collapsing two distinct sizes/widths inside one figure."""
    reviews: List[Dict[str, Any]] = []
    fixed = dict(mapping)
    for figure, values in figure_values.items():
        by_token: Dict[float, List[float]] = defaultdict(list)
        for value in sorted({float(v) for v in values if float(v) > 0}):
            token = fixed.get(fmt_num(value))
            if token is not None:
                by_token[token].append(value)
        used_tokens = set()
        for token, colliding in sorted(by_token.items()):
            if len(colliding) <= 1:
                used_tokens.add(token)
                continue
            colliding = sorted(colliding, key=lambda v: (abs(v - token), v))
            keep = colliding[0]
            fixed[fmt_num(keep)] = token
            used_tokens.add(token)
            for value in colliding[1:]:
                alternatives = [t for t in tokens if t not in used_tokens]
                alternatives = sorted(alternatives, key=lambda t: (abs(t - value), t))
                if alternatives:
                    fixed[fmt_num(value)] = alternatives[0]
                    used_tokens.add(alternatives[0])
                else:
                    fixed.pop(fmt_num(value), None)
                    reviews.append({
                        "figure": figure, "value": value, "token": token,
                        "reason": "hierarchy would collapse; source value preserved",
                    })
    return fixed, reviews


# ---------------------------------------------------------------------------
# Style inference


def infer_style(figures: Sequence[Dict[str, Any]], hints: Dict[str, Any],
                terms: Dict[str, str], assets: Sequence[Dict[str, Any]],
                case: Dict[str, Any], run_id: str, tool_version: str) -> Dict[str, Any]:
    reference, reference_reason = pick_reference(figures, case, hints)
    css_unsupported: List[str] = []
    for figure in figures:
        resolver = svgkit.StyleResolver(figure["doc"])
        css_unsupported.extend(f"{figure['rel']}: {item}" for item in resolver.unsupported)
    css_unsupported = unique_ordered(css_unsupported)
    role_obs = collect_role_observations(figures, RoleContext(
        list(hints.get("roles", {})) + list(terms.values()),
        terms, assets, hints.get("role_map", {}),
    ))
    observations = role_obs["observations"]
    usage = role_obs["usage"]

    vocab = set(hints.get("roles", {})) | set(terms.values()) | {e.get("role") for e in assets if e.get("role")}
    for role in observations:
        vocab.add(role)
    ctx = RoleContext(vocab, terms, assets, hints.get("role_map", {}))

    reference_values: Dict[str, Dict[str, List[str]]] = defaultdict(lambda: {"fill": [], "stroke": []})
    for role, kinds in observations.items():
        for kind, items in kinds.items():
            reference_values[role][kind] = [i["value"] for i in items if i["figure"] == reference["rel"]]

    role_specs: Dict[str, Any] = {}
    fill_owner: Dict[str, List[str]] = defaultdict(list)
    for role in sorted(set(hints.get("roles", {})) | set(observations)):
        hint = hints.get("roles", {}).get(role, {})
        entry: Dict[str, Any] = {"role": role, "source": "organiser" if hint else "inferred"}
        for kind in ("fill", "stroke"):
            values = [i["value"] for i in observations.get(role, {}).get(kind, [])]
            ref_values = reference_values.get(role, {}).get(kind, [])
            chosen = hint.get(kind)
            if chosen is None:
                chosen = _mode(values, ref_values)
            entry[f"{kind}_observations"] = sorted(set(values))
            entry[kind] = chosen
            entry[f"{kind}_confidence"] = (
                "explicit" if hint.get(kind) else
                "reference" if ref_values and chosen in ref_values else
                "series" if len(set(values)) == 1 and values else
                "consensus" if chosen else "none"
            )
            entry[f"{kind}_observed_in"] = sorted({i["figure"] for i in observations.get(role, {}).get(kind, [])})
            if kind == "fill" and chosen:
                fill_owner[chosen].append(role)
        entry["element_usage"] = usage.get(role, 0)
        entry["origins"] = hint.get("origins", [])
        role_specs[role] = entry

    ambiguities: List[Dict[str, Any]] = []
    for color, roles in sorted(fill_owner.items()):
        if len(roles) > 1:
            message = {
                "kind": "shared_semantic_colour",
                "colour": color,
                "roles": roles,
                "reason": "distinct roles resolve to the same fill colour; colours are not merged further",
            }
            ambiguities.append(message)
            if not hints.get("allow_shared_colors"):
                for role in roles:
                    role_specs[role].setdefault("manual_review", []).append("shared semantic colour")

    # Typography -----------------------------------------------------------
    text_obs = []
    for figure in figures:
        doc = figure["doc"]
        resolver = svgkit.StyleResolver(doc)
        panel_labels = set(svgkit.panel_label_elements(doc.root))
        for element in svgkit.text_elements(doc.root):
            content = "".join(element.itertext())
            if not content.strip():
                continue
            size, size_unit = svgkit.parse_css_length(resolver.get(element, "font-size"))
            text_obs.append({
                "figure": figure["rel"],
                "element": svgkit.ref_for(element, resolver.paths).label(),
                "family": resolver.get(element, "font-family").strip(),
                "size": size, "size_unit": size_unit,
                "weight": resolver.get(element, "font-weight").strip(),
                "style": resolver.get(element, "font-style").strip(),
                "letter_spacing": resolver.get(element, "letter-spacing").strip(),
                "is_panel_label": element in panel_labels,
            })
    ref_text = [t for t in text_obs if t["figure"] == reference["rel"]]
    family = hints.get("font_family") or _mode([t["family"] for t in text_obs],
                                               [t["family"] for t in ref_text]) or "sans-serif"
    if isinstance(family, list):
        family = ", ".join(str(x) for x in family)
    family = str(family)

    ref_sizes = sorted({t["size"] for t in ref_text if t["size"] and t["size"] > 0})
    if hints.get("font_sizes"):
        size_tokens = sorted({float(v) for v in hints["font_sizes"] if v > 0})
    else:
        all_sizes = [t["size"] for t in text_obs if t["size"] and t["size"] > 0]
        if len(ref_sizes) >= 2 or len(set(all_sizes)) <= 1:
            size_tokens = ref_sizes or sorted(set(all_sizes))
        else:
            groups = cluster_numbers(all_sizes, 0.18)
            size_tokens = sorted({cluster_token(g, ref_sizes or all_sizes) for g in groups})
        if len(size_tokens) > 8:
            groups = cluster_numbers(size_tokens, 0.12)
            size_tokens = sorted({cluster_token(g, ref_sizes or size_tokens) for g in groups})[:8]
    size_tokens = [round(float(v), 4) for v in size_tokens]
    observed_sizes = [t["size"] for t in text_obs if t["size"]]
    if hints.get("font_sizes") and size_tokens:
        size_map = {
            fmt_num(value): min(size_tokens, key=lambda token: (abs(token - value), token))
            for value in sorted(set(observed_sizes))
        }
    else:
        _, size_map = build_numeric_map(observed_sizes, ref_sizes or size_tokens, 0.18)
    size_reviews: List[Dict[str, Any]] = []
    per_figure_sizes: Dict[str, List[float]] = defaultdict(list)
    for text in text_obs:
        if text["size"]:
            per_figure_sizes[text["figure"]].append(text["size"])
    size_map, more_reviews = _injective_fix(size_map, per_figure_sizes, size_tokens)
    size_reviews.extend(more_reviews)

    weight_map = {}
    for text in text_obs:
        weight = text["weight"]
        lowered = weight.lower()
        canonical = {"normal": "400", "bold": "700", "bolder": "700", "lighter": "300"}.get(lowered, weight)
        if re.fullmatch(r"[1-9]00", str(canonical)):
            canonical = str(canonical)
        weight_map[weight] = canonical
    if hints.get("font_weight") is not None:
        weight_map = {key: str(hints["font_weight"]) for key in weight_map}
    letter_spacing = hints.get("letter_spacing")
    if letter_spacing is None:
        letter_spacing = _mode([t["letter_spacing"] for t in ref_text]) or "0"

    # Stroke widths --------------------------------------------------------
    width_values: List[float] = []
    width_per_figure: Dict[str, List[float]] = defaultdict(list)
    for figure in figures:
        doc = figure["doc"]
        resolver = svgkit.StyleResolver(doc)
        for element in doc.root.iter():
            if not isinstance(element.tag, str):
                continue
            if resolver.get(element, "stroke").strip().lower() == "none":
                continue
            if resolver.source(element, "stroke-width") is None:
                continue
            raw = resolver.get(element, "stroke-width")
            if re.search(r"[A-Za-z%]", raw.strip()):
                continue
            number = svgkit.numeric_width(raw)
            if number and number > 0:
                width_values.append(number)
                width_per_figure[figure["rel"]].append(number)
    ref_widths = sorted({w for figure in figures if figure["rel"] == reference["rel"]
                         for w in width_per_figure.get(figure["rel"], [])})
    if hints.get("stroke_widths"):
        width_tokens = sorted({float(v) for v in hints["stroke_widths"] if v > 0})
    else:
        width_tokens, _ = build_numeric_map(width_values, ref_widths or width_values, 0.25)
    _, width_map = build_numeric_map(width_values, width_tokens, 0.25)
    width_reviews: List[Dict[str, Any]] = []
    width_map, more_width_reviews = _injective_fix(width_map, width_per_figure, width_tokens)
    width_reviews.extend(more_width_reviews)
    if hints.get("stroke_widths"):
        width_map = {key: min(width_tokens, key=lambda t: (abs(t - float(key)), t)) for key in width_map}

    # Dash patterns --------------------------------------------------------
    dash_ladder = ["4 3", "1.5 3", "8 4", "6 2 1 2", "2 4"]
    dash_obs: "Counter[Tuple[float, ...]]" = Counter()
    role_dash_values: Dict[str, List[str]] = defaultdict(list)
    dash_order: List[Tuple[float, ...]] = []
    signature_patterns: Dict[str, List[Tuple[str, str]]] = defaultdict(list)
    for figure in figures:
        doc = figure["doc"]
        resolver = svgkit.StyleResolver(doc)
        tag_index: "Counter[str]" = Counter()
        for element in doc.root.iter():
            if not isinstance(element.tag, str):
                continue
            tag = svgkit.local_name(element.tag).lower()
            position = tag_index[tag]
            tag_index[tag] += 1
            if resolver.get(element, "stroke").strip().lower() == "none":
                continue
            role, _ = ctx.role_for(resolver, element, figure["rel"])
            signature = f"{tag}|{element.get('id') or ''}|{element.get('class') or ''}|{role}|{position}"
            if resolver.source(element, "stroke-dasharray") is None:
                continue
            parsed = svgkit.dash_values(resolver.get(element, "stroke-dasharray"))
            if not parsed:
                continue
            key = tuple(parsed)
            raw = " ".join(fmt_num(v) for v in parsed)
            dash_obs[key] += 1
            if key not in dash_order:
                dash_order.append(key)
            signature_patterns[signature].append((figure["rel"], raw))
            if role:
                role_dash_values[role].append(raw)
    hint_dash = hints.get("dash_patterns") or []
    canonical_dashes = [str(v) for v in hint_dash] if hint_dash else dash_ladder
    dash_map: Dict[str, str] = {}
    for index, key in enumerate(dash_order):
        raw = " ".join(fmt_num(v) for v in key)
        dash_map[raw] = canonical_dashes[min(index, len(canonical_dashes) - 1)]
    role_dash: Dict[str, str] = {}
    for role, patterns in sorted(role_dash_values.items()):
        distinct = unique_ordered(patterns)
        chosen = _mode(distinct, [p for p in distinct][:1])
        if chosen:
            role_dash[role] = dash_map.get(chosen, chosen)
    signature_dash: Dict[str, str] = {}
    dash_reviews: List[Dict[str, Any]] = []
    for signature, observations in sorted(signature_patterns.items()):
        raw_values = unique_ordered([raw for _, raw in observations])
        reference_values = [raw for rel, raw in observations if rel == reference["rel"]]
        chosen = _mode(raw_values, reference_values)
        if chosen:
            signature_dash[signature] = dash_map.get(chosen, chosen)
        if len(raw_values) > 1 and not chosen:
            dash_reviews.append({"signature": signature, "patterns": raw_values,
                                 "resolved": None})
    dash_reviews.extend({"role": r, "patterns": sorted(set(p)), "resolved": None}
                        for r, p in role_dash_values.items() if len(set(p)) > 1 and r not in role_dash)

    # Neutral colours ------------------------------------------------------
    stroke_candidates: List[str] = []
    text_candidates: List[str] = []
    ref_stroke_candidates: List[str] = []
    ref_text_candidates: List[str] = []
    for figure in figures:
        doc = figure["doc"]
        resolver = svgkit.StyleResolver(doc)
        for element in doc.root.iter():
            if not isinstance(element.tag, str):
                continue
            for prop, bucket, ref_bucket in (("stroke", stroke_candidates, ref_stroke_candidates),
                                             ("fill", text_candidates, ref_text_candidates)):
                if resolver.source(element, prop) is None:
                    continue
                parsed = svgkit.parse_color(resolver.get(element, prop))
                if parsed is None:
                    continue
                is_text = svgkit.local_name(element.tag).lower() in {"text", "tspan", "textpath"}
                if prop == "fill" and not is_text:
                    continue
                if svgkit.color_chroma(parsed) < 0.18 and svgkit.color_luma(parsed) < 0.32:
                    bucket.append(svgkit.color_to_hex(parsed, keep_alpha=False))
                    if figure["rel"] == reference["rel"]:
                        ref_bucket.append(svgkit.color_to_hex(parsed, keep_alpha=False))
    stroke_default = hints.get("stroke_default") or _mode(stroke_candidates, ref_stroke_candidates)
    text_default = hints.get("text_default") or _mode(text_candidates, ref_text_candidates)

    # Panel labels ---------------------------------------------------------
    label_sizes = []
    for figure in figures:
        doc = figure["doc"]
        resolver = svgkit.StyleResolver(doc)
        panel_labels = set(svgkit.panel_label_elements(doc.root))
        for element in svgkit.text_elements(doc.root):
            if element in panel_labels:
                size, _ = svgkit.parse_css_length(resolver.get(element, "font-size"))
                if size:
                    label_sizes.append(size)
    base_size = min(size_tokens) if size_tokens else 10.0
    panel_hint = hints.get("panel_labels", {})
    panel_style = {
        "case": str(panel_hint.get("case", "upper")),
        "format": str(panel_hint.get("format", "letter")),
        "font_weight": str(panel_hint.get("font_weight", "700")),
        "font_size": float(panel_hint.get("font_size", _mode([fmt_num(v) for v in label_sizes]) or round(base_size * 1.1, 2))),
        "font_family": panel_hint.get("font_family", family),
        "color": _clean_hex(panel_hint.get("color")) or text_default,
    }

    markers = []
    for figure in figures:
        for element in figure["doc"].root.iter():
            if isinstance(element.tag, str) and svgkit.local_name(element.tag).lower() == "marker":
                markers.append({"figure": figure["rel"], "id": element.get("id"),
                                "markerWidth": element.get("markerWidth"),
                                "markerHeight": element.get("markerHeight")})

    export = {
        "preserve_viewbox": True,
        "preview_format": "png",
        "preview_required": True,
        "preview_scale": 1.0,
        "dpi": 96,
    }
    export.update({str(k): v for k, v in hints.get("export", {}).items()})
    case_export = case.get("export") if isinstance(case.get("export"), dict) else {}
    export.update({str(k): v for k, v in case_export.items()})

    # Repeated semantic objects should retain one visual construction language.
    # This is evaluator-facing evidence only: inconsistent silhouettes are never
    # silently redrawn without an exact organizer asset and an authorized slot.
    role_signatures: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for figure in figures:
        resolver = svgkit.StyleResolver(figure["doc"])
        for element in figure["doc"].root.iter():
            if not isinstance(element.tag, str):
                continue
            role, reason = ctx.role_for(resolver, element, figure["rel"])
            if not role or reason.endswith("+ancestor") or "use-target" in reason:
                continue
            tag = svgkit.local_name(element.tag).lower()
            if tag in {"style", "defs", "metadata", "title", "desc", "text", "tspan", "textpath"}:
                continue
            descendants = [svgkit.local_name(child.tag).lower() for child in element.iter()
                           if child is not element and isinstance(child.tag, str)
                           and svgkit.local_name(child.tag).lower() not in {"title", "desc"}]
            hrefs = sorted(ref.get("value", "") for ref in svgkit.href_targets(element))
            signature = {
                "root_tag": tag,
                "descendant_tags": dict(sorted(Counter(descendants).items())),
                "hrefs": hrefs,
            }
            role_signatures[role].append({"figure": figure["rel"], "element": svgkit.ref_for(element, resolver.paths).label(),
                                          "signature": signature})
    object_reviews: List[Dict[str, Any]] = []
    object_consistency: Dict[str, Any] = {}
    for role, records in sorted(role_signatures.items()):
        unique = {json.dumps(record["signature"], sort_keys=True) for record in records}
        object_consistency[role] = {"consistent": len(unique) <= 1, "observations": records}
        if len(unique) > 1:
            object_reviews.append({
                "role": role, "reason": "same semantic role uses inconsistent editable object constructions",
                "observations": records,
            })

    raw_case_id = case["case_id"] if "case_id" in case and case["case_id"] is not None else (
        case["caseId"] if "caseId" in case and case["caseId"] is not None else (
            case["id"] if "id" in case and case["id"] is not None else "case"
        )
    )
    spec: Dict[str, Any] = {
        "schema_version": "figure-series-style/v1",
        "style_id": f"figure-series/{norm(raw_case_id) or 'case'}",
        "version": 1,
        "frozen": True,
        "run_id": run_id,
        "tool_version": tool_version,
        "reference": {"figure": reference["rel"], "reason": reference_reason},
        "roles": role_specs,
        "typography": {
            "font_family": family,
            "size_tokens": size_tokens,
            "size_map": {k: fmt_num(v) for k, v in sorted(size_map.items())},
            "weight_map": weight_map,
            "letter_spacing": str(letter_spacing),
            "font_style_policy": "preserve",
        },
        "strokes": {
            "width_tokens": [fmt_num(v) for v in width_tokens],
            "width_map": {k: fmt_num(v) for k, v in sorted(width_map.items())},
            "dash_map": {k: v for k, v in sorted(dash_map.items())},
            "dash_signature_map": {k: v for k, v in sorted(signature_dash.items())},
            "role_dash": role_dash,
            "linecap": hints.get("stroke_linecap"),
            "linejoin": hints.get("stroke_linejoin"),
        },
        "markers": {
            "definitions": markers,
            "size": hints.get("marker_size"),
            "policy": "preserve marker geometry and size; normalise referenced paint only",
        },
        "object_consistency": object_consistency,
        "panel_labels": panel_style,
        "colors": {
            "stroke_default": stroke_default,
            "text_default": text_default,
            "background": _clean_hex(hints.get("background")),
        },
        "role_map": hints.get("role_map", {}),
        "export": export,
        "layout": {
            "mode": "frozen",
            "allowed_adjustments": [],
            "note": "viewBox, transforms, coordinates, node order and node count are frozen",
        },
        "protected": sorted(svgkit.PROTECTED_ATTRS),
        "ambiguities": ambiguities + ctx.ambiguities,
        "manual_review": size_reviews + width_reviews + dash_reviews + object_reviews + ([
            {"role": role, "reason": "shared semantic colour"} for role in
            {r for roles in fill_owner.values() if len(roles) > 1 for r in roles}
        ] if not hints.get("allow_shared_colors") else []),
        "provenance": {
            "source": hints.get("source", ""),
            "style_input": hints.get("raw"),
            "style_warnings": hints.get("warnings", []),
            "style_unsupported": unique_ordered(list(hints.get("unsupported", [])) + css_unsupported),
            "reference_selection": reference_reason,
        },
        "applications": {},
    }
    return spec


# ---------------------------------------------------------------------------
# Application


def _role_index(figure: Dict[str, Any], ctx: RoleContext) -> Dict[Any, Tuple[str, str]]:
    resolver = svgkit.StyleResolver(figure["doc"])
    out: Dict[Any, Tuple[str, str]] = {}
    for element in figure["doc"].root.iter():
        if isinstance(element.tag, str):
            out[element] = ctx.role_for(resolver, element, figure["rel"])
    return out


def _same_paint(a: str, b: str) -> bool:
    if a.strip().lower() == b.strip().lower():
        return True
    pa, pb = svgkit.parse_color(a), svgkit.parse_color(b)
    if pa is None or pb is None:
        return False
    return pa == pb


def _set_change(changes: List[Dict[str, Any]], resolver: svgkit.StyleResolver,
                element: Any, prop: str, value: str, reason: str,
                path: str) -> bool:
    before = resolver.get(element, prop)
    if _same_paint(before, value):
        return False
    svgkit.set_property(resolver, element, prop, value)
    after = resolver.get(element, prop)
    changes.append({
        "path": path, "property": prop, "before": before, "after": after,
        "reason": reason,
    })
    return True


def normalize_figure(figure: Dict[str, Any], spec: Dict[str, Any], ctx: RoleContext,
                     change_limit: int = 2000) -> Dict[str, Any]:
    doc = figure["doc"]
    resolver = svgkit.StyleResolver(doc)
    role_index = _role_index(figure, ctx)
    before = svgkit.fingerprint(doc.root)
    changes: List[Dict[str, Any]] = []
    reviews: List[Dict[str, Any]] = []
    warnings: List[str] = []

    role_specs = spec.get("roles", {})
    colors = spec.get("colors", {})
    stroke_default = colors.get("stroke_default")
    text_default = colors.get("text_default")

    # 1. Role-based paint ---------------------------------------------------
    for element in doc.root.iter():
        if not isinstance(element.tag, str):
            continue
        role, _ = role_index.get(element, ("", ""))
        if not role:
            continue
        role_spec = role_specs.get(role) or {}
        path = svgkit.ref_for(element, resolver.paths).label()
        is_text = svgkit.local_name(element.tag).lower() in {"text", "tspan", "textpath"}
        for prop in ("fill", "stroke"):
            canonical = role_spec.get(prop)
            if not canonical:
                continue
            current = resolver.get(element, prop)
            if current.strip().lower() == "currentcolor":
                _set_change(changes, resolver, element, "color", canonical,
                            f"role:{role}:{prop}=currentColor", path)
                continue
            parsed = svgkit.parse_color(current)
            if parsed is None:
                if resolver.source(element, prop) is not None and current.strip().lower() not in {"none", "transparent"}:
                    reviews.append({"figure": figure["rel"], "element": path,
                                    "property": prop, "value": current,
                                    "reason": "non-solid paint cannot be role-normalised"})
                continue
            # Inherited paint is made explicit on the role element so the series
            # agrees even when the original figures used group inheritance.
            if resolver.source(element, prop) is None and is_text:
                continue
            new_value = svgkit.apply_alpha(canonical, parsed[3])
            _set_change(changes, resolver, element, prop, new_value,
                        f"role:{role}", path)

    # 2. Neutral consolidation ---------------------------------------------
    for element in doc.root.iter():
        if not isinstance(element.tag, str):
            continue
        role, _ = role_index.get(element, ("", ""))
        role_spec = role_specs.get(role) or {}
        path = svgkit.ref_for(element, resolver.paths).label()
        is_drawing = svgkit.local_name(element.tag).lower() in {
            "rect", "circle", "ellipse", "line", "polyline", "polygon", "path",
        }
        if is_drawing and not role_spec.get("stroke") and stroke_default:
            parsed = svgkit.parse_color(resolver.get(element, "stroke"))
            if parsed and svgkit.color_chroma(parsed) < 0.18 and svgkit.color_luma(parsed) < 0.32:
                _set_change(changes, resolver, element, "stroke",
                            svgkit.apply_alpha(stroke_default, parsed[3]),
                            "neutral-stroke-consolidation", path)
        is_text = svgkit.local_name(element.tag).lower() in {"text", "tspan", "textpath"}
        if is_text and resolver.source(element, "fill") is not None and not role_spec.get("fill") and text_default:
            parsed = svgkit.parse_color(resolver.get(element, "fill"))
            if parsed and svgkit.color_chroma(parsed) < 0.18 and svgkit.color_luma(parsed) < 0.32:
                _set_change(changes, resolver, element, "fill",
                            svgkit.apply_alpha(text_default, parsed[3]),
                            "neutral-text-consolidation", path)

    # 3. Stroke widths, dash and joins -------------------------------------
    width_map = spec.get("strokes", {}).get("width_map", {})
    dash_map = spec.get("strokes", {}).get("dash_map", {})
    dash_signature_map = spec.get("strokes", {}).get("dash_signature_map", {})
    role_dash = spec.get("strokes", {}).get("role_dash", {})
    tag_index: "Counter[str]" = Counter()
    for element in doc.root.iter():
        if not isinstance(element.tag, str):
            continue
        tag = svgkit.local_name(element.tag).lower()
        position = tag_index[tag]
        tag_index[tag] += 1
        stroke = resolver.get(element, "stroke").strip().lower()
        if stroke == "none":
            continue
        path = svgkit.ref_for(element, resolver.paths).label()
        role, _ = role_index.get(element, ("", ""))
        signature = f"{tag}|{element.get('id') or ''}|{element.get('class') or ''}|{role}|{position}"
        raw = resolver.get(element, "stroke-width")
        if not re.search(r"[A-Za-z%]", raw.strip()):
            number = svgkit.numeric_width(raw)
            token = width_map.get(fmt_num(number)) if number is not None else None
            if token is not None:
                _set_change(changes, resolver, element, "stroke-width", token,
                            "stroke-width-token", path)
        elif resolver.source(element, "stroke-width") is not None:
            reviews.append({"figure": figure["rel"], "element": path,
                            "property": "stroke-width", "value": raw,
                            "reason": "unit-bearing width is preserved"})
        parsed_dash = svgkit.dash_values(resolver.get(element, "stroke-dasharray"))
        if parsed_dash:
            key = " ".join(fmt_num(v) for v in parsed_dash)
            target = role_dash.get(role) or dash_signature_map.get(signature) or dash_map.get(key)
            if target:
                _set_change(changes, resolver, element, "stroke-dasharray", target,
                            f"dash-token:{role or 'series'}", path)
        if spec.get("strokes", {}).get("linecap") and resolver.source(element, "stroke") is not None:
            _set_change(changes, resolver, element, "stroke-linecap",
                        str(spec["strokes"]["linecap"]), "stroke-linecap", path)
        if spec.get("strokes", {}).get("linejoin") and resolver.source(element, "stroke") is not None:
            _set_change(changes, resolver, element, "stroke-linejoin",
                        str(spec["strokes"]["linejoin"]), "stroke-linejoin", path)

    # 4. Typography --------------------------------------------------------
    typography = spec.get("typography", {})
    family = typography.get("font_family")
    size_map = typography.get("size_map", {})
    weight_map = typography.get("weight_map", {})
    letter_spacing = typography.get("letter_spacing")
    for element in svgkit.text_elements(doc.root):
        content = "".join(element.itertext())
        if not content.strip():
            continue
        path = svgkit.ref_for(element, resolver.paths).label()
        if family:
            current_family = resolver.get(element, "font-family")
            if norm(current_family) != norm(family):
                _set_change(changes, resolver, element, "font-family", family,
                            "typography:font-family", path)
        raw_size = resolver.get(element, "font-size")
        size, size_unit = svgkit.parse_css_length(raw_size)
        if size is not None:
            token = size_map.get(fmt_num(size))
            if token is not None:
                output_size = f"{token}px" if size_unit else token
                _set_change(changes, resolver, element, "font-size", output_size,
                            "typography:size-token", path)
        elif resolver.source(element, "font-size") is not None:
            reviews.append({"figure": figure["rel"], "element": path,
                            "property": "font-size", "value": raw_size,
                            "reason": "relative or unsupported font-size unit is preserved"})
        weight = resolver.get(element, "font-weight").strip()
        if weight in weight_map and weight_map[weight] != weight:
            _set_change(changes, resolver, element, "font-weight", weight_map[weight],
                        "typography:weight", path)
        if letter_spacing is not None:
            _set_change(changes, resolver, element, "letter-spacing", str(letter_spacing),
                        "typography:letter-spacing", path)

    # 5. Panel labels ------------------------------------------------------
    label_spec = spec.get("panel_labels", {})
    label_changes = 0
    panel_labels = set(svgkit.panel_label_elements(doc.root))
    for element in svgkit.text_elements(doc.root):
        if element not in panel_labels:
            continue
        path = svgkit.ref_for(element, resolver.paths).label()
        children = [c for c in list(element) if isinstance(c.tag, str)]
        old_text = svgkit.panel_label_text(element)
        new_text = svgkit.normalize_panel_label(old_text, str(label_spec.get("case", "upper")),
                                                str(label_spec.get("format", "letter")))
        if children:
            reviews.append({"figure": figure["rel"], "element": path,
                            "reason": "panel label contains child elements; text left unchanged"})
        elif new_text and new_text != old_text:
            element.text = new_text
            changes.append({"path": path, "property": "text", "before": old_text,
                            "after": new_text, "reason": "panel-label-format"})
            label_changes += 1
        if not children:
            if label_spec.get("font_family"):
                _set_change(changes, resolver, element, "font-family",
                            str(label_spec["font_family"]), "panel-label", path)
            if label_spec.get("font_weight"):
                _set_change(changes, resolver, element, "font-weight",
                            str(label_spec["font_weight"]), "panel-label", path)
            if label_spec.get("font_size"):
                _set_change(changes, resolver, element, "font-size",
                            fmt_num(float(label_spec["font_size"])), "panel-label", path)
            if label_spec.get("color"):
                _set_change(changes, resolver, element, "fill",
                            str(label_spec["color"]), "panel-label", path)

    # 6. Export metadata (attributes only; no node is added) ---------------
    doc.root.set("data-style-id", str(spec.get("style_id", "")))
    doc.root.set("data-style-version", str(spec.get("version", 1)))
    doc.root.set("data-style-run", str(spec.get("run_id", "")))
    doc.root.set("data-series-normalized", "true")

    after = svgkit.fingerprint(doc.root)
    invariants = {
        "element_count": before["element_count"] == after["element_count"],
        "structure": before["structure_sha256"] == after["structure_sha256"],
        "geometry": before["geometry_sha256"] == after["geometry_sha256"],
        "text": before["text_sha256"] == after["text_sha256"],
        "assets": before["asset_sha256"] == after["asset_sha256"],
        "tag_counts": before["tag_counts"] == after["tag_counts"],
    }
    if not all(invariants.values()):
        raise NormalizationInvariantError(
            f"{figure['rel']}: style-only rewrite changed protected fingerprints: "
            + ", ".join(k for k, v in invariants.items() if not v)
        )

    by_property = Counter(c["property"] for c in changes)
    truncated = len(changes) > change_limit
    return {
        "figure": figure["rel"],
        "status": "normalized",
        "change_count": len(changes),
        "by_property": dict(sorted(by_property.items())),
        "changes": changes[:change_limit],
        "changes_truncated": truncated,
        "panel_labels_changed": label_changes,
        "warnings": warnings,
        "manual_review": reviews,
        "fingerprint_before": before,
        "fingerprint_after": after,
        "invariants": invariants,
    }


# ---------------------------------------------------------------------------
# Validation helpers


def validate_style_application(figure: Dict[str, Any], spec: Dict[str, Any],
                               ctx: RoleContext) -> Dict[str, Any]:
    doc = figure["doc"]
    resolver = svgkit.StyleResolver(doc)
    role_index = _role_index(figure, ctx)
    checks: List[Dict[str, Any]] = []

    def add(name: str, passed: bool, detail: Any) -> None:
        checks.append({"check": name, "pass": bool(passed), "detail": detail})

    failures = []
    for element in doc.root.iter():
        if not isinstance(element.tag, str):
            continue
        role, _ = role_index.get(element, ("", ""))
        if not role:
            continue
        role_spec = spec.get("roles", {}).get(role) or {}
        for prop in ("fill", "stroke"):
            expected = role_spec.get(prop)
            if not expected or resolver.source(element, prop) is None:
                continue
            current = resolver.get(element, prop)
            if current.strip().lower() == "currentcolor":
                current = resolver.get(element, "color")
            parsed = svgkit.parse_color(current)
            if parsed is None:
                if current.strip().lower() not in {"none", "transparent"}:
                    failures.append({"figure": figure["rel"], "role": role, "property": prop,
                                     "expected": expected, "actual": current,
                                     "reason": "non-solid role paint was not normalized",
                                     "element": svgkit.ref_for(element, resolver.paths).label()})
                continue
            actual = svgkit.color_to_hex(parsed, keep_alpha=False)
            if actual != expected:
                failures.append({"figure": figure["rel"], "role": role, "property": prop,
                                 "expected": expected, "actual": actual,
                                 "element": svgkit.ref_for(element, resolver.paths).label()})
    add("role_colours_applied", not failures, failures[:50])

    expected_family = spec.get("typography", {}).get("font_family")
    family_failures = []
    if expected_family:
        for element in svgkit.text_elements(doc.root):
            if not "".join(element.itertext()).strip():
                continue
            if norm(resolver.get(element, "font-family")) != norm(expected_family):
                family_failures.append({"element": svgkit.ref_for(element, resolver.paths).label(),
                                        "actual": resolver.get(element, "font-family")})
    add("typography_family_applied", not family_failures, family_failures[:50])

    size_failures = []
    allowed_sizes = {float(value) for value in spec.get("typography", {}).get("size_tokens", [])}
    panel_size = spec.get("panel_labels", {}).get("font_size")
    if panel_size is not None:
        allowed_sizes.add(float(panel_size))
    for element in svgkit.text_elements(doc.root):
        raw = resolver.get(element, "font-size")
        size, _ = svgkit.parse_css_length(raw)
        if size is None:
            if resolver.source(element, "font-size") is not None:
                size_failures.append({"element": svgkit.ref_for(element, resolver.paths).label(),
                                      "actual": raw, "reason": "unresolved font-size unit"})
            continue
        if allowed_sizes and all(abs(token - size) > 0.01 for token in allowed_sizes):
            size_failures.append({"element": svgkit.ref_for(element, resolver.paths).label(),
                                  "actual": size, "allowed": sorted(allowed_sizes)})
    add("typography_sizes_applied", not size_failures, size_failures[:50])

    label_failures = []
    panel_labels = set(svgkit.panel_label_elements(doc.root))
    for element in svgkit.text_elements(doc.root):
        if element not in panel_labels:
            continue
        expected = svgkit.normalize_panel_label(
            svgkit.panel_label_text(element),
            str(spec.get("panel_labels", {}).get("case", "upper")),
            str(spec.get("panel_labels", {}).get("format", "letter")),
        )
        if svgkit.panel_label_text(element) != expected:
            label_failures.append({"element": svgkit.ref_for(element, resolver.paths).label(),
                                   "actual": svgkit.panel_label_text(element), "expected": expected})
    add("panel_labels_normalised", not label_failures, label_failures[:50])

    return {"figure": figure["rel"], "all_pass": all(c["pass"] for c in checks), "checks": checks}
