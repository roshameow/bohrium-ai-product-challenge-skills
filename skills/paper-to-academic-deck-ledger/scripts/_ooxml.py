#!/usr/bin/env python3
"""Dependency-free OOXML (PPTX) reader / template-native writer.

Design goals
------------
* **No third-party imports** (no python-pptx, no lxml): works in any Python 3.9+ image.
* **Real template inheritance**: every generated slide references an existing slide layout of
  the supplied template package; masters, layouts, themes and media stay untouched.
* **Honest fallback**: when no template is supplied, a generated 16:9 template
  (``resources/generated-template.json``) is materialised and the fact is recorded.
* **Advisory only**: functions return records; nothing exits nonzero or rejects input.

All writes are deterministic (fixed zip member order, fixed timestamps).
"""
from __future__ import annotations

import base64
import io
import json
import re
import struct
import zipfile
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape as xml_escape

PKG_ROOT = Path(__file__).resolve().parent.parent
GENERATED_TEMPLATE = PKG_ROOT / "resources" / "generated-template.json"

PML = "http://schemas.openxmlformats.org/presentationml/2006/main"
DML = "http://schemas.openxmlformats.org/drawingml/2006/main"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
CT = "http://schemas.openxmlformats.org/package/2006/content-types"

NS = {"p": PML, "a": DML, "r": REL}
REL_TYPE = {
    "slideLayout": "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout",
    "slide": "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide",
    "notesSlide": "http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesSlide",
    "notesMaster": "http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesMaster",
    "image": "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image",
    "theme": "http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme",
    "slideMaster": "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster",
}
CT_SLIDE = "application/vnd.openxmlformats-officedocument.presentationml.slide+xml"
CT_NOTES_SLIDE = "application/vnd.openxmlformats-officedocument.presentationml.notesSlide+xml"
TABLE_STYLE_ID = "{5C22544A-7EE6-4342-B048-85BDC9FD1C3A}"
ZIP_DATE = (2026, 1, 1, 0, 0, 0)

EMU_PER_INCH = 914400


def emu_in(v: float) -> float:
    return round(float(v) / EMU_PER_INCH, 3)


def inch_emu(v: float) -> int:
    return int(round(float(v) * EMU_PER_INCH))


# ---------------------------------------------------------------- package io

def read_package(path: Path) -> dict[str, bytes]:
    parts: dict[str, bytes] = {}
    with zipfile.ZipFile(path) as z:
        for name in z.namelist():
            if name.endswith("/"):
                continue
            parts[name] = z.read(name)
    return parts


def package_from_generated() -> dict[str, bytes]:
    data = json.loads(GENERATED_TEMPLATE.read_text(encoding="utf-8"))
    parts: dict[str, bytes] = {}
    for name, value in data["parts"].items():
        if value.startswith("BASE64:"):
            parts[name] = base64.b64decode(value[7:])
        else:
            parts[name] = value.encode("utf-8")
    return parts


