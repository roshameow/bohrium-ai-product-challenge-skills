#!/usr/bin/env python3
"""pptx_io.py -- dependency-free OOXML (PowerPoint) reader/writer.

Standard library only (zipfile / xml.etree / zlib). No python-pptx, no lxml,
no symlinks, no binary resources in the shipped package.

Reading:
  Package          zip package with per-part bytes (deterministic re-write)
  parse_presentation / parse_rels / layout_placeholders / layout_name
  theme_fonts / theme_colors
  slide_shapes     every shape of a slide/notes part with geometry + text
  chart_data       cached category/series values of a chart part (data binding)
  notes_text       text of a notesSlide part
  deck_inventory   template or deck inventory used by ingest/figures

Writing (all constants below mirror resources/deck-policy.json):
  build_package    assemble presentation.pptx from a real template package,
                   keeping master/layout/theme parts byte-identical
  write_embedded_workbook   minimal .xlsx holding a chart's data (real editability)
  deterministic_zip  fixed timestamps + sorted names -> byte-stable archives

Geometry is in EMU (914400 per inch, 12700 per point).
"""
from __future__ import annotations

import hashlib
import io
import re
import zipfile
from xml.etree import ElementTree as ET

EMU_PER_POINT = 12700.0
EMU_PER_INCH = 914400.0

NS = {
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "c": "http://schemas.openxmlformats.org/drawingml/2006/chart",
    "ct": "http://schemas.openxmlformats.org/package/2006/content-types",
    "rel": "http://schemas.openxmlformats.org/package/2006/relationships",
    "dgm": "http://schemas.openxmlformats.org/drawingml/2006/diagram",
    "m": "http://schemas.openxmlformats.org/officeDocument/2006/math",
}
for _k, _v in NS.items():
    ET.register_namespace(_k, _v)

PML_NS = NS["p"]
DML_NS = NS["a"]
REL_NS = NS["rel"]
CT_NS = NS["ct"]

# content types (mirror of the published OOXML part kinds)
CT_PRESENTATION = "application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"
CT_SLIDE = "application/vnd.openxmlformats-officedocument.presentationml.slide+xml"
CT_NOTES_SLIDE = "application/vnd.openxmlformats-officedocument.presentationml.notesSlide+xml"
CT_NOTES_MASTER = "application/vnd.openxmlformats-officedocument.presentationml.notesMaster+xml"
CT_SLIDE_MASTER = "application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml"
CT_SLIDE_LAYOUT = "application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"
CT_CHART = "application/vnd.openxmlformats-officedocument.drawingml.chart+xml"
CT_PRES_PROPS = "application/vnd.openxmlformats-officedocument.presentationml.presProps+xml"
CT_VIEW_PROPS = "application/vnd.openxmlformats-officedocument.presentationml.viewProps+xml"
CT_TABLE_STYLES = "application/vnd.openxmlformats-officedocument.presentationml.tableStyles+xml"
CT_THEME = "application/vnd.openxmlformats-officedocument.theme+xml"
CT_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

RT = {
    "slide": "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide",
    "slideMaster": "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster",
    "slideLayout": "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout",
    "notesSlide": "http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesSlide",
    "notesMaster": "http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesMaster",
    "chart": "http://schemas.openxmlformats.org/officeDocument/2006/relationships/chart",
    "image": "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image",
    "theme": "http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme",
    "presProps": "http://schemas.openxmlformats.org/officeDocument/2006/relationships/presProps",
    "viewProps": "http://schemas.openxmlformats.org/officeDocument/2006/relationships/viewProps",
    "tableStyles": "http://schemas.openxmlformats.org/officeDocument/2006/relationships/tableStyles",
    "package": "http://schemas.openxmlformats.org/officeDocument/2006/relationships/package",
}

XML_DECL = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
NS_DECL_SLIDE = (
    'xmlns:a="%s" xmlns:r="%s" xmlns:p="%s"' % (DML_NS, NS["r"], PML_NS)
)
NS_DECL_CHART = 'xmlns:c="%s" xmlns:a="%s" xmlns:r="%s"' % (NS["c"], DML_NS, NS["r"])
NS_DECL_CT = 'xmlns="%s"' % CT_NS
NS_DECL_REL = 'xmlns="%s"' % REL_NS

# ----------------------------------------------------------------------------
# geometry helpers
# ----------------------------------------------------------------------------


def emu_to_pt(v: float) -> float:
    return float(v) / EMU_PER_POINT


def pt_to_emu(v: float) -> int:
    return int(round(float(v) * EMU_PER_POINT))


def parse_office_size(raw: str | None, default_inches: float = 13.3333) -> int:
    """Parse an OOXML size token like '12192000' or '13.333in' into EMU."""
    if not raw:
        return int(round(default_inches * EMU_PER_INCH))
    token = raw.strip()
    if token.endswith("in"):
        return int(round(float(token[:-2]) * EMU_PER_INCH))
    if token.endswith("cm"):
        return int(round(float(token[:-2]) * EMU_PER_INCH / 2.54))
    if token.endswith("mm"):
        return int(round(float(token[:-2]) * EMU_PER_INCH / 25.4))
    if token.endswith("pt"):
        return pt_to_emu(float(token[:-2]))
    try:
        return int(float(token))
    except ValueError:
        return int(round(default_inches * EMU_PER_INCH))


# ----------------------------------------------------------------------------
# generic package
# ----------------------------------------------------------------------------