def write_package(parts: dict[str, bytes], path: Path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name in sorted(parts):
            info = zipfile.ZipInfo(name, date_time=ZIP_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o600 << 16
            z.writestr(info, parts[name])
    path.write_bytes(buf.getvalue())


def _xml(parts: dict[str, bytes], name: str) -> ET.Element | None:
    raw = parts.get(name)
    if raw is None:
        return None
    try:
        return ET.fromstring(raw)
    except ET.ParseError:
        return None


def _rels(parts: dict[str, bytes], part: str) -> dict[str, dict[str, str]]:
    """Return {rId: {type, target, target_mode}} for a part's .rels member."""
    p = Path(part)
    rels_name = str(p.parent / "_rels" / (p.name + ".rels"))
    root = _xml(parts, rels_name)
    out: dict[str, dict[str, str]] = {}
    if root is None:
        return out
    for rel in root:
        rid = rel.get("Id")
        if rid:
            out[rid] = {"type": rel.get("Type", ""), "target": rel.get("Target", ""),
                        "mode": rel.get("TargetMode", "")}
    return out


def _rels_xml(rows: list[tuple[str, str, str]]) -> str:
    body = "".join(
        f'<Relationship Id="{rid}" Type="{typ}" Target="{tgt}"/>' for rid, typ, tgt in rows
    )
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            f'<Relationships xmlns="{PKG_REL}">{body}</Relationships>')


def _resolve_target(part: str, target: str) -> str:
    """Resolve a relative relationship target against its owning part (segment-wise)."""
    if not target:
        return ""
    if target.startswith("/"):
        return target.lstrip("/")
    stack = list(Path(part).parent.parts)
    for seg in Path(target).parts:
        if seg in ("", "."):
            continue
        if seg == "..":
            if stack:
                stack.pop()
            continue
        stack.append(seg)
    return "/".join(stack)


# ---------------------------------------------------------------- parsing helpers

def _placeholder_key(ph: ET.Element) -> tuple[str, str]:
    typ = ph.get("type") or "obj"
    idx = ph.get("idx") or "0"
    return typ, idx


def _shape_xfrm(sp: ET.Element) -> dict[str, int] | None:
    for child in sp:
        tag = child.tag.split("}")[-1]
        if tag == "spPr":
            for sub in child:
                if sub.tag.endswith("}xfrm"):
                    off = sub.find(f"{{{DML}}}off")
                    ext = sub.find(f"{{{DML}}}ext")
                    if off is not None and ext is not None:
                        try:
                            return {"x": int(off.get("x", 0)), "y": int(off.get("y", 0)),
                                    "cx": int(ext.get("cx", 0)), "cy": int(ext.get("cy", 0))}
                        except Exception:
                            return None
    return None


def parse_placeholders(xml_root: ET.Element | None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if xml_root is None:
        return out
    sp_tree = xml_root.find(f".//{{{PML}}}cSld/{{{PML}}}spTree")
    if sp_tree is None:
        return out
    for sp in sp_tree.findall(f"{{{PML}}}sp"):
        nv = sp.find(f"{{{PML}}}nvSpPr")
        if nv is None:
            continue
        nvpr = nv.find(f"{{{PML}}}nvPr")
        ph = nvpr.find(f"{{{PML}}}ph") if nvpr is not None else None
        if ph is None:
            continue
        typ, idx = _placeholder_key(ph)
        name_el = nv.find(f"{{{PML}}}cNvPr")
        out.append({
            "type": typ, "idx": idx, "name": name_el.get("name", "") if name_el is not None else "",
            "xfrm": _shape_xfrm(sp), "sz": ph.get("sz"),
        })
    return out


def parse_theme(xml_root: ET.Element | None) -> dict[str, Any]:
    out: dict[str, Any] = {"fonts": {}, "colors": {}, "name": ""}
    if xml_root is None:
        return out
    out["name"] = xml_root.get("name", "")
    clr = xml_root.find(f".//{{{DML}}}clrScheme")
    if clr is not None:
        for child in clr:
            key = child.tag.split("}")[-1]
            val = None
            for c in child:
                val = c.get("val") or c.get("lastClr")
            if val:
                out["colors"][key] = val
    fonts = xml_root.find(f".//{{{DML}}}fontScheme")
    if fonts is not None:
        for kind in ("majorFont", "minorFont"):
            node = fonts.find(f"{{{DML}}}{kind}")
            if node is None:
                continue
            latin = node.find(f"{{{DML}}}latin")
            ea = node.find(f"{{{DML}}}ea")
            out["fonts"][kind] = {
                "latin": latin.get("typeface", "") if latin is not None else "",
                "ea": ea.get("typeface", "") if ea is not None else "",
            }
    return out


def image_size(data: bytes) -> tuple[int, int]:
    """Best-effort pixel size for PNG / JPEG / GIF without third-party libs."""
    try:
        if data[:8] == b"\x89PNG\r\n\x1a\n":
            w, h = struct.unpack(">II", data[16:24])
            return int(w), int(h)
        if data[:2] == b"\xff\xd8":
            i = 2
            while i < len(data) - 9:
                if data[i] != 0xFF:
                    i += 1
                    continue
                marker = data[i + 1]
                if marker in (0xC0, 0xC1, 0xC2):
                    h, w = struct.unpack(">HH", data[i + 5 : i + 9])
                    return int(w), int(h)
                if marker in (0xD8, 0xD9) or 0xD0 <= marker <= 0xD7:
                    i += 2
                else:
                    seg = struct.unpack(">H", data[i + 2 : i + 4])[0]
                    i += 2 + seg
        if data[:6] in (b"GIF87a", b"GIF89a"):
            w, h = struct.unpack("<HH", data[6:10])
            return int(w), int(h)
    except Exception:
        pass
    return 0, 0


# ---------------------------------------------------------------- template profile

class DeckTemplate:
    """Read-only profile over a PPTX package (template and/or starting deck)."""

    def __init__(self, parts: dict[str, bytes], origin: str):
        self.parts = parts
        self.origin = origin
        self.pres = _xml(parts, "ppt/presentation.xml")
        self.pres_rels = _rels(parts, "ppt/presentation.xml")
        self.size = (12192000, 6858000)
        if self.pres is not None:
            sz = self.pres.find(f"{{{PML}}}sldSz")
            if sz is not None:
                self.size = (int(sz.get("cx", self.size[0])), int(sz.get("cy", self.size[1])))
        self.master_parts: list[str] = []
        self.layouts: list[dict[str, Any]] = []
        self.theme: dict[str, Any] = {"fonts": {}, "colors": {}, "name": ""}
        self.has_notes_master = False
        self.notes_master_part: str | None = None
        self.existing_slides: list[dict[str, Any]] = []
        self._load()

    def _load(self) -> None:
        parts = self.parts
        for rid, rel in self.pres_rels.items():
            if rel["type"].endswith("/slideMaster"):
                self.master_parts.append(_resolve_target("ppt/presentation.xml", rel["target"]))
            if rel["type"].endswith("/notesMaster"):
                self.notes_master_part = _resolve_target("ppt/presentation.xml", rel["target"])
                self.has_notes_master = self.notes_master_part in parts
        if self.notes_master_part and self.notes_master_part not in parts:
            self.has_notes_master = False
            self.notes_master_part = None

        master_ph: dict[tuple[str, str], dict[str, int]] = {}
        for mpart in self.master_parts:
            root = _xml(parts, mpart)
            for ph in parse_placeholders(root):
                if ph["xfrm"]:
                    master_ph[(ph["type"], ph["idx"])] = ph["xfrm"]
                    master_ph.setdefault((ph["type"], "*"), ph["xfrm"])
            tgt = self._theme_for(mpart)
            if tgt and tgt in parts:
                self.theme = parse_theme(_xml(parts, tgt))

        for rid, rel in self.pres_rels.items():
            if not rel["type"].endswith("/slideLayout"):
                continue
            lpath = _resolve_target("ppt/presentation.xml", rel["target"])
            self._add_layout(lpath, parts, master_ph)

        # Layouts are normally related from the slide master, not the presentation part.
        for mpart in self.master_parts:
            for rel in _rels(parts, mpart).values():
                if rel["type"].endswith("/slideLayout"):
                    self._add_layout(_resolve_target(mpart, rel["target"]), parts, master_ph)

        for rid, rel in list(self.pres_rels.items()):
            if rel["type"].endswith("/slide"):
                spath = _resolve_target("ppt/presentation.xml", rel["target"])
                root = _xml(parts, spath)
                if root is None:
                    continue
                layout_part = None
                for srel in _rels(parts, spath).values():
                    if srel["type"].endswith("/slideLayout"):
                        layout_part = _resolve_target(spath, srel["target"])
                texts: list[str] = []
                units: list[dict[str, Any]] = []
                sp_tree = root.find(f".//{{{PML}}}cSld/{{{PML}}}spTree")
                idx = 0
                if sp_tree is not None:
                    for sp in sp_tree.iter():
                        tag = sp.tag.split("}")[-1]
                        if tag not in ("sp", "graphicFrame"):
                            continue
                        buf: list[str] = []
                        for t in sp.iter(f"{{{DML}}}t"):
                            if t.text:
                                buf.append(t.text)
                        text = " ".join(x.strip() for x in buf if x.strip()).strip()
                        if not text:
                            continue
                        idx += 1
                        units.append({"unit_id": f"U{idx:03d}", "text": text})
                        texts.append(text)
                self.existing_slides.append({"part": spath, "layout_part": layout_part,
                                             "text": "\n".join(texts), "units": units})
        self.existing_slides.sort(key=lambda r: r["part"])

    def _theme_for(self, master_part: str) -> str | None:
        for rel in _rels(self.parts, master_part).values():
            if rel["type"].endswith("/theme"):
                return _resolve_target(master_part, rel["target"])
        return "ppt/theme/theme1.xml"

    def _add_layout(self, lpath: str, parts: dict[str, bytes],
                    master_ph: dict[tuple[str, str], dict[str, int]]) -> None:
        if any(l["part"] == lpath for l in self.layouts):
            return
        root = _xml(parts, lpath)
        if root is None:
            return
        csld = root.find(f"{{{PML}}}cSld")
        name = csld.get("name", "") if csld is not None else Path(lpath).stem
        phs = parse_placeholders(root)
        for ph in phs:
            if ph["xfrm"] is None:
                ph["xfrm"] = master_ph.get((ph["type"], ph["idx"])) or master_ph.get((ph["type"], "*"))
        self.layouts.append({"name": name, "part": lpath, "placeholders": phs,
                             "type_attr": root.get("type", "")})

    def layout_names(self) -> list[str]:
        return [l["name"] for l in self.layouts]

    def find_layout(self, name: str) -> dict[str, Any] | None:
        for l in self.layouts:
            if l["name"] == name:
                return l
        folded = name.casefold()
        for l in self.layouts:
            if l["name"].casefold() == folded:
                return l
        return None

    def preserved_hashes(self) -> dict[str, str]:
        import hashlib
        out: dict[str, str] = {}
        for name in sorted(self.parts):
            if (name.startswith(("ppt/slideMasters/", "ppt/slideLayouts/", "ppt/theme/", "ppt/notesMasters/"))
                    or name in ("ppt/presProps.xml", "ppt/viewProps.xml", "ppt/tableStyles.xml")):
                out[name] = hashlib.sha256(self.parts[name]).hexdigest()
        return out

    def notes_body_idx(self) -> str:
        if not self.notes_master_part:
            return "3"
        root = _xml(self.parts, self.notes_master_part)
        for ph in parse_placeholders(root):
            if ph["type"] == "body":
                return ph["idx"] or "3"
        return "3"

    def inventory(self) -> dict[str, Any]:
        return {
            "origin": self.origin,
            "slide_size_emu": list(self.size),
            "slide_size_in": [emu_in(self.size[0]), emu_in(self.size[1])],
            "masters": self.master_parts,
            "layouts": [
                {"name": l["name"], "part": l["part"],
                 "placeholders": [{"type": p["type"], "idx": p["idx"], "name": p["name"],
                                   "xfrm_in": {k: emu_in(v) for k, v in (p["xfrm"] or {}).items()}}
                                  for p in l["placeholders"]]}
                for l in self.layouts
            ],
            "theme": self.theme,
            "has_notes_master": self.has_notes_master,
            "existing_slides": [{"part": s["part"], "layout_part": s["layout_part"],
                                 "units": s["units"]} for s in self.existing_slides],
            "preserved_parts_sha256": self.preserved_hashes(),
        }


def open_template(path: Path) -> DeckTemplate:
    return DeckTemplate(read_package(path), origin=str(path))


def open_generated_template() -> DeckTemplate:
    return DeckTemplate(package_from_generated(), origin="generated:resources/generated-template.json")


# ---------------------------------------------------------------- layout choice

def choose_layout(tpl: DeckTemplate, slide_type: str, requested: str | None,
                  policy: dict[str, Any], has_image: bool = False) -> dict[str, Any]:
    """Pick a real existing layout. Returns {layout, requested, selected, fallback, reason}."""
    prefs = policy.get("layout_preferences", {}).get("by_slide_type", {})
    order: list[str] = []
    if requested:
        order.append(requested)
    order += list(prefs.get(slide_type, []))
    if not has_image:
        order = [n for n in order if not re.search(r"(?i)picture|图片", n)]
    for name in order:
        hit = tpl.find_layout(name)
        if hit:
            return {"layout": hit, "requested": requested or (prefs.get(slide_type) or [None])[0],
                    "selected": hit["name"], "fallback": bool(requested and hit["name"] != requested),
                    "reason": "exact-name" if requested and hit["name"] == requested else "preference-order"}
    # capability fallback: layout with a title placeholder + largest body
    def score(l: dict[str, Any]) -> tuple:
        types = {p["type"] for p in l["placeholders"]}
        area = max([(p["xfrm"] or {}).get("cx", 0) * (p["xfrm"] or {}).get("cy", 0) for p in l["placeholders"]] or [0])
        return ("title" in types or "ctrTitle" in types, "body" in types or "obj" in types, area)
    if tpl.layouts:
        best = max(tpl.layouts, key=score)
        return {"layout": best, "requested": requested, "selected": best["name"], "fallback": True,
                "reason": "capability-fallback"}
    return {"layout": None, "requested": requested, "selected": None, "fallback": True,
            "reason": "no-layout-in-template"}


# ---------------------------------------------------------------- XML builders

def _rpr(size_pt: float, bold: bool = False, color: str = "tx1", lang: str = "en-US") -> str:
    return (
        f'<a:rPr lang="{lang}" sz="{int(round(size_pt * 100))}" dirty="0"'
        + (' b="1"' if bold else "")
        + f'><a:solidFill><a:schemeClr val="{color}"/></a:solidFill>'
          '<a:latin typeface="+mn-lt"/><a:ea typeface="+mn-ea"/><a:cs typeface="+mn-cs"/></a:rPr>'
    )


def _run(text: str, size_pt: float, bold: bool = False, color: str = "tx1", lang: str = "en-US") -> str:
    return f"<a:r>{_rpr(size_pt, bold, color, lang)}<a:t>{xml_escape(text)}</a:t></a:r>"


def _para(text: str, size_pt: float, bold: bool = False, color: str = "tx1", level: int = 0,
          bullet: bool = True, align: str = "l", lang: str = "en-US") -> str:
    if bullet:
        mar = 228600 + level * 342900
        indent = -228600
        ppr = (f'<a:pPr lvl="{level}" marL="{mar}" indent="{indent}" algn="{align}">'
               f'<a:buFont typeface="Arial"/><a:buChar char="•"/></a:pPr>')
    else:
        ppr = f'<a:pPr algn="{align}"/>'
    return f"<a:p>{ppr}{_run(text, size_pt, bold, color, lang)}</a:p>"


def _sp_text(shape_id: int, name: str, ph: dict[str, Any] | None, xfrm: dict[str, int],
             paragraphs: str) -> str:
    if ph is not None and not ph.get("synthetic"):
        attrs = ""
        if ph.get("type") and ph["type"] != "obj":
            attrs += f' type="{ph["type"]}"'
        if ph.get("idx"):
            attrs += f' idx="{ph["idx"]}"'
        nvpr = f"<p:nvPr><p:ph{attrs}/></p:nvPr>"
    else:
        nvpr = "<p:nvPr/>"
    return (
        "<p:sp>"
        f'<p:nvSpPr><p:cNvPr id="{shape_id}" name="{xml_escape(name)}"/>'
        '<p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr>'
        f"{nvpr}</p:nvSpPr>"
        "<p:spPr><a:xfrm>"
        f'<a:off x="{xfrm["x"]}" y="{xfrm["y"]}"/><a:ext cx="{xfrm["cx"]}" cy="{xfrm["cy"]}"/>'
        '</a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>'
        '<p:txBody><a:bodyPr wrap="square" lIns="91440" tIns="45720" rIns="91440" bIns="45720" anchor="t"/>'
        f"<a:lstStyle/>{paragraphs}</p:txBody></p:sp>"
    )


def _table_xml(shape_id: int, rows: list[list[str]], xfrm: dict[str, int], size_pt: float) -> str:
    n_rows = max(1, len(rows))
    n_cols = max(1, max(len(r) for r in rows))
    col_w = int(xfrm["cx"] / n_cols)
    row_h = int(min(xfrm["cy"] / n_rows, inch_emu(0.6)))
    grid = "".join(f'<a:gridCol w="{col_w}"/>' for _ in range(n_cols))
    trs: list[str] = []
    for r in rows:
        cells: list[str] = []
        for c in range(n_cols):
            text = r[c] if c < len(r) else ""
            para = _para(str(text), size_pt, bold=False, bullet=False)
            cells.append(
                f'<a:tc><a:txBody><a:bodyPr/><a:lstStyle/>{para}</a:txBody>'
                '<a:tcPr marL="45720" marR="45720" marT="22860" marB="22860"/></a:tc>'
            )
        trs.append(f'<a:tr h="{row_h}">' + "".join(cells) + "</a:tr>")
    return (
        '<p:graphicFrame>'
        f'<p:nvGraphicFramePr><p:cNvPr id="{shape_id}" name="Table {shape_id}"/>'
        '<p:cNvGraphicFramePr><a:graphicFrameLocks noGrp="1"/></p:cNvGraphicFramePr>'
        "<p:nvPr/></p:nvGraphicFramePr>"
        f'<p:xfrm><a:off x="{xfrm["x"]}" y="{xfrm["y"]}"/><a:ext cx="{xfrm["cx"]}" cy="{xfrm["cy"]}"/></p:xfrm>'
        '<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/table">'
        '<a:tbl><a:tblPr firstRow="1" bandRow="1">'
        f'<a:tableStyleId>{TABLE_STYLE_ID}</a:tableStyleId></a:tblPr>'
        f"<a:tblGrid>{grid}</a:tblGrid>{''.join(trs)}</a:tbl>"
        "</a:graphicData></a:graphic></p:graphicFrame>"
    )


def _pic_xml(shape_id: int, rid: str, xfrm: dict[str, int], name: str = "Figure") -> str:
    return (
        "<p:pic>"
        f'<p:nvPicPr><p:cNvPr id="{shape_id}" name="{xml_escape(name)}"/>'
        '<p:cNvPicPr><a:picLocks noChangeAspect="1"/></p:cNvPicPr><p:nvPr/></p:nvPicPr>'
        f'<p:blipFill><a:blip r:embed="{rid}"/><a:stretch><a:fillRect/></a:stretch></p:blipFill>'
        '<p:spPr><a:xfrm>'
        f'<a:off x="{xfrm["x"]}" y="{xfrm["y"]}"/><a:ext cx="{xfrm["cx"]}" cy="{xfrm["cy"]}"/>'
        '</a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr></p:pic>'
    )


def _slide_xml(shapes: list[str]) -> str:
    body = "".join(shapes)
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        f'<p:sld xmlns:a="{DML}" xmlns:p="{PML}" xmlns:r="{REL}">'
        "<p:cSld><p:spTree>"
        '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
        "<p:grpSpPr><a:xfrm><a:off x=\"0\" y=\"0\"/><a:ext cx=\"0\" cy=\"0\"/>"
        '<a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
        f"{body}</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sld>"
    )


def _notes_lines(value: Any) -> list[str]:
    """Use one editable paragraph per cue, preserving literal values and line breaks."""
    if isinstance(value,dict):
        labels={'explain':'讲解','emphasis':'强调','caveat':'适用边界',
                'qa_backup':'问答依据','transition':'过渡'}
        chinese=any('\u4e00' <= c <= '\u9fff' for c in str(value.get('explain','')))
        result=[]
        for key in [*labels,*(k for k in value if k not in labels)]:
            lines=[line for line in _notes_lines(value.get(key)) if line]
            if lines:
                label=labels.get(key,key)+'：' if chinese else str(key)+': '
                result.append(label+lines[0])
                result.extend(lines[1:])
        return result or ['']
    if isinstance(value,(list,tuple)):
        return [line for v in value for line in _notes_lines(v) if line] or ['']
    text='' if value is None else str(value)
    return [line.strip() for line in text.splitlines() if line.strip()] or ['']


def _notes_xml(lines: list[str] | dict[str, Any] | str, body_idx: str, size_pt: float) -> str:
    if isinstance(lines, (dict, str)):
        lines = _notes_lines(lines)
    paras = "".join(_para(line, size_pt, bullet=False) for line in (lines or [""]))
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        f'<p:notes xmlns:a="{DML}" xmlns:p="{PML}" xmlns:r="{REL}">'
        "<p:cSld><p:spTree>"
        '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
        '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/>'
        '<a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
        '<p:sp><p:nvSpPr><p:cNvPr id="2" name="Slide Image Placeholder 1"/>'
        '<p:cNvSpPr><a:spLocks noGrp="1" noRot="1" noChangeAspect="1"/></p:cNvSpPr>'
        '<p:nvPr><p:ph type="sldImg" idx="2"/></p:nvPr></p:nvSpPr><p:spPr/></p:sp>'
        '<p:sp><p:nvSpPr><p:cNvPr id="3" name="Notes Placeholder 2"/>'
        '<p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr>'
        f'<p:nvPr><p:ph type="body" idx="{body_idx}"/></p:nvPr></p:nvSpPr>'
        '<p:spPr/><p:txBody><a:bodyPr/><a:lstStyle/>'
        f"{paras}</p:txBody></p:sp>"
        "</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:notes>"
    )


# ---------------------------------------------------------------- layout slot resolution

def resolve_slots(layout: dict[str, Any], slide_size: tuple[int, int], policy: dict[str, Any]) -> dict[str, Any]:
    """Work out title/body/picture slot geometry for a layout (inches → EMU)."""
    th = policy["thresholds"]
    margin = int(th["safe_area_margin_emu"])
    cx, cy = slide_size
    slots: dict[str, Any] = {"title": None, "body": None, "picture": None, "all": []}
    for ph in layout["placeholders"]:
        xf = ph.get("xfrm")
        if not xf:
            continue
        slots["all"].append(ph)
        if ph["type"] in ("title", "ctrTitle") and slots["title"] is None:
            slots["title"] = ph
        elif ph["type"] in ("body", "obj", "subTitle") and slots["body"] is None:
            slots["body"] = ph
        elif ph["type"] == "pic" and slots["picture"] is None:
            slots["picture"] = ph
    if slots["title"] is None:
        slots["title"] = {"type": "title", "idx": "0", "name": "Title (added)", "synthetic": True,
                          "xfrm": {"x": margin, "y": margin, "cx": cx - 2 * margin, "cy": inch_emu(1.1)}}
    title_xf = slots["title"]["xfrm"]
    if slots["body"] is None:
        top = title_xf["y"] + title_xf["cy"] + inch_emu(0.15)
        slots["body"] = {"type": "obj", "idx": "", "name": "Body (added)", "synthetic": True,
                         "xfrm": {"x": margin, "y": top, "cx": cx - 2 * margin,
                                  "cy": max(inch_emu(2.0), cy - top - margin)}}
    return slots