def deterministic_zip(out_path, parts: dict[str, bytes]) -> None:
    """Write a byte-stable zip: sorted names, fixed timestamp, no extra fields."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for name in sorted(parts):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o600 << 16
            zf.writestr(info, parts[name])
    data = buf.getvalue()
    if hasattr(out_path, "write"):
        out_path.write(data)
    else:
        with open(out_path, "wb") as handle:
            handle.write(data)


class Package:
    """A PPTX/XLSX package: parts as bytes, read-only by convention."""

    def __init__(self, parts: dict[str, bytes]):
        self.parts = dict(parts)

    @classmethod
    def read(cls, path) -> "Package":
        with zipfile.ZipFile(path, "r") as zf:
            names = sorted(zf.namelist())
            parts = {n: zf.read(n) for n in names if not n.endswith("/")}
        return cls(parts)

    def get(self, name: str) -> bytes | None:
        return self.parts.get(name)

    def xml(self, name: str) -> ET.Element | None:
        raw = self.parts.get(name)
        if raw is None:
            return None
        try:
            return ET.fromstring(raw)
        except ET.ParseError:
            return None

    def names(self) -> list[str]:
        return sorted(self.parts)

    def write(self, out_path) -> None:
        deterministic_zip(out_path, self.parts)

    def hashes(self) -> dict[str, str]:
        return {n: hashlib.sha256(self.parts[n]).hexdigest() for n in sorted(self.parts)}

    def media_hashes(self) -> dict[str, str]:
        return {n: hashlib.sha256(self.parts[n]).hexdigest()
                for n in sorted(self.parts) if n.startswith("ppt/media/")}


def rels_of(pkg: Package, part_name: str) -> list[dict]:
    """Relationships of a part, resolved against its own rels file."""
    directory, base = part_name.rsplit("/", 1)
    rels = pkg.get("%s/_rels/%s.rels" % (directory, base))
    if rels is None:
        return []
    root = ET.fromstring(rels)
    out = []
    for rel in root.findall("{%s}Relationship" % REL_NS):
        out.append({"id": rel.get("Id"), "type": rel.get("Type"),
                    "target": rel.get("Target"), "mode": rel.get("TargetMode") or "Internal",
                    "target_full": _resolve_target(directory, rel.get("Target") or "")})
    return out


def _resolve_target(directory: str, target: str) -> str:
    if target.startswith("/"):
        return target.lstrip("/")
    if target.startswith("../"):
        parts = directory.split("/")
        while target.startswith("../"):
            target = target[3:]
            if parts:
                parts.pop()
        return "/".join(parts + [target]) if parts else target
    return directory + "/" + target


def content_type_overrides(pkg: Package) -> dict[str, str]:
    root = pkg.xml("[Content_Types].xml")
    if root is None:
        return {}
    return {el.get("PartName"): el.get("ContentType")
            for el in root.findall("{%s}Override" % CT_NS)}


def content_type_defaults(pkg: Package) -> dict[str, str]:
    root = pkg.xml("[Content_Types].xml")
    if root is None:
        return {}
    return {el.get("Extension").lower(): el.get("ContentType")
            for el in root.findall("{%s}Default" % CT_NS)}


# ----------------------------------------------------------------------------
# presentation / layouts / theme
# ----------------------------------------------------------------------------


def parse_presentation(pkg: Package) -> dict:
    root = pkg.xml("ppt/presentation.xml")
    out = {"slide_size_emu": [12192000, 6858000], "sld_id_lst": [], "master_ids": [],
           "notes_size_emu": [6858000, 9144000]}
    if root is None:
        return out
    size = root.find("{%s}sldSz" % PML_NS)
    if size is not None:
        out["slide_size_emu"] = [int(size.get("cx") or 12192000),
                                 int(size.get("cy") or 6858000)]
    notes = root.find("{%s}notesSz" % PML_NS)
    if notes is not None:
        out["notes_size_emu"] = [int(notes.get("cx") or 6858000),
                                 int(notes.get("cy") or 9144000)]
    for el in root.findall(".//{%s}sldMasterId" % PML_NS):
        out["master_ids"].append({"id": el.get("id"), "rid": el.get("{%s}id" % NS["r"])})
    for el in root.findall(".//{%s}sldId" % PML_NS):
        out["sld_id_lst"].append({"id": el.get("id"), "rid": el.get("{%s}id" % NS["r"])})
    return out


def layout_name(pkg: Package, layout_part: str) -> str:
    root = pkg.xml(layout_part)
    if root is None:
        return ""
    cSld = root.find("{%s}cSld" % PML_NS)
    return (cSld.get("name") if cSld is not None else "") or ""


def layout_type_and_placeholders(pkg: Package, layout_part: str) -> dict:
    """Layout type token + placeholder table (idx/type/name/geometry)."""
    root = pkg.xml(layout_part)
    out = {"layout_type": "", "placeholders": [], "shape_count": 0}
    if root is None:
        return out
    out["layout_type"] = root.get("type") or ""
    tree = root.find("{%s}cSld/{%s}spTree" % (PML_NS, PML_NS))
    if tree is None:
        return out
    for shape in list(tree):
        tag = _local(shape.tag)
        if tag not in ("sp", "pic", "graphicFrame", "grpSp"):
            continue
        out["shape_count"] += 1
        nv = shape.find(".//{%s}nvPr" % PML_NS)
        ph = None
        if nv is not None:
            ph = nv.find("{%s}ph" % PML_NS)
        if ph is None:
            continue
        idx = ph.get("idx") or "0"
        ph_type = ph.get("type") or "body"
        spPr = shape.find("{%s}spPr" % PML_NS)
        xfrm = spPr.find("{%s}xfrm" % DML_NS) if spPr is not None else None
        geom = {"x": 0, "y": 0, "cx": 0, "cy": 0}
        if xfrm is not None:
            off = xfrm.find("{%s}off" % DML_NS)
            ext = xfrm.find("{%s}ext" % DML_NS)
            if off is not None:
                geom["x"] = int(off.get("x") or 0)
                geom["y"] = int(off.get("y") or 0)
            if ext is not None:
                geom["cx"] = int(ext.get("cx") or 0)
                geom["cy"] = int(ext.get("cy") or 0)
        name = ""
        cNvPr = shape.find(".//{%s}cNvPr" % PML_NS)
        if cNvPr is not None:
            name = cNvPr.get("name") or ""
        out["placeholders"].append({"idx": idx, "ph_type": ph_type, "name": name,
                                    "has_xfrm": xfrm is not None, "geom": geom,
                                    "shape_tag": tag})
    return out


def deck_layouts(pkg: Package) -> list[dict]:
    """All layouts of the template/deck with master linkage and placeholders."""
    presentation = parse_presentation(pkg)
    out = []
    master_rels = {}
    for rel in rels_of(pkg, "ppt/presentation.xml"):
        if rel["type"] == RT["slideMaster"]:
            master_rels[rel["id"]] = rel["target_full"]
    for mid in presentation["master_ids"]:
        master_part = master_rels.get(mid["rid"])
        if not master_part:
            continue
        for rel in rels_of(pkg, master_part):
            if rel["type"] != RT["slideLayout"]:
                continue
            info = layout_type_and_placeholders(pkg, rel["target_full"])
            out.append({"part": rel["target_full"], "name": layout_name(pkg, rel["target_full"]),
                        "layout_type": info["layout_type"],
                        "placeholders": info["placeholders"],
                        "shape_count": info["shape_count"], "master": master_part,
                        "master_name": _part_name(pkg, master_part),
                        "is_notes_master": False})
    return out


def _part_name(pkg: Package, part: str) -> str:
    root = pkg.xml(part)
    if root is None:
        return ""
    cSld = root.find("{%s}cSld" % PML_NS)
    return (cSld.get("name") if cSld is not None else "") or ""


def notes_master_part(pkg: Package) -> str | None:
    for rel in rels_of(pkg, "ppt/presentation.xml"):
        if rel["type"] == RT["notesMaster"]:
            return rel["target_full"]
    return None


def theme_fonts(pkg: Package, theme_part: str = "ppt/theme/theme1.xml") -> dict:
    root = pkg.xml(theme_part)
    out = {"major_latin": "+mj-lt", "minor_latin": "+mn-lt",
           "major_ea": "+mj-ea", "minor_ea": "+mn-ea",
           "major_cs": "+mj-cs", "minor_cs": "+mn-cs", "source": theme_part}
    if root is None:
        return out
    scheme = root.find("{%s}themeElements/{%s}fontScheme" % (DML_NS, DML_NS))
    if scheme is None:
        return out
    for prefix, token in (("major", "mj"), ("minor", "mn")):
        node = scheme.find("{%s}%sFont" % (DML_NS, prefix))
        if node is None:
            continue
        for slot, suffix in (("latin", "lt"), ("ea", "ea"), ("cs", "cs")):
            child = node.find("{%s}%s" % (DML_NS, slot))
            value = child.get("typeface") if child is not None else None
            out["%s_%s" % (prefix, slot)] = value if value else "+%s-%s" % (token, suffix)
    return out


def theme_colors(pkg: Package, theme_part: str = "ppt/theme/theme1.xml") -> dict:
    root = pkg.xml(theme_part)
    if root is None:
        return {}
    scheme = root.find("{%s}themeElements/{%s}clrScheme" % (DML_NS, DML_NS))
    if scheme is None:
        return {}
    out = {}
    for node in list(scheme):
        name = _local(node.tag)
        for child in list(node):
            if _local(child.tag) in ("srgbClr", "sysClr"):
                out[name] = child.get("val") or child.get("lastClr") or ""
    return out


def clr_map(pkg: Package, master_part: str) -> dict:
    root = pkg.xml(master_part)
    if root is None:
        return {}
    node = root.find("{%s}clrMap" % PML_NS)
    if node is None:
        return {}
    return {k: v for k, v in node.attrib.items() if k != "bg1"}


# ----------------------------------------------------------------------------
# shapes
# ----------------------------------------------------------------------------


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def shape_text(shape: ET.Element) -> list[dict]:
    """Paragraphs of a text body: {'text', 'level', 'size_pt', 'bold'} (level may be None)."""
    body = shape.find("{%s}txBody" % PML_NS)
    if body is None:
        return []
    out = []
    for para in body.findall("{%s}p" % DML_NS):
        text = "".join(t.text or "" for t in para.iter("{%s}t" % DML_NS))
        pPr = para.find("{%s}pPr" % DML_NS)
        level = int(pPr.get("lvl")) if pPr is not None and pPr.get("lvl") else 0
        endRPr = para.find("{%s}endParaRPr" % DML_NS)
        run = para.find("{%s}r/{%s}rPr" % (DML_NS, DML_NS))
        size_pt = None
        bold = False
        for prop in (run, endRPr):
            if prop is None:
                continue
            if prop.get("sz") and size_pt is None:
                size_pt = float(prop.get("sz")) / 100.0
            if prop.get("b") in ("1", "true"):
                bold = True
        out.append({"text": text, "level": level, "size_pt": size_pt, "bold": bold})
    return out


def shape_xfrm(shape: ET.Element) -> dict | None:
    for pr in ("spPr",):
        node = shape.find("{%s}%s" % (PML_NS, pr))
        if node is not None:
            xfrm = node.find("{%s}xfrm" % DML_NS)
            if xfrm is not None:
                return _xfrm_dict(xfrm)
    node = shape.find("{%s}xfrm" % PML_NS)
    if node is not None:
        return _xfrm_dict(node)
    return None


def _xfrm_dict(xfrm: ET.Element) -> dict:
    off = xfrm.find("{%s}off" % DML_NS)
    ext = xfrm.find("{%s}ext" % DML_NS)
    return {"x": int(off.get("x") or 0) if off is not None else 0,
            "y": int(off.get("y") or 0) if off is not None else 0,
            "cx": int(ext.get("cx") or 0) if ext is not None else 0,
            "cy": int(ext.get("cy") or 0) if ext is not None else 0,
            "rot": int(xfrm.get("rot") or 0), "flipH": xfrm.get("flipH") == "1"}


def _placeholder_of(shape: ET.Element) -> tuple[str | None, str | None]:
    nv = shape.find(".//{%s}nvPr" % PML_NS)
    if nv is None:
        return None, None
    ph = nv.find("{%s}ph" % PML_NS)
    if ph is None:
        return None, None
    return ph.get("type") or "body", ph.get("idx") or "0"


def slide_shapes(pkg: Package, part: str) -> list[dict]:
    """Every shape of a slide part with kind, geometry, text and payload pointers."""
    root = pkg.xml(part)
    if root is None:
        return []
    tree = root.find("{%s}cSld/{%s}spTree" % (PML_NS, PML_NS))
    if tree is None:
        return []
    rels = {r["id"]: r for r in rels_of(pkg, part)}
    out = []

    def walk(node: ET.Element, group_prefix: str = "") -> None:
        for shape in list(node):
            tag = _local(shape.tag)
            cNvPr = shape.find(".//{%s}cNvPr" % PML_NS)
            sid = cNvPr.get("id") if cNvPr is not None else ""
            name = cNvPr.get("name") if cNvPr is not None else ""
            descr = cNvPr.get("descr") if cNvPr is not None else ""
            ph_type, ph_idx = _placeholder_of(shape)
            base = {"shape_tag": tag, "id": sid, "name": group_prefix + (name or ""),
                    "descr": descr or "", "ph_type": ph_type, "ph_idx": ph_idx,
                    "xfrm": shape_xfrm(shape), "paragraphs": [], "table": None,
                    "embed": None, "chart": None, "media_type": None}
            if tag == "grpSp":
                base["kind"] = "group"
                base["children"] = sum(1 for _ in shape.findall(".//{%s}sp" % PML_NS))
                out.append(base)
                child_grp = shape.find("{%s}grpSpPr" % PML_NS)
                if child_grp is not None:
                    walk(child_grp, group_prefix + (name or "") + "/")
                continue
            if tag == "sp":
                base["kind"] = "text"
                base["paragraphs"] = shape_text(shape)
                if not any(p["text"].strip() for p in base["paragraphs"]):
                    base["kind"] = "empty_placeholder" if ph_type else "decorative"
            elif tag == "pic":
                base["kind"] = "picture"
                blip = shape.find(".//{%s}blip" % DML_NS)
                rid = blip.get("{%s}embed" % NS["r"]) if blip is not None else None
                base["embed"] = rid
                if rid and rid in rels:
                    base["media_part"] = rels[rid]["target_full"]
                    base["media_type"] = _media_kind(base["media_part"])
            elif tag == "graphicFrame":
                uri = ""
                graphic = shape.find("{%s}graphic" % DML_NS)
                if graphic is None:
                    graphic = shape.find("{%s}graphic" % PML_NS)
                if graphic is not None:
                    data = graphic.find("{%s}graphicData" % DML_NS)
                    if data is None:
                        data = graphic.find("{%s}graphicData" % PML_NS)
                    if data is not None:
                        uri = data.get("uri") or ""
                if uri.endswith("/table"):
                    base["kind"] = "table"
                    base["table"] = _read_table(shape)
                elif uri.endswith("/chart"):
                    base["kind"] = "chart"
                    chart_ref = shape.find(".//{%s}chart" % NS["c"])
                    if chart_ref is None:
                        chart_ref = shape.find(".//{%s}chart" % PML_NS)
                    rid = chart_ref.get("{%s}id" % NS["r"]) if chart_ref is not None else None
                    base["chart"] = rid
                    if rid and rid in rels:
                        base["chart_part"] = rels[rid]["target_full"]
                elif uri.endswith("/diagram"):
                    base["kind"] = "smartart"
                else:
                    base["kind"] = "graphicframe"
            else:
                base["kind"] = "other"
            out.append(base)

    walk(tree)
    return out


def _media_kind(part: str) -> str:
    ext = part.rsplit(".", 1)[-1].lower()
    return {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg",
            "gif": "image/gif", "bmp": "image/bmp", "tiff": "image/tiff",
            "emf": "image/x-emf", "wmf": "image/x-wmf", "svg": "image/svg+xml"}.get(ext, "unknown")


def _read_table(shape: ET.Element) -> dict:
    tbl = shape.find(".//{%s}tbl" % DML_NS)
    if tbl is None:
        return {"rows": [], "cols": 0, "grid_cols": []}
    grid = tbl.find("{%s}tblGrid" % DML_NS)
    cols = [int(c.get("w") or 0) for c in grid.findall("{%s}gridCol" % DML_NS)] if grid is not None else []
    rows = []
    for tr in tbl.findall("{%s}tr" % DML_NS):
        cells = []
        for tc in tr.findall("{%s}tc" % DML_NS):
            cells.append("".join(t.text or "" for t in tc.iter("{%s}t" % DML_NS)))
        rows.append({"height": int(tr.get("h") or 0), "cells": cells})
    return {"rows": rows, "cols": len(cols), "grid_cols": cols}


def chart_data(pkg: Package, chart_part: str) -> dict:
    """Cached categories/series of a chart part -- the real data binding witness."""
    root = pkg.xml(chart_part)
    out = {"chart_type": "", "categories": [], "series": [], "has_external_data": False}
    if root is None:
        return out
    ext = root.find("{%s}externalData" % NS["c"])
    out["has_external_data"] = ext is not None
    for plot, token in (("barChart", "bar"), ("lineChart", "line"), ("pieChart", "pie"),
                        ("scatterChart", "scatter"), ("areaChart", "area"),
                        ("doughnutChart", "doughnut"), ("radarChart", "radar")):
        if root.find(".//{%s}%s" % (NS["c"], plot)) is not None:
            out["chart_type"] = token
            break
    for ser in root.findall(".//{%s}ser" % NS["c"]):
        name = ""
        tx = ser.find("{%s}tx/{%s}strRef/{%s}strCache" % (NS["c"], NS["c"], NS["c"]))
        if tx is not None:
            pts = [pt.findtext("{%s}v" % NS["c"]) or "" for pt in tx.findall("{%s}pt" % NS["c"])]
            name = pts[0] if pts else ""
        cats = []
        for path in ("cat", "xVal"):
            node = ser.find("{%s}%s" % (NS["c"], path))
            if node is None:
                continue
            cache = node.find(".//{%s}strCache" % NS["c"]) or node.find(".//{%s}numCache" % NS["c"])
            if cache is None:
                continue
            cats = [pt.findtext("{%s}v" % NS["c"]) or "" for pt in cache.findall("{%s}pt" % NS["c"])]
            break
        vals = []
        node = ser.find("{%s}val" % NS["c"]) or ser.find("{%s}yVal" % NS["c"])
        if node is not None:
            cache = node.find(".//{%s}numCache" % NS["c"])
            if cache is None:
                cache = node.find(".//{%s}strCache" % NS["c"])
            if cache is not None:
                for pt in cache.findall("{%s}pt" % NS["c"]):
                    token_v = pt.findtext("{%s}v" % NS["c"]) or ""
                    try:
                        value_v = float(token_v)
                    except ValueError:
                        value_v = token_v
                    try:
                        slot = int(pt.get("idx") or 0)
                    except ValueError:
                        slot = len(vals)
                    if slot < 0 or slot >= 1048576:raise ValueError('invalid chart slot')
                    while len(vals) < slot:            # keep positional gaps aligned
                        vals.append(None)
                    if slot < len(vals):
                        vals[slot] = value_v
                    else:
                        vals.append(value_v)
                count = cache.find('{%s}ptCount' % NS['c'])
                size = int(count.get('val')) if count is not None else len(cats)
                if not 0 <= size <= 1048576:raise ValueError('invalid point count')
                vals.extend([None] * max(0,size-len(vals)))
        out["series"].append({"name": name, "values": vals})
        if cats and not out["categories"]:
            out["categories"] = cats
    return out


def notes_text(pkg: Package, notes_part: str) -> list[dict]:
    """Paragraphs of the notes body placeholder of a notesSlide part."""
    root = pkg.xml(notes_part)
    if root is None:
        return []
    tree = root.find("{%s}cSld/{%s}spTree" % (PML_NS, PML_NS))
    if tree is None:
        return []
    out = []
    for shape in tree.findall("{%s}sp" % PML_NS):
        ph_type, _ = _placeholder_of(shape)
        if ph_type == "sldImg":
            continue
        for para in shape_text(shape):
            if para["text"].strip():
                out.append(para)
    return out


def slide_notes_pairs(pkg: Package, slide_parts: list[str]) -> dict:
    """slide part -> notes part, via slide rels (real separation of notes parts)."""
    out = {}
    for part in slide_parts:
        for rel in rels_of(pkg, part):
            if rel["type"] == RT["notesSlide"]:
                out[part] = rel["target_full"]
    return out


def slide_via_layout(pkg: Package, slide_part: str) -> str | None:
    for rel in rels_of(pkg, slide_part):
        if rel["type"] == RT["slideLayout"]:
            return rel["target_full"]
    return None


def deck_slide_parts(pkg: Package, include_notes: bool = False) -> list[str]:
    presentation = parse_presentation(pkg)
    rels = {r["id"]: r for r in rels_of(pkg, "ppt/presentation.xml")}
    parts = []
    for entry in presentation["sld_id_lst"]:
        rel = rels.get(entry["rid"])
        if rel is None or rel["type"] != RT["slide"]:
            continue
        parts.append(rel["target_full"])
        if include_notes:
            notes = slide_notes_pairs(pkg, [rel["target_full"]]).get(rel["target_full"])
            if notes:
                parts.append(notes)
    return parts


def deck_inventory(pkg: Package) -> dict:
    """Inventory of a template or a populated deck (one deterministic record)."""
    presentation = parse_presentation(pkg)
    size_pt = [round(emu_to_pt(v), 3) for v in presentation["slide_size_emu"]]
    layouts = deck_layouts(pkg)
    notes_master = notes_master_part(pkg)
    slides = []
    for part in deck_slide_parts(pkg, include_notes=False):
        slides.append({"part": part, "layout": slide_via_layout(pkg, part),
                       "shapes": slide_shapes(pkg, part),
                       "notes": [p["text"] for p in
                                 notes_text(pkg, slide_notes_pairs(pkg, [part]).get(part, ""))
                                 ] if slide_notes_pairs(pkg, [part]).get(part) else []})
    return {
        "slide_size_emu": presentation["slide_size_emu"],
        "slide_size_pt": size_pt,
        "aspect": round(size_pt[0] / size_pt[1], 4) if size_pt[1] else 0,
        "masters": [{"part": l["master"], "name": l["master_name"]} for l in layouts],
        "layouts": layouts,
        "theme_fonts": theme_fonts(pkg),
        "theme_colors": theme_colors(pkg),
        "notes_master": notes_master,
        "slide_count": len(slides),
        "slides": slides,
        "part_count": len(pkg.parts),
        "media_parts": sorted(n for n in pkg.parts if n.startswith("ppt/media/")),
        "has_presprops": "ppt/presProps.xml" in pkg.parts,
        "has_viewprops": "ppt/viewProps.xml" in pkg.parts,
        "has_tablestyles": "ppt/tableStyles.xml" in pkg.parts,
    }


# ----------------------------------------------------------------------------
# writing: assemble a deck from a real template
# ----------------------------------------------------------------------------


def _slide_rel_target(part: str) -> str:
    """ppt/charts/chart1.xml -> ../charts/chart1.xml (targets live inside ppt/slides/)."""
    return "../" + part.replace("ppt/", "", 1)


def _relative_layout(slide_part: str, layout_part: str) -> str:
    """slides/slideN.xml -> ../slideLayouts/slideLayoutM.xml"""
    if not layout_part:
        return "../slideLayouts/slideLayout1.xml"
    return "../" + layout_part.replace("ppt/", "", 1)


def _escape(text: str) -> str:
    return (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


def _cjk_dominant(text: str) -> bool:
    cjk = sum(1 for ch in text if "\u3000" <= ch <= "\u9fff" or "\uff00" <= ch <= "\uffef")
    letters = sum(1 for ch in text if ch.isalpha())
    return cjk > 0 and cjk * 2 >= max(1, letters)


def run_props(size_pt: float, bold: bool = False, theme: dict | None = None,
              lang: str = "zh-CN") -> str:
    """Run properties that reference THEME font tokens, never a literal font name."""
    theme = theme or {}
    latin = theme.get("minor_latin") or "+mn-lt"
    ea = theme.get("minor_ea") or "+mn-ea"
    cs = theme.get("minor_cs") or "+mn-cs"
    for token in (latin, ea, cs):
        if not str(token).startswith("+"):
            raise ValueError("literal font name is not allowed (theme tokens only): %r" % token)
    return ('<a:rPr lang="%s" sz="%d" b="%d" dirty="0">'
            '<a:solidFill><a:schemeClr val="tx1"/></a:solidFill>'
            '<a:latin typeface="%s"/><a:ea typeface="%s"/><a:cs typeface="%s"/>'
            "</a:rPr>") % (lang, int(round(size_pt * 100)), 1 if bold else 0, latin, ea, cs)


def _tx_body(paragraphs: list[dict], theme: dict, body_pr: str = "<a:bodyPr/>",
             default_size: float = 18.0, lang: str = "zh-CN") -> str:
    parts = ["<p:txBody>%s<a:lstStyle/>" % body_pr]
    for para in paragraphs:
        text = _escape(str(para.get("text", "")))
        level = int(para.get("level", 0) or 0)
        size = float(para.get("size_pt") or default_size)
        markup = ""
        if level > 0:
            bullet = "a:buChar" if level == 1 else "a:buAutoNum"
            char = '<a:buChar char="•"/>' if level == 1 else '<a:buAutoNum type="arabicPeriod"/>'
            markup = ('<a:pPr lvl="%d" marL="%d" indent="-%d">%s<a:buFont typeface="Arial" '
                      'panose="020B0604020202020204" pitchFamily="34" charset="0"/></a:pPr>'
                      % (level, int(228600 * level), int(228600), char))
        if markup == "":
            markup = "<a:pPr algn=\"l\"/>"
        run = ""
        if text:
            run = "<a:r>%s<a:t>%s</a:t></a:r>" % (
                run_props(size, bool(para.get("bold")), theme, lang), text)
        parts.append("<a:p>%s%s<a:endParaRPr lang=\"%s\" sz=\"%d\"/></a:p>"
                     % (markup, run, lang, int(round(size * 100))))
    parts.append("</p:txBody>")
    return "".join(parts)


def _ph_sp(shape_id: int, ph_type: str, ph_idx: str | None, geom: dict,
           paragraphs: list[dict], theme: dict, name: str,
           default_size: float, body_pr: str = "<a:bodyPr/>", lang: str = "zh-CN") -> str:
    ph = '<p:ph type="%s"' % ph_type
    if ph_idx is not None:
        ph += ' idx="%s"' % ph_idx
    ph += "/>"
    return ('<p:sp><p:nvSpPr><p:cNvPr id="%d" name="%s"/>'
            '<p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr><p:nvPr>%s</p:nvPr></p:nvSpPr>'
            "<p:spPr><a:xfrm>%s</a:xfrm><a:prstGeom prst=\"rect\"><a:avLst/></a:prstGeom></p:spPr>"
            "%s</p:sp>" % (shape_id, _escape(name), ph, _xfrm_xml(geom),
                           _tx_body(paragraphs, theme, body_pr, default_size, lang)))


def _xfrm_xml(geom: dict) -> str:
    return ('<a:off x="%d" y="%d"/><a:ext cx="%d" cy="%d"/>'
            % (int(geom["x"]), int(geom["y"]), int(geom["cx"]), int(geom["cy"])))


def picture_xml(shape_id: int, name: str, descr: str, rid: str, geom: dict) -> str:
    return ('<p:pic><p:nvPicPr><p:cNvPr id="%d" name="%s" descr="%s"/>'
            '<p:cNvPicPr><a:picLocks noChangeAspect="1"/></p:cNvPicPr><p:nvPr/></p:nvPicPr>'
            '<p:blipFill><a:blip r:embed="%s"/><a:stretch><a:fillRect/></a:stretch></p:blipFill>'
            '<p:spPr><a:xfrm>%s</a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom>'
            '<a:ln><a:noFill/></a:ln></p:spPr></p:pic>') % (
        shape_id, _escape(name), _escape(descr), rid, _xfrm_xml(geom))


def table_xml(shape_id: int, name: str, geom: dict, table: dict,
              rows: list[list[str]], sizes: list[float] | None = None) -> str:
    grid_cols = table.get("grid_cols") or []
    ncols = max(1, len(rows[0]) if rows else len(grid_cols) or 1)
    if len(grid_cols) != ncols:
        total = geom["cx"]
        grid_cols = [int(total / ncols)] * ncols
    row_h = int(geom["cy"] / max(1, len(rows)))
    tr = []
    for r_index, row in enumerate(rows):
        cells = []
        for c_index in range(ncols):
            value = row[c_index] if c_index < len(row) else ""
            size = (sizes or [])[c_index] if sizes and c_index < len(sizes) else 12.0
            cells.append('<a:tc><a:txBody><a:bodyPr/><a:lstStyle/><a:p>%s</a:p></a:txBody>'
                         '<a:tcPr%s/></a:tc>'
                         % ("<a:r>%s<a:t>%s</a:t></a:r>" % (
                             run_props(size, r_index == 0, {}, "zh-CN"), _escape(value))
                            if value else "",
                            ' anchor="ctr"' if r_index == 0 else ""))
        tr.append('<a:tr h="%d">%s</a:tr>' % (row_h, "".join(cells)))
    return ('<p:graphicFrame><p:nvGraphicFramePr><p:cNvPr id="%d" name="%s"/>'
            '<p:cNvGraphicFramePr><a:graphicFrameLocks noGrp="1"/></p:cNvGraphicFramePr>'
            "<p:nvPr/></p:nvGraphicFramePr><p:xfrm>%s</p:xfrm>"
            '<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/table">'
            '<a:tbl><a:tblPr firstRow="1" bandRow="1"><a:tableStyleId>'
            "{5C22544A-7EE6-4342-B048-85BDC9FD1C3A}</a:tableStyleId></a:tblPr>"
            '<a:tblGrid>%s</a:tblGrid>%s</a:tbl></a:graphicData></a:graphic></p:graphicFrame>'
            ) % (shape_id, _escape(name), _xfrm_xml(geom),
                 "".join('<a:gridCol w="%d"/>' % w for w in grid_cols), "".join(tr))


def chart_frame_xml(shape_id: int, name: str, geom: dict, chart_rid: str) -> str:
    return ('<p:graphicFrame><p:nvGraphicFramePr><p:cNvPr id="%d" name="%s"/>'
            '<p:cNvGraphicFramePr><a:graphicFrameLocks noGrp="1"/></p:cNvGraphicFramePr>'
            "<p:nvPr/></p:nvGraphicFramePr><p:xfrm>%s</p:xfrm>"
            '<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/chart">'
            '<c:chart xmlns:c="%s" xmlns:r="%s" r:id="%s"/>'
            "</a:graphicData></a:graphic></p:graphicFrame>") % (
        shape_id, _escape(name), _xfrm_xml(geom), NS["c"], NS["r"], chart_rid)


def chart_xml(categories: list[str], series: list[dict], title: str,
              value_format: str = "General") -> str:
    """A real editable chart part with cached literal data (data binding witness)."""
    ser_xml = []
    for s_index, entry in enumerate(series):
        column = chr(66 + s_index)
        cats = "".join('<c:pt idx="%d"><c:v>%s</c:v></c:pt>' % (i, _escape(str(item)))
                       for i, item in enumerate(categories))
        vals = "".join('<c:pt idx="%d"><c:v>%s</c:v></c:pt>' % (i, _escape(str(value)))
                       for i, value in enumerate(entry.get("values", []))
                       if isinstance(value, (int, float)) and not isinstance(value, bool))
        values_count = len(categories) or len(entry.get("values", []))
        rows_end = len(categories) + 1
        ser_xml.append(
            '<c:ser><c:idx val="' + str(s_index) + '"/><c:order val="' + str(s_index) + '"/>'
            '<c:tx><c:strRef><c:f>Sheet1!$' + column + '$1</c:f><c:strCache>'
            '<c:ptCount val="1"/><c:pt idx="0"><c:v>' + _escape(str(entry.get("name", ""))) +
            '</c:v></c:pt></c:strCache></c:strRef></c:tx>'
            '<c:spPr><a:solidFill><a:schemeClr val="accent' + str((s_index % 6) + 1) +
            '"/></a:solidFill><a:ln><a:noFill/></a:ln></c:spPr>'
            '<c:cat><c:strRef><c:f>Sheet1!$A$2:$A$' + str(rows_end) + '</c:f><c:strCache>'
            '<c:ptCount val="' + str(len(categories)) + '"/>' + cats +
            '</c:strCache></c:strRef></c:cat>'
            '<c:val><c:numRef><c:f>Sheet1!$' + column + '$2:$' + column + '$' + str(rows_end) +
            '</c:f><c:numCache><c:formatCode>' + _escape(value_format) +
            '</c:formatCode><c:ptCount val="' + str(values_count) + '"/>' + vals +
            '</c:numCache></c:numRef></c:val></c:ser>')
    if title:
        title_xml = ('<c:title><c:tx><c:rich><a:bodyPr/><a:lstStyle/><a:p><a:r>' +
                     run_props(12.0) + '<a:t>' + _escape(title) + '</a:t></a:r></a:p></c:rich></c:tx>'
                     '<c:overlay val="0"/></c:title><c:autoTitleDeleted val="0"/>')
    else:
        title_xml = '<c:autoTitleDeleted val="1"/>'
    return ('<c:chartSpace ' + NS_DECL_CHART + '><c:date1904 val="0"/><c:lang val="zh-CN"/>'
            '<c:roundedCorners val="0"/><c:chart>' + title_xml + '<c:plotArea><c:layout/>'
            '<c:barChart><c:barDir val="col"/><c:grouping val="clustered"/>'
            '<c:varyColors val="0"/>' + "".join(ser_xml) + '<c:gapWidth val="80"/>'
            '<c:axId val="111111111"/><c:axId val="222222222"/></c:barChart>'
            '<c:catAx><c:axId val="111111111"/><c:scaling><c:orientation val="minMax"/></c:scaling>'
            '<c:delete val="0"/><c:axPos val="b"/><c:crossAx val="222222222"/></c:catAx>'
            '<c:valAx><c:axId val="222222222"/><c:scaling><c:orientation val="minMax"/></c:scaling>'
            '<c:delete val="0"/><c:axPos val="l"/><c:crossAx val="111111111"/></c:valAx>'
            '<c:spPr><a:noFill/><a:ln><a:noFill/></a:ln></c:spPr></c:plotArea>'
            '<c:legend><c:legendPos val="b"/><c:overlay val="0"/></c:legend>'
            '<c:plotVisOnly val="1"/><c:dispBlanksAs val="gap"/></c:chart>'
            '<c:spPr><a:noFill/><a:ln><a:noFill/></a:ln></c:spPr>'
            '<c:txPr><a:bodyPr/><a:lstStyle/><a:p><a:pPr><a:defRPr sz="1100"/></a:pPr>'
            '<a:endParaRPr lang="zh-CN"/></a:p></c:txPr>'
            '<c:externalData r:id="rId1"><c:autoUpdate val="0"/></c:externalData>'
            '</c:chartSpace>')


def workbook_xml(categories: list[str], series: list[dict], sheet_name: str = "Sheet1") -> bytes:
    """Minimal but structurally complete .xlsx holding the chart's data."""
    entries = list(series)
    strings = ([_escape(str(c)) for c in categories]
               + [_escape(str(entry.get("name", ""))) for entry in entries])
    header = "".join('<c r="%s1" t="s"><v>%d</v></c>' % (chr(66 + i), len(categories) + i)
                     for i in range(len(entries)))
    cells = '<row r="1">' + header + '</row>'
    for r_index, cat in enumerate(categories):
        cells += '<row r="%d">' % (r_index+2)
        cells += ('<c r="A%d" t="s"><v>%d</v></c>' % (r_index + 2, r_index))
        for s_index, entry in enumerate(entries):
            values = entry.get("values", [])
            if r_index < len(values) and values[r_index] is not None \
                    and values[r_index] != "":
                cells += '<c r="%s%d"><v>%s</v></c>' % (chr(66 + s_index), r_index + 2,
                                                        values[r_index])
        cells += '</row>'
    sheet = (XML_DECL + '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
             "<sheetPr/><dimension ref=\"A1:%s%d\"/><sheetViews><sheetView workbookViewId=\"0\"/>"
             "</sheetViews><sheetFormatPr defaultRowHeight=\"15\"/>"
             "<sheetData>%s</sheetData></worksheet>") % (
        chr(65 + len(entries)), len(categories) + 1, cells)
    shared = (XML_DECL + '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
              'count="%d" uniqueCount="%d">%s</sst>') % (
        len(strings), len(strings), "".join("<si><t>%s</t></si>" % s for s in strings))
    styles = (XML_DECL + '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
              '<fonts count="1"><font><sz val="11"/><name val="Calibri"/></font></fonts>'
              '<fills count="2"><fill><patternFill patternType="none"/></fill>'
              '<fill><patternFill patternType="gray125"/></fill></fills>'
              '<borders count="1"><border/></borders>'
              '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
              '<cellXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/></cellXfs>'
              "</styleSheet>")
    workbook = (XML_DECL + '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
               'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
               '<sheets><sheet name="%s" sheetId="1" r:id="rId1"/></sheets></workbook>') % sheet_name
    wb_rels = (XML_DECL + '<Relationships xmlns="%s">'
               '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/'
               '2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
               '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/'
               '2006/relationships/sharedStrings" Target="sharedStrings.xml"/>'
               '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/'
               '2006/relationships/styles" Target="styles.xml"/></Relationships>') % REL_NS
    root_rels = (XML_DECL + '<Relationships xmlns="%s">'
                 '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/'
                 '2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>') % REL_NS
    ct = (XML_DECL + "<Types %s>"
          '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
          '<Default Extension="xml" ContentType="application/xml"/>'
          '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-'
          'officedocument.spreadsheetml.sheet.main+xml"/>'
          '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-'
          'officedocument.spreadsheetml.worksheet+xml"/>'
          '<Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.openxmlformats-'
          'officedocument.spreadsheetml.sharedStrings+xml"/>'
          '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-'
          'officedocument.spreadsheetml.styles+xml"/></Types>') % NS_DECL_CT
    return {
        "[Content_Types].xml": ct.encode(), "_rels/.rels": root_rels.encode(),
        "xl/workbook.xml": workbook.encode(), "xl/_rels/workbook.xml.rels": wb_rels.encode(),
        "xl/worksheets/sheet1.xml": sheet.encode(), "xl/sharedStrings.xml": shared.encode(),
        "xl/styles.xml": styles.encode(),
    }