def fit_text_in_slot(text: str, slot: dict[str, int], size_pt: float, policy: dict[str, Any]) -> dict[str, Any]:
    """Deterministic overflow estimator (rule A12: report, never shrink below the floor)."""
    th = policy["thresholds"]
    if not slot:
        return {"ratio": 0.0, "overflow": False, "estimated_lines": 0}
    width_pt = max(1.0, emu_in(slot.get("cx", 0)) * 72.0)
    height_pt = max(1.0, emu_in(slot.get("cy", 0)) * 72.0)
    usable_w = max(1.0, width_pt - 2 * th["fit_slot_padding_pt"])
    usable_h = max(1.0, height_pt - 2 * th["fit_slot_padding_pt"])
    em = size_pt
    width_em = 0.0
    for ch in text:
        if ord(ch) > 0x2E80:
            width_em += th["fit_cjk_char_width_em"]
        elif ch.isdigit():
            width_em += th["fit_latin_char_width_em"] + 0.02
        else:
            width_em += th["fit_latin_char_width_em"]
    line_em = usable_w / max(em, 1.0)
    est_lines = max(1, int(width_em / max(line_em, 1.0)) + (0 if abs(width_em / max(line_em, 1.0) - round(width_em / max(line_em, 1.0))) < 1e-9 else 1))
    needed_pt = est_lines * em * th["fit_line_height_em"]
    ratio = round(needed_pt / usable_h, 3)
    return {
        "ratio": ratio,
        "overflow": ratio > th["overflow_ratio_flag"],
        "advisory": ratio > th["overflow_ratio_advisory"],
        "estimated_lines": est_lines,
        "usable_width_pt": round(usable_w, 1),
        "usable_height_pt": round(usable_h, 1),
        "basis": {"field": "overflow_ratio", "offending_value": ratio, "limit": th["overflow_ratio_flag"],
                  "limit_key": "overflow_ratio_flag"},
    }