def build_package(template: Package | None, plan: dict, inventory: dict, *,
                  media: dict[str, bytes] | None = None,
                  theme: dict | None = None, slide_size_emu: list[int] | None = None,
                  notes_master: str | None = None,
                  template_parts: str = "verbatim",
                  lang: str = "zh-CN") -> tuple[dict[str, bytes], dict]:
    """Assemble presentation parts. Returns (parts, build_record).

    guarantee: every template part except ppt/presentation.xml,
    ppt/_rels/presentation.xml.rels and [Content_Types].xml is copied
    byte-identical; new slides only reference layout placeholders by idx/type.
    """
    media = media or {}
    theme = theme or (inventory.get("theme_fonts") if inventory else {}) or {}
    record = {"slides": [], "charts": [], "media": [], "notes": [], "warnings": []}
    parts: dict[str, bytes] = {}

    bundled = template is None
    if bundled:
        template = Package(default_template_parts(theme))
    for name, raw in template.parts.items():
        if name in ("ppt/presentation.xml", "ppt/_rels/presentation.xml.rels",
                    "[Content_Types].xml"):
            continue
        if name.startswith("ppt/slides/") or name.startswith("ppt/notesSlides/"):
            continue  # a starting deck's pages are replaced, its masters stay
        if name.startswith("ppt/charts/") or name.startswith("ppt/embeddings/"):
            continue
        parts[name] = raw
    record["template_source"] = "bundled_default" if bundled else "supplied"
    record["template_verbatim_parts"] = len(parts)

    # presentation.xml -------------------------------------------------------
    size = slide_size_emu or (inventory.get("slide_size_emu") if inventory else None) or [12192000, 6858000]
    default_style = ""
    if template is not None:
        pres_root = template.xml("ppt/presentation.xml")
        if pres_root is not None:
            node = pres_root.find("{%s}defaultTextStyle" % PML_NS)
            if node is not None:
                default_style = ET.tostring(node, encoding="unicode")
    masters = []
    if template is not None:
        for rel in rels_of(template, "ppt/presentation.xml"):
            if rel["type"] == RT["slideMaster"]:
                masters.append(rel)
    if not masters:
        masters = [{"id": "rId1", "target_full": "ppt/slideMasters/slideMaster1.xml"}]
    pres_parts = ['<p:sldMasterIdLst>']
    master_rid_map = {}
    rid_counter = 1
    for master in masters:
        rid = "rId%d" % rid_counter
        rid_counter += 1
        master_rid_map[master["target_full"]] = rid
        pres_parts.append('<p:sldMasterId id="%s" r:id="%s"/>'
                          % ("2147483648" if len(master_rid_map) == 1 else
                             str(2147483648 + len(master_rid_map) - 1), rid))
    pres_parts.append("</p:sldMasterIdLst>")
    slide_ids = []
    for index in range(len(plan.get("slides", []))):
        slide_ids.append({"rid": "rId%d" % rid_counter, "part": "ppt/slides/slide%d.xml" % (index + 1),
                          "id": str(256 + index * 2)})
        rid_counter += 1
    pres_parts.append("<p:sldIdLst>%s</p:sldIdLst>"
                      % "".join('<p:sldId id="%s" r:id="%s"/>' % (s["id"], s["rid"]) for s in slide_ids))
    pres_parts.append('<p:sldSz cx="%d" cy="%d"/>' % (int(size[0]), int(size[1])))
    pres_parts.append('<p:notesSz cx="6858000" cy="9144000"/>')
    extra_rids = {}
    for token, target in (("presProps", "ppt/presProps.xml"), ("viewProps", "ppt/viewProps.xml"),
                          ("tableStyles", "ppt/tableStyles.xml")):
        if target in parts:
            extra_rids[token] = {"rid": "rId%d" % rid_counter, "target": target}
            rid_counter += 1
    if notes_master and notes_master in parts:
        extra_rids["notesMaster"] = {"rid": "rId%d" % rid_counter, "target": notes_master}
        rid_counter += 1
    if template is not None:
        for rel in rels_of(template, "ppt/presentation.xml"):
            if rel["type"] == RT["theme"] and rel["target_full"] in parts:
                extra_rids["theme"] = {"rid": "rId%d" % rid_counter,
                                       "target": rel["target_full"]}
                rid_counter += 1
    if default_style:
        pres_parts.append(default_style)
    parts["ppt/presentation.xml"] = (XML_DECL + '<p:presentation %s saveSubsetFonts="1">%s'
                                     "</p:presentation>" % (NS_DECL_SLIDE, "".join(pres_parts))).encode()

    # presentation rels ------------------------------------------------------
    rels_xml = ['<Relationships xmlns="%s">' % REL_NS]
    for master, rid in master_rid_map.items():
        rels_xml.append('<Relationship Id="%s" Type="%s" Target="%s"/>'
                        % (rid, RT["slideMaster"], master.replace("ppt/", "", 1)))
    for entry in slide_ids:
        rels_xml.append('<Relationship Id="%s" Type="%s" Target="%s"/>'
                        % (entry["rid"], RT["slide"], entry["part"].replace("ppt/", "", 1)))
    type_map = {"presProps": RT["presProps"], "viewProps": RT["viewProps"],
                "tableStyles": RT["tableStyles"], "notesMaster": RT["notesMaster"],
                "theme": RT["theme"]}
    for token, spec in extra_rids.items():
        target = spec["target"]
        rels_xml.append('<Relationship Id="%s" Type="%s" Target="%s"/>'
                        % (spec["rid"], type_map[token], target.replace("ppt/", "", 1)
                           if token != "theme" else target.replace("ppt/", "", 1)))
    rels_xml.append("</Relationships>")
    parts["ppt/_rels/presentation.xml.rels"] = (XML_DECL + "".join(rels_xml)).encode()

    # slides ----------------------------------------------------------------
    chart_index = 0
    media_index = 0
    media_names = {}
    for index, slide in enumerate(plan.get("slides", []), start=1):
        slide_part = "ppt/slides/slide%d.xml" % index
        rels: list[dict] = []
        rid_counter_local = 1
        layout_part = slide.get("_layout_part") or (inventory.get("layouts") or [{}])[0].get("part")
        if not layout_part:
            record["warnings"].append("no layout available for slide %d" % index)
        slide_rels = [{"rid": "rId%d" % rid_counter_local, "type": RT["slideLayout"],
                       "target": _relative_layout(slide_part, layout_part)}]
        rid_counter_local += 1
        shapes_xml = []
        shape_id = 2

        for block in slide.get("_blocks", []):
            kind = block.get("kind")
            if kind == "text":
                placeholder = block.get("placeholder") or {}
                ph_type = block.get("ph_type") or ("ctrTitle" if block.get("is_title") else "body")
                ph_idx = block.get("ph_idx")
                if ph_type in ("ctrTitle", "title"):
                    ph_idx = None
                geom = block["geom"]
                shapes_xml.append(_ph_sp(shape_id, ph_type, ph_idx, geom,
                                        block.get("paragraphs", []), theme,
                                        block.get("name") or ("Title %d" % shape_id),
                                        float(block.get("size_pt") or 22.0),
                                        block.get("body_pr") or "<a:bodyPr/>", lang))
                shape_id += 1
            elif kind == "picture":
                name = "Picture %d" % shape_id
                geom = block["geom"]
                media_part = block.get("media_part")
                if media_part not in media_names:
                    media_index += 1
                    target_name = "ppt/media/image%d.%s" % (
                        media_index, media_part.rsplit(".", 1)[-1].lower())
                    media_names[media_part] = {"part": target_name,
                                               "rid": "rId%d" % rid_counter_local}
                    slide_rels.append({"rid": "rId%d" % rid_counter_local, "type": RT["image"],
                                       "target": _slide_rel_target(target_name)})
                    parts[target_name] = media[media_part]
                    record["media"].append({"source": media_part, "part": target_name,
                                            "bytes": len(media[media_part])})
                    rid_counter_local += 1
                rid = media_names[media_part]["rid"]
                shapes_xml.append(picture_xml(shape_id, name, block.get("descr") or "", rid, geom))
                shape_id += 1
            elif kind == "table":
                shapes_xml.append(table_xml(shape_id, "Table %d" % shape_id, block["geom"],
                                            block.get("table") or {},
                                            block.get("rows") or [],
                                            block.get("sizes")))
                shape_id += 1
            elif kind == "chart":
                chart_index += 1
                chart_part = "ppt/charts/chart%d.xml" % chart_index
                chart_rid = "rId%d" % rid_counter_local
                slide_rels.append({"rid": chart_rid, "type": RT["chart"],
                                   "target": "../charts/chart%d.xml" % chart_index})
                rid_counter_local += 1
                parts[chart_part] = chart_xml(block.get("categories") or [],
                                              block.get("series") or [],
                                              block.get("title") or "",
                                              block.get("number_format") or "General").encode()
                book_index = chart_index
                book_part = "ppt/embeddings/Microsoft_Excel_Worksheet%d.xlsx" % book_index
                book_rid = "rId%d" % rid_counter_local
                slide_rels.append({"rid": book_rid, "type": RT["package"],
                                   "target": "../embeddings/Microsoft_Excel_Worksheet%d.xlsx"
                                             % book_index})
                rid_counter_local += 1
                import io as _io
                book_buffer = _io.BytesIO()
                deterministic_zip(book_buffer,
                                  workbook_xml(block.get("categories") or [],
                                               block.get("series") or []))
                parts[book_part] = book_buffer.getvalue()
                chart_rels = [{"rid": "rId1", "type": RT["package"],
                               "target": "../embeddings/Microsoft_Excel_Worksheet%d.xlsx" % book_index}]
                parts["ppt/charts/_rels/chart%d.xml.rels" % chart_index] = (
                    XML_DECL + '<Relationships xmlns="%s">'
                    '<Relationship Id="rId1" Type="%s" '
                    'Target="../embeddings/Microsoft_Excel_Worksheet%d.xlsx"/>'
                    "</Relationships>" % (REL_NS, RT["package"], book_index)).encode()
                shapes_xml.append(chart_frame_xml(shape_id, "Chart %d" % shape_id, block["geom"],
                                                  chart_rid))
                shape_id += 1
                record["charts"].append({"part": chart_part, "workbook": book_part,
                                         "categories": len(block.get("categories") or []),
                                         "series": len(block.get("series") or []),
                                         "external_data_rid": "rId1",
                                         "rels": chart_rels})
        # notes part: strictly separate from slide text
        notes = slide.get("speaker_notes")
        notes_rid = None
        if notes:
            notes_part = "ppt/notesSlides/notesSlide%d.xml" % index
            notes_rid = "rId%d" % rid_counter_local
            slide_rels.append({"rid": notes_rid, "type": RT["notesSlide"],
                               "target": "../notesSlides/notesSlide%d.xml" % index})
            rid_counter_local += 1
            paras = [{"text": line, "level": 0, "size_pt": 12.0}
                     for line in notes.split("\n") if line.strip()]
            ph_idx = "1"
            geom = {"x": 685800, "y": 4343400, "cx": 5486400, "cy": 4114800}
            notes_parts = ['<p:notes %s>' % NS_DECL_SLIDE, "<p:cSld><p:spTree>",
                           '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/>'
                           "</p:nvGrpSpPr><p:grpSpPr><a:xfrm><a:off x=\"0\" y=\"0\"/>"
                           "<a:ext cx=\"0\" cy=\"0\"/><a:chOff x=\"0\" y=\"0\"/>"
                           "<a:chExt cx=\"0\" cy=\"0\"/></a:xfrm></p:grpSpPr>",
                           _ph_sp(2, "body", ph_idx, geom, paras, theme,
                                  "Notes Placeholder 1", 12.0),
                           "</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr>",
                           "</p:notes>"]
            parts[notes_part] = "".join(notes_parts).encode()
            notes_rels = [{"rid": "rId1", "type": RT["slide"], "target": "../slides/slide%d.xml" % index}]
            if notes_master:
                notes_rels.append({"rid": "rId2", "type": RT["notesMaster"],
                                   "target": "../" + notes_master.replace("ppt/", "")})
            parts["ppt/notesSlides/_rels/notesSlide%d.xml.rels" % index] = (
                XML_DECL + '<Relationships xmlns="%s">%s</Relationships>'
                % (REL_NS, "".join('<Relationship Id="%s" Type="%s" Target="%s"/>'
                                   % (r["rid"], r["type"], r["target"]) for r in notes_rels))).encode()
            record["notes"].append({"part": notes_part, "chars": len(notes)})
        slide_root = "".join([
            '<p:sld %s>' % NS_DECL_SLIDE, "<p:cSld><p:spTree>",
            '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>',
            '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/>'
            '<a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>',
            "".join(shapes_xml), "</p:spTree></p:cSld>",
            "<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr>", "</p:sld>"])
        parts[slide_part] = slide_root.encode()
        parts["ppt/slides/_rels/slide%d.xml.rels" % index] = (
            XML_DECL + '<Relationships xmlns="%s">%s</Relationships>'
            % (REL_NS, "".join('<Relationship Id="%s" Type="%s" Target="%s"/>'
                               % (r["rid"], r["type"], r["target"]) for r in slide_rels))).encode()
        record["slides"].append({"part": slide_part, "layout": layout_part,
                                 "blocks": len(slide.get("_blocks", [])),
                                 "notes_part": ("ppt/notesSlides/notesSlide%d.xml" % index) if notes else None,
                                 "speaker_notes_chars": len(notes or "")})

    # content types ---------------------------------------------------------
    parts["[Content_Types].xml"] = _content_types(parts, template).encode()
    return parts, record