# ---------------------------------------------------------------- build one deck

def _strip_existing_slides(parts: dict[str, bytes]) -> None:
    for name in list(parts):
        if name.startswith("ppt/slides/") or name.startswith("ppt/notesSlides/"):
            del parts[name]


def _strip_slide_rels(pres_rels: dict[str, dict[str, str]]) -> dict[str, dict[str, str]]:
    return {rid: rel for rid, rel in pres_rels.items()
            if not rel["type"].endswith(("/slide", "/notesSlide"))}


def _next_rid(existing: set[str]) -> int:
    nums = [int(re.sub(r"\D", "", r) or 0) for r in existing]
    return (max(nums) if nums else 0) + 1


def _set_content_types(parts: dict[str, bytes], slide_names: list[str], notes_names: list[str],
                       media_exts: set[str]) -> None:
    raw = parts.get("[Content_Types].xml", b"").decode("utf-8")
    raw = re.sub(r'<Override PartName="/ppt/slides/[^"]*"[^>]*/>', "", raw)
    raw = re.sub(r'<Override PartName="/ppt/notesSlides/[^"]*"[^>]*/>', "", raw)
    for ext, ctype in (("png", "image/png"), ("jpeg", "image/jpeg"), ("jpg", "image/jpeg"),
                       ("gif", "image/gif"), ("svg", "image/svg+xml"), ("emf", "image/x-emf")):
        if ext in media_exts and f'Extension="{ext}"' not in raw:
            raw = raw.replace("</Types>", f'<Default Extension="{ext}" ContentType="{ctype}"/></Types>')
    overrides = "".join(
        f'<Override PartName="/{name}" ContentType="{CT_SLIDE}"/>' for name in slide_names
    ) + "".join(
        f'<Override PartName="/{name}" ContentType="{CT_NOTES_SLIDE}"/>' for name in notes_names
    )
    raw = raw.replace("</Types>", overrides + "</Types>")
    parts["[Content_Types].xml"] = raw.encode("utf-8")