def _content_types(parts: dict[str, bytes], template: Package | None) -> str:
    defaults = {"rels": "application/vnd.openxmlformats-package.relationships+xml",
                "xml": "application/xml", "png": "image/png", "jpeg": "image/jpeg",
                "jpg": "image/jpeg", "gif": "image/gif", "bmp": "image/bmp",
                "xlsx": CT_XLSX}
    if template is not None:
        for ext, ct in content_type_defaults(template).items():
            defaults.setdefault(ext, ct)
    overrides = {}
    for name in parts:
        if name.endswith(".xml.rels") or not name.endswith(".xml"):
            continue
        override = _override_for(name)
        if override:
            overrides[name] = override
    return (XML_DECL + "<Types %s>%s%s</Types>" % (
        NS_DECL_CT,
        "".join('<Default Extension="%s" ContentType="%s"/>' % (e, c)
                for e, c in sorted(defaults.items())),
        "".join('<Override PartName="/%s" ContentType="%s"/>' % (p, c)
                for p, c in sorted(overrides.items())))) + "\n"


def _override_for(name: str) -> str | None:
    if name == "ppt/presentation.xml":
        return CT_PRESENTATION
    if re.match(r"ppt/slides/slide\d+\.xml", name):
        return CT_SLIDE
    if re.match(r"ppt/notesSlides/notesSlide\d+\.xml", name):
        return CT_NOTES_SLIDE
    if re.match(r"ppt/notesMasters/notesMaster\d+\.xml", name):
        return CT_NOTES_MASTER
    if re.match(r"ppt/slideMasters/slideMaster\d+\.xml", name):
        return CT_SLIDE_MASTER
    if re.match(r"ppt/slideLayouts/slideLayout\d+\.xml", name):
        return CT_SLIDE_LAYOUT
    if re.match(r"ppt/charts/chart\d+\.xml", name):
        return CT_CHART
    if re.match(r"ppt/themes?/theme\d+\.xml", name) or re.match(r"ppt/theme/theme\d+\.xml", name):
        return CT_THEME
    if name == "ppt/presProps.xml":
        return CT_PRES_PROPS
    if name == "ppt/viewProps.xml":
        return CT_VIEW_PROPS
    if name == "ppt/tableStyles.xml":
        return CT_TABLE_STYLES
    if name.startswith("docProps/core.xml"):
        return "application/vnd.openxmlformats-package.core-properties+xml"
    if name.startswith("docProps/app.xml"):
        return "application/vnd.openxmlformats-officedocument.extended-properties+xml"
    return None