def _presentation_xml_update(parts: dict[str, bytes], slide_rids: list[str],
                             notes_master_rid: str | None) -> None:
    raw = parts["ppt/presentation.xml"].decode("utf-8")
    sld_ids = "".join(
        f'<p:sldId id="{256 + i}" r:id="{rid}"/>' for i, rid in enumerate(slide_rids)
    )
    if re.search(r"<p:sldIdLst>.*?</p:sldIdLst>", raw, flags=re.S):
        raw = re.sub(r"<p:sldIdLst>.*?</p:sldIdLst>", f"<p:sldIdLst>{sld_ids}</p:sldIdLst>", raw, flags=re.S)
    elif re.search(r"<p:sldIdLst\s*/>", raw):
        raw = re.sub(r"<p:sldIdLst\s*/>", f"<p:sldIdLst>{sld_ids}</p:sldIdLst>", raw)
    else:
        raw = raw.replace("<p:sldSz", f"<p:sldIdLst>{sld_ids}</p:sldIdLst><p:sldSz", 1)
    if notes_master_rid and "<p:notesMasterIdLst" not in raw:
        raw = raw.replace(
            "<p:sldIdLst>",
            f'<p:notesMasterIdLst><p:notesMasterId r:id="{notes_master_rid}"/></p:notesMasterIdLst><p:sldIdLst>',
            1,
        )
    parts["ppt/presentation.xml"] = raw.encode("utf-8")


def build_deck(plan: dict[str, Any], policy: dict[str, Any], template_path: Path | None,
               out_path: Path, media_dir: Path | None = None,
               embed_notes: bool = True) -> dict[str, Any]:
    """Compile a slide plan into an editable, template-native PPTX.

    Returns a build record (layout decisions, overflow advisories, fonts, media, notes mode).
    Advisory only: never raises for content problems; missing inputs are recorded.
    """
    th = policy["thresholds"]
    tr = policy["template_rules"]
    record: dict[str, Any] = {
        "status": "ok", "template": None, "generated_template": False,
        "slides": [], "layout_decisions": [], "overflow": [], "media": [],
        "fonts": {"title_pt": th["title_font_pt"], "body_pt": th["body_font_pt"],
                  "notes_pt": th["notes_font_pt"], "min_body_pt": th["min_body_font_pt"]},
        "notes_mode": None, "limitations": [],
        "preserved_parts_sha256_input": {}, "preserved_parts_sha256_output": {},
    }
    if template_path and Path(template_path).is_file():
        try:
            tpl = open_template(Path(template_path))
        except Exception as exc:  # corrupt template → generated fallback, recorded
            record["limitations"].append(f"template unreadable ({type(exc).__name__}: {exc}); used generated template")
            tpl = open_generated_template()
            record["generated_template"] = True
    else:
        tpl = open_generated_template()
        record["generated_template"] = True
        if template_path:
            record["limitations"].append(f"template path not found: {template_path}")

    record["template"] = tpl.origin
    record["preserved_parts_sha256_input"] = tpl.preserved_hashes()
    parts = dict(tpl.parts)
    _strip_existing_slides(parts)

    pres_rels = _strip_slide_rels(_rels(parts, "ppt/presentation.xml"))
    used_rids = set(pres_rels)
    next_id = _next_rid(used_rids)
    notes_master_rid = None
    for rid, rel in pres_rels.items():
        if rel["type"].endswith("/notesMaster"):
            notes_master_rid = rid

    notes_on = bool(embed_notes and tpl.has_notes_master)
    if embed_notes and not tpl.has_notes_master:
        record["limitations"].append("template has no notesMaster; speaker notes kept in speaker-notes.json sidecar only")
    record["notes_mode"] = "embedded+sidecar" if notes_on else "sidecar_only"

    body_idx = tpl.notes_body_idx()
    slide_parts = []
    notes_parts = []
    slide_rid_map: list[str] = []
    media_exts: set[str] = set()
    shape_counter = 0

    for i, slide in enumerate(plan.get("slides", []), start=1):
        slide_type = slide.get("slide_type") or policy["slide_types"]["role_to_slide_type"].get(
            str(slide.get("role", "")).lower().replace(" ", "_"), "result")
        requested = slide.get("layout")
        has_media = bool(slide.get("figure_path") or slide.get("image_path"))
        chosen = choose_layout(tpl, slide_type, requested, policy, has_image=has_media)
        layout = chosen["layout"]
        if layout is None:
            record["status"] = "partial"
            record["limitations"].append(f"slide {i}: no layout available in template")
            continue
        record["layout_decisions"].append({
            "slide": i, "slide_type": slide_type, "requested": chosen["requested"],
            "selected": chosen["selected"], "fallback": chosen["fallback"], "reason": chosen["reason"],
        })
        slots = resolve_slots(layout, tpl.size, policy)
        shapes: list[str] = []
        slide_overflow = []
        title_text = str(slide.get("title", "") or "")
        bullets = [str(b.get("text", b) if isinstance(b, dict) else b) for b in (slide.get("bullets") or [])]
        extra = slide.get("text_blocks") or []
        if title_text:
            tf = slots["title"]["xfrm"]
            est = fit_text_in_slot(title_text, tf, th["title_font_pt"], policy)
            if est.get("overflow") or est.get("advisory"):
                slide_overflow.append({"slot": "title", **est})
            shape_counter += 1
            shapes.append(_sp_text(shape_counter, "Title", slots["title"], tf,
                                   _para(title_text, th["title_font_pt"], bold=True, bullet=False)))
        body_lines: list[str] = []
        for b in bullets:
            body_lines.append(str(b))
        for blk in extra:
            body_lines.append(str(blk))
        has_media = bool(slide.get("figure_path") or slide.get("image_path"))
        body_box = dict(slots["body"]["xfrm"])
        fig_box = None
        if has_media:
            pic_slot = slots.get("picture") or {}
            if pic_slot.get("xfrm"):
                fig_box = dict(pic_slot["xfrm"])
            else:
                fig_h = int(body_box["cy"] * 0.55)
                body_box["cy"] = max(inch_emu(0.6), body_box["cy"] - fig_h - inch_emu(0.1))
                fig_box = {"x": body_box["x"], "y": body_box["y"] + body_box["cy"] + inch_emu(0.1),
                           "cx": body_box["cx"], "cy": fig_h}
        if body_lines:
            text_join = "\n".join(body_lines)
            est = fit_text_in_slot(text_join, body_box, th["body_font_pt"], policy)
            if est.get("overflow") or est.get("advisory"):
                slide_overflow.append({"slot": "body", **est})
            paras = "".join(
                _para(line, th["body_font_pt"], level=int(slide.get("bullet_levels", [0] * len(body_lines))[k])
                      if isinstance(slide.get("bullet_levels"), list) and k < len(slide.get("bullet_levels", [])) else 0)
                for k, line in enumerate(body_lines)
            )
            shape_counter += 1
            shapes.append(_sp_text(shape_counter, "Content", slots["body"], body_box, paras))
        table = slide.get("table")
        if isinstance(table, dict) and isinstance(table.get("rows"), list) and table["rows"]:
            rows = table["rows"]
            if len(rows) <= 8 and max(len(r) for r in rows) <= 6:
                shape_counter += 1
                tbox = dict(body_box)
                tbox["cy"] = min(tbox["cy"], inch_emu(0.42) * len(rows))
                shapes.append(_table_xml(shape_counter, rows, tbox, max(th["min_body_font_pt"], 14)))
        if fig_box and (slide.get("figure_path") or slide.get("image_path")):
            img_path = Path(slide.get("figure_path") or slide.get("image_path"))
            if img_path.is_file():
                data = img_path.read_bytes()
                ext = img_path.suffix.lower().lstrip(".") or "png"
                if ext == "jpg":
                    ext = "jpeg"
                media_name = f"ppt/media/image{len(record['media']) + 1}.{ext}"
                parts[media_name] = data
                media_exts.add(ext)
                w, h = image_size(data)
                box = fig_box
                if w and h:
                    scale = min(box["cx"] / w, box["cy"] / h)
                    cw, ch = int(w * scale), int(h * scale)
                else:
                    cw, ch = box["cx"], box["cy"]
                fitted = {"x": box["x"] + (box["cx"] - cw) // 2, "y": box["y"] + (box["cy"] - ch) // 2,
                          "cx": cw, "cy": ch}
                record["media"].append({"slide": i, "source": str(img_path), "media_part": media_name,
                                        "pixels": [w, h], "box_emu": fitted})
                shape_counter += 1
                shapes.append({"__pic__": True, "id": shape_counter, "box": fitted, "media_part": media_name})
            else:
                record["limitations"].append(f"slide {i}: figure_path missing: {img_path}")
                record["status"] = "partial"
        slide_parts.append({"index": i, "layout_part": layout["part"], "shapes": shapes,
                            "notes_lines": _notes_lines(
                                slide.get("speaker_notes") or slide.get("notes") or ""),
                            "overflow": slide_overflow, "slide_type": slide_type})

    # serialise slides (allocate media rIds per slide here)
    ct_slide_names: list[str] = []
    ct_notes_names: list[str] = []
    rid_cursor = next_id
    slide_rels: dict[str, list[tuple[str, str, str]]] = {}
    for sp in slide_parts:
        i = sp["index"]
        sname = f"ppt/slides/slide{i}.xml"
        rels: list[tuple[str, str, str]] = []
        rels.append(("rId1", REL_TYPE["slideLayout"],
                     "../" + Path(sp["layout_part"]).relative_to("ppt").as_posix()))
        media_rid = {}
        rc = 2
        for sh in sp["shapes"]:
            if isinstance(sh, dict) and sh.get("__pic__"):
                rid = f"rId{rc}"
                rc += 1
                media_rid[id(sh)] = rid
                rels.append((rid, REL_TYPE["image"], "../" + Path(sh["media_part"]).relative_to("ppt").as_posix()))
        rendered: list[str] = []
        for sh in sp["shapes"]:
            if isinstance(sh, dict) and sh.get("__pic__"):
                rendered.append(_pic_xml(sh["id"], media_rid[id(sh)], sh["box"]))
            else:
                rendered.append(sh)
        notes_name = None
        if notes_on:
            notes_name = f"ppt/notesSlides/notesSlide{i}.xml"
            rels.append((f"rId{rc}", REL_TYPE["notesSlide"], f"../notesSlides/notesSlide{i}.xml"))
            rc += 1
        slide_rels[sname] = rels
        parts[sname] = _slide_xml(rendered).encode("utf-8")
        parts[f"ppt/slides/_rels/slide{i}.xml.rels"] = _rels_xml(rels).encode("utf-8")
        ct_slide_names.append(sname)
        notes_text = "\n".join(sp["notes_lines"])
        if notes_name:
            area = {
                "slide": i, "notes": notes_text,
                "notes_chars": len(notes_text),
                "notes_mode": "embedded+sidecar",
            }
            record["slides"].append(area)
            parts[notes_name] = _notes_xml(sp["notes_lines"], body_idx, th["notes_font_pt"]).encode("utf-8")
            nrels = [("rId1", REL_TYPE["notesMaster"],
                      "../" + Path(tpl.notes_master_part).relative_to("ppt").as_posix()),
                     ("rId2", REL_TYPE["slide"], f"../slides/slide{i}.xml")]
            parts[f"ppt/notesSlides/_rels/notesSlide{i}.xml.rels"] = _rels_xml(nrels).encode("utf-8")
            ct_notes_names.append(notes_name)
        if not notes_on:
            record["slides"].append({"slide": i, "notes": notes_text,
                                     "notes_chars": len(notes_text), "notes_mode": "sidecar_only"})
        if sp["overflow"]:
            for ov in sp["overflow"]:
                record["overflow"].append({"slide": i, **ov})
        # presentation rel for the slide
        rid = f"rId{rid_cursor}"
        rid_cursor += 1
        slide_rid_map.append(rid)
        pres_rels[rid] = {"type": REL_TYPE["slide"], "target": f"slides/slide{i}.xml", "mode": ""}

    # write relations + presentation + content types
    parts["ppt/_rels/presentation.xml.rels"] = _rels_xml(
        [(rid, rel["type"], rel["target"]) for rid, rel in pres_rels.items()]
    ).encode("utf-8")
    _presentation_xml_update(parts, slide_rid_map, notes_master_rid)
    _set_content_types(parts, ct_slide_names, ct_notes_names, media_exts)

    write_package(parts, out_path)
    out_tpl = DeckTemplate(parts, origin=str(out_path))
    record["preserved_parts_sha256_output"] = out_tpl.preserved_hashes()
    changed = [k for k, v in record["preserved_parts_sha256_input"].items()
               if record["preserved_parts_sha256_output"].get(k) != v]
    missing = [k for k in record["preserved_parts_sha256_input"] if k not in record["preserved_parts_sha256_output"]]
    record["preserved_parts_changed"] = changed
    record["preserved_parts_missing"] = missing
    if changed or missing:
        record["status"] = "partial"
        record["limitations"].append(f"preserved template parts changed/missing: {changed + missing}")
    record["slide_count"] = len(slide_parts)
    record["artifacts"] = [{"path": str(out_path), "bytes": Path(out_path).stat().st_size}]
    record["layout_names_used"] = [d["selected"] for d in record["layout_decisions"]]
    return record


def scan_pptx(path: Path) -> dict[str, Any]:
    """Inventory a PPTX without third-party libraries."""
    try:
        parts = read_package(path)
        if "ppt/presentation.xml" not in parts:
            return {"readable": False, "error": "missing ppt/presentation.xml"}
        tpl = DeckTemplate(parts, origin=str(path))
        return {"readable": True, "slide_count": len(tpl.existing_slides),
                "layout_count": len(tpl.layouts), "masters": len(tpl.master_parts),
                "has_notes_master": tpl.has_notes_master,
                "slide_size_emu": list(tpl.size), "layouts": tpl.layout_names(),
                "theme": tpl.theme, "existing_slides": tpl.existing_slides,
                "parts_count": len(parts),
                "bytes": Path(path).stat().st_size}
    except Exception as exc:
        return {"readable": False, "error": f"{type(exc).__name__}: {exc}"}