def default_template_parts(theme: dict | None = None) -> dict[str, bytes]:
    """Bundled fallback template: 1 master, 4 layouts, theme, props.

    Used ONLY when the case supplies no target template, and recorded as
    template_source='bundled_default' so nobody mistakes it for the organizer's.
    """
    theme = theme or {}
    major = theme.get("major_latin") or "Calibri Light"
    minor = theme.get("minor_latin") or "Calibri"
    ea_major = theme.get("major_ea") or "等线 Light"
    ea_minor = theme.get("minor_ea") or "等线"
    colors = {"dk1": "000000", "lt1": "FFFFFF", "dk2": "44546A", "lt2": "E7E6E6",
              "accent1": "4472C4", "accent2": "ED7D31", "accent3": "A5A5A5",
              "accent4": "FFC000", "accent5": "5B9BD5", "accent6": "70AD47",
              "hlink": "0563C1", "folHlink": "954F72"}
    clr_scheme = "".join('<a:%s><a:srgbClr val="%s"/></a:%s>' % (k, v, k)
                         for k, v in sorted(colors.items()))
    font_scheme = (
        '<a:fontScheme name="Office"><a:majorFont><a:latin typeface="%s"/>'
        '<a:ea typeface="%s"/><a:cs typeface=""/></a:majorFont>'
        '<a:minorFont><a:latin typeface="%s"/><a:ea typeface="%s"/>'
        '<a:cs typeface=""/></a:minorFont></a:fontScheme>' % (major, ea_major, minor, ea_minor))
    theme_xml = (XML_DECL + '<a:theme xmlns:a="%s" name="Office Theme">'
                '<a:themeElements><a:clrScheme name="Office">%s</a:clrScheme>%s'
                '<a:fmtScheme name="Office">'
                '<a:fillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:fillStyleLst>'
                '<a:lnStyleLst><a:ln w="6350"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln></a:lnStyleLst>'
                '<a:effectStyleLst><a:effectStyle><a:effectLst/></a:effectStyle></a:effectStyleLst>'
                '<a:bgFillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:bgFillStyleLst>'
                "</a:fmtScheme></a:themeElements></a:theme>") % (DML_NS, clr_scheme, font_scheme)
    layouts = {
        "slideLayout1": {"name": "Title Slide", "type": "title",
                         "phs": [("ctrTitle", None, "Title 1", 685800, 1371600, 10820400, 2743200),
                                 ("subTitle", "1", "Subtitle 2", 1371600, 4343400, 9764400, 1447800)]},
        "slideLayout2": {"name": "Title and Content", "type": "obj",
                         "phs": [("title", None, "Title 1", 685800, 274638, 10820400, 1143000),
                                 ("body", "1", "Content Placeholder 2", 685800, 1600200, 10820400, 3962400)]},
        "slideLayout3": {"name": "Blank", "type": "blank",
                         "phs": [("title", None, "Title 1", 685800, 274638, 10820400, 1143000)]},
        "slideLayout4": {"name": "Two Content", "type": "twoObj",
                         "phs": [("title", None, "Title 1", 685800, 274638, 10820400, 1143000),
                                 ("body", "1", "Content Placeholder 2", 685800, 1600200, 5156190, 3962400),
                                 ("body", "2", "Content Placeholder 3", 6172200, 1600200, 5156190, 3962400)]},
    }
    parts = {"ppt/theme/theme1.xml": theme_xml.encode(),
             "ppt/presProps.xml": (XML_DECL + '<p:presentationPr %s><p:showPr/></p:presentationPr>'
                                  % NS_DECL_SLIDE).encode(),
             "ppt/viewProps.xml": (XML_DECL + '<p:viewPr %s><p:normalViewPr/></p:viewPr>'
                                   % NS_DECL_SLIDE).encode(),
             "ppt/tableStyles.xml": (XML_DECL + '<p:tblStyles xmlns:p="%s"><p:tblStyle/>'
                                     "</p:tblStyles>" % PML_NS).encode(),
             }
    layout_links = []
    for index, name in enumerate(sorted(layouts), start=1):
        spec = layouts[name]
        ph_xml = []
        for order, (ph_type, ph_idx, ph_name, x, y, cx, cy) in enumerate(spec["phs"], start=2):
            idx_attr = ' idx="%s"' % ph_idx if ph_idx else ""
            ph_xml.append(
                '<p:sp><p:nvSpPr><p:cNvPr id="%d" name="%s"/><p:cNvSpPr/>'
                '<p:nvPr><p:ph type="%s"%s/></p:nvPr></p:nvSpPr>'
                '<p:spPr><a:xfrm><a:off x="%d" y="%d"/><a:ext cx="%d" cy="%d"/></a:xfrm>'
                '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>'
                "<p:txBody><a:bodyPr/><a:lstStyle/><a:p/></p:txBody></p:sp>"
                % (order, ph_name, ph_type, idx_attr, x, y, cx, cy))
        parts["ppt/slideLayouts/slideLayout%d.xml" % index] = (
            XML_DECL + '<p:sldLayout %s type="%s" preserve="1">'
            '<p:cSld name="%s"><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/>'
            "<p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>"
            "<p:grpSpPr><a:xfrm><a:off x=\"0\" y=\"0\"/><a:ext cx=\"0\" cy=\"0\"/>"
            "<a:chOff x=\"0\" y=\"0\"/><a:chExt cx=\"0\" cy=\"0\"/></a:xfrm></p:grpSpPr>"
            "%s</p:spTree></p:cSld>"
            "<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sldLayout>"
            % (NS_DECL_SLIDE, spec["type"], name, "".join(ph_xml))).encode()
        parts["ppt/slideLayouts/_rels/slideLayout%d.xml.rels" % index] = (
            XML_DECL + '<Relationships xmlns="%s"><Relationship Id="rId1" '
            'Type="%s" Target="../slideMasters/slideMaster1.xml"/></Relationships>'
            % (REL_NS, RT["slideMaster"])).encode()
    master_ph = []
    for order, (ph_type, x, y, cx, cy) in enumerate(
            [("title", 685800, 274638, 10820400, 1143000),
             ("body", 685800, 1600200, 10820400, 3962400),
             ("ftr", 685800, 6356350, 8229600, 365125),
             ("sldNum", 9906000, 6356350, 1473200, 365125)], start=2):
        master_ph.append('<p:sp><p:nvSpPr><p:cNvPr id="%d" name="Placeholder %d"/>'
                         '<p:cNvSpPr/><p:nvPr><p:ph type="%s"/></p:nvPr></p:nvSpPr>'
                         '<p:spPr><a:xfrm><a:off x="%d" y="%d"/><a:ext cx="%d" cy="%d"/>'
                         '</a:xfrm></p:spPr><p:txBody><a:bodyPr/>'
                         '<a:lstStyle/><a:p/></p:txBody></p:sp>'
                         % (order, order, ph_type, x, y, cx, cy))
    parts["ppt/slideMasters/slideMaster1.xml"] = (
        XML_DECL + '<p:sldMaster %s><p:cSld><p:spTree><p:nvGrpSpPr>'
        '<p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>'
        "%s</p:spTree></p:cSld><p:clrMap bg1=\"lt1\" tx1=\"dk1\" bg2=\"lt2\" tx2=\"dk2\" "
        'accent1="accent1" accent2="accent2" accent3="accent3" accent4="accent4" '
        'accent5="accent5" accent6="accent6" hlink="hlink" folHlink="folHlink"/>'
        "<p:sldLayoutIdLst>%s</p:sldLayoutIdLst>"
        "<p:txStyles><p:titleStyle/><p:bodyStyle/><p:otherStyle/></p:txStyles>"
        "</p:sldMaster>" % (
        NS_DECL_SLIDE, "".join(master_ph),
        "".join('<p:sldLayoutId id="%d" r:id="rId%d"/>' % (2147483649 + i, i + 1)
                for i in range(len(sorted(layouts)))))).encode()
    master_rels = ['<Relationships xmlns="%s">' % REL_NS]
    for i in range(len(sorted(layouts))):
        master_rels.append('<Relationship Id="rId%d" Type="%s" Target="../slideLayouts/slideLayout%d.xml"/>'
                           % (i + 1, RT["slideLayout"], i + 1))
    master_rels.append('<Relationship Id="rId%d" Type="%s" Target="../theme/theme1.xml"/>'
                       % (len(sorted(layouts)) + 1, RT["theme"]))
    master_rels.append("</Relationships>")
    parts["ppt/slideMasters/_rels/slideMaster1.xml.rels"] = (
        XML_DECL + "".join(master_rels)).encode()
    parts["ppt/presentation.xml"] = (
        XML_DECL + '<p:presentation %s saveSubsetFonts="1">'
        '<p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst>'
        '<p:sldIdLst/><p:sldSz cx="12192000" cy="6858000"/>'
        '<p:notesSz cx="6858000" cy="9144000"/></p:presentation>' % NS_DECL_SLIDE).encode()
    parts["ppt/_rels/presentation.xml.rels"] = (
        XML_DECL + '<Relationships xmlns="%s">'
        '<Relationship Id="rId1" Type="%s" Target="slideMasters/slideMaster1.xml"/>'
        '<Relationship Id="rId2" Type="%s" Target="presProps.xml"/>'
        '<Relationship Id="rId3" Type="%s" Target="viewProps.xml"/>'
        '<Relationship Id="rId4" Type="%s" Target="tableStyles.xml"/>'
        '<Relationship Id="rId5" Type="%s" Target="theme/theme1.xml"/>'
        "</Relationships>" % (REL_NS, RT["slideMaster"], RT["presProps"], RT["viewProps"],
                              RT["tableStyles"], RT["theme"])).encode()
    parts["[Content_Types].xml"] = _content_types(parts, None).encode()
    return parts


# ----------------------------------------------------------------------------
# validation helpers
# ----------------------------------------------------------------------------


def xml_wellformed(raw: bytes) -> bool:
    try:
        ET.fromstring(raw)
        return True
    except ET.ParseError:
        return False


def all_parts_wellformed(pkg: Package) -> dict:
    bad = []
    for name in pkg.parts:
        if name.endswith(".xml") or name.endswith(".rels"):
            if not xml_wellformed(pkg.parts[name]):
                bad.append(name)
        elif name.endswith((".xlsx", ".pptx")):
            try:
                with zipfile.ZipFile(io.BytesIO(pkg.parts[name])) as inner:
                    for inner_name in inner.namelist():
                        if inner_name.endswith(".xml") and not xml_wellformed(
                                inner.read(inner_name)):
                            bad.append("%s/%s" % (name, inner_name))
            except Exception:                     # noqa: BLE001
                bad.append(name)
    return {"ok": not bad, "not_wellformed": bad, "checked": len(pkg.parts)}


def unresolved_rels(pkg: Package) -> list[dict]:
    problems = []
    for name in pkg.parts:
        if not (name.endswith(".xml.rels") or name == "[Content_Types].xml"):
            continue
        if not name.endswith(".rels"):
            continue
        for rel in _rels_raw(pkg.parts[name]):
            if rel.get("TargetMode") == "External":
                continue
            directory, _ = name.rsplit("/_rels/", 1)
            target = _resolve_target(directory, rel.get("Target") or "")
            if target not in pkg.parts:
                problems.append({"rels": name, "id": rel.get("Id"), "target": target})
    return problems


def _rels_raw(raw: bytes) -> list[dict]:
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        return []
    return [dict(r.attrib) for r in root.findall("{%s}Relationship" % REL_NS)]


def dangling_rids(pkg: Package) -> list[dict]:
    """Every r:id / r:embed used in a slide or notes part must resolve in its rels."""
    problems = []
    for name in pkg.parts:
        if not re.match(r"ppt/(slides|notesSlides)/[^/]+\.xml", name):
            continue
        rid_available = {r["id"] for r in rels_of(pkg, name)}
        for used in re.findall(r'r:(?:id|embed)="([^"]+)"', pkg.parts[name].decode("utf-8", "replace")):
            if used not in rid_available:
                problems.append({"part": name, "rid": used})
    return problems


def content_type_gaps(pkg: Package) -> list[str]:
    overrides = content_type_overrides(pkg)
    default_ext = content_type_defaults(pkg)
    missing = []
    for name in pkg.parts:
        if name == "[Content_Types].xml":
            continue
        if name in overrides:
            continue
        ext = name.rsplit(".", 1)[-1].lower()
        if ext in default_ext:
            continue
        missing.append(name)
    return missing
