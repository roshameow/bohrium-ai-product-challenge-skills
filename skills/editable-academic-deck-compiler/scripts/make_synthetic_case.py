#!/usr/bin/env python3
"""make_synthetic_case.py -- reproducible, text-driven synthetic cases for the tests.

  python3 scripts/make_synthetic_case.py --out /tmp/ea-deck-cases --case EX01
  python3 scripts/make_synthetic_case.py --out /tmp/ea-deck-cases --case all

Why a generator instead of shipped binaries: the submission package accepts only text
files, so the example case ships text inputs and this script materialises the stand-in
target template (and, for EX02, a starting deck) deterministically. These artifacts are
AUTHOR-AUTHORED SYNTHETIC stand-ins, never organizer files, and the script says so in
every generated file. Always exit 0.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import shutil
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import deck_common as dc                              # noqa: E402
import pptx_io                                        # noqa: E402

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent

SYNTHETIC_NOTICE = ("AUTHOR-AUTHORED SYNTHETIC FIXTURE (自编合成) -- not an organizer case, "
                    "not an official answer.")

SHORT_MATERIAL = """# SYNTHETIC material (author-authored, not a formal case)

## Abstract

We test an offline drift correction pipeline. The median drift error fell from 18.4% to 5.4%
over 24 hours. The open question is whether a self-calibrating baseline can push drift below 5%
without an external standard.

## Methods

We rebuilt the baseline on 3 public datasets with 4 drift models and leave-one-out evaluation.
The single alignment run took 2.5 h (150 min). The acceptance threshold was 5%.

## Results

命中率 7/20 (30.0%) 提高到 14/20 (70.0%). 峰值漂移 18.4% (约 15%) 降到 5.4%.
The estimate was 18.0 (95% CI: 4.1 - 31.9).

Table 1. pass rate per model | model | passed | total | rate
| linear | 7 | 20 | 35.0 |
| quadratic | 14 | 20 | 70.0 |

Figure 2. drift error vs time curve (axis: time (h) and error (%)).

## Limitations

Offline only; no prospective clinical evaluation; the CI is wide.

## Conclusion

Offline self-calibration brought the median drift to 5.4%, below the 5% threshold.
"""

LAYOUT_SPECS = {
    "organizer-like": [
        ("Title Slide", "title", [("ctrTitle", None, 685800, 1371600, 10820400, 2743200),
                                  ("subTitle", "1", 1371600, 4343400, 9764400, 1447800)]),
        ("Title and Content", "obj", [("title", None, 685800, 274638, 10820400, 1143000),
                                      ("body", "1", 685800, 1600200, 10820400, 3962400)]),
        ("Picture with Caption", "picTx", [("title", None, 685800, 274638, 10820400, 1143000),
                                           ("body", "1", 685800, 1600200, 5156190, 3962400)]),
        ("Two Content", "twoObj", [("title", None, 685800, 274638, 10820400, 1143000),
                                   ("body", "1", 685800, 1600200, 5156190, 3962400),
                                   ("body", "2", 6172200, 1600200, 5156190, 3962400)]),
        ("Blank", "blank", [("title", None, 685800, 274638, 10820400, 1143000)]),
    ],
    "slot-poor": [
        ("Title Only", "titleOnly", [("title", None, 685800, 274638, 10820400, 1143000)]),
        ("Content", "obj", [("title", None, 685800, 274638, 10820400, 1143000),
                            ("body", "1", 685800, 2400300, 10820400, 3200400)]),
    ],
}


def template_parts(family: str, theme_name: str, major: str, minor: str,
                   ea_major: str, ea_minor: str) -> dict[str, bytes]:
    """A complete synthetic template package (masters + layouts + theme + props)."""
    colors = {"dk1": "1F2A44", "lt1": "FFFFFF", "dk2": "44546A", "lt2": "E7E6E6",
              "accent1": "2E5FA3", "accent2": "D96C3B", "accent3": "8C8C8C", "accent4": "EDBB4C",
              "accent5": "5B9BD5", "accent6": "70AD47", "hlink": "0563C1", "folHlink": "954F72"}
    scheme = "".join('<a:%s><a:srgbClr val="%s"/></a:%s>' % (k, v, k)
                     for k, v in sorted(colors.items()))
    font_scheme = ('<a:fontScheme name="%s"><a:majorFont><a:latin typeface="%s"/>'
                   '<a:ea typeface="%s"/><a:cs typeface=""/></a:majorFont>'
                   '<a:minorFont><a:latin typeface="%s"/><a:ea typeface="%s"/>'
                   '<a:cs typeface=""/></a:minorFont></a:fontScheme>'
                   % (theme_name, major, ea_major, minor, ea_minor))
    theme_xml = (pptx_io.XML_DECL + '<a:theme xmlns:a="%s" name="%s"><a:themeElements>'
                 '<a:clrScheme name="%s">%s</a:clrScheme>%s<a:fmtScheme name="Office">'
                 '<a:fillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:fillStyleLst>'
                 '<a:lnStyleLst><a:ln w="6350"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
                 '</a:ln></a:lnStyleLst><a:effectStyleLst><a:effectStyle><a:effectLst/></a:effectStyle>'
                 '</a:effectStyleLst><a:bgFillStyleLst><a:solidFill><a:schemeClr val="phClr"/>'
                 '</a:solidFill></a:bgFillStyleLst></a:fmtScheme></a:themeElements></a:theme>'
                 % (pptx_io.DML_NS, theme_name, theme_name, scheme, font_scheme))
    parts: dict[str, bytes] = {"ppt/theme/theme1.xml": theme_xml.encode(),
                               "ppt/presProps.xml": (pptx_io.XML_DECL + '<p:presentationPr %s>'
                                                     "<p:showPr/></p:presentationPr>"
                                                     % pptx_io.NS_DECL_SLIDE).encode(),
                               "ppt/viewProps.xml": (pptx_io.XML_DECL + '<p:viewPr %s>'
                                                     "<p:normalViewPr/></p:viewPr>"
                                                     % pptx_io.NS_DECL_SLIDE).encode(),
                               "ppt/tableStyles.xml": (pptx_io.XML_DECL + '<p:tblStyles xmlns:p="%s">'
                                                       "<p:tblStyle/></p:tblStyles>"
                                                       % pptx_io.PML_NS).encode()}
    layouts = LAYOUT_SPECS[family]
    for index, (name, layout_type, placeholders) in enumerate(layouts, start=1):
        ph_xml = []
        for order, (ph_type, ph_idx, x, y, cx, cy) in enumerate(placeholders, start=2):
            idx_attr = ' idx="%s"' % ph_idx if ph_idx else ""
            size = 2800 if ph_type in ("ctrTitle", "title") else 1800
            ph_xml.append(
                '<p:sp><p:nvSpPr><p:cNvPr id="%d" name="%s"/><p:cNvSpPr/>'
                '<p:nvPr><p:ph type="%s"%s/></p:nvPr></p:nvSpPr>'
                '<p:spPr><a:xfrm><a:off x="%d" y="%d"/><a:ext cx="%d" cy="%d"/></a:xfrm>'
                '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>'
                '<p:txBody><a:bodyPr/><a:lstStyle/><a:p><a:pPr algn="l"/>'
                '<a:endParaRPr lang="zh-CN" sz="%d"/></a:p></p:txBody></p:sp>'
                % (order, name + " Placeholder", ph_type, idx_attr, x, y, cx, cy, size))
        parts["ppt/slideLayouts/slideLayout%d.xml" % index] = (
            pptx_io.XML_DECL + '<p:sldLayout %s type="%s" preserve="1">'
            '<p:cSld name="%s"><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/>'
            "<p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>"
            '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/>'
            '<a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>%s'
            "</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sldLayout>"
            % (pptx_io.NS_DECL_SLIDE, layout_type, name, "".join(ph_xml))).encode()
        parts["ppt/slideLayouts/_rels/slideLayout%d.xml.rels" % index] = (
            pptx_io.XML_DECL + '<Relationships xmlns="%s"><Relationship Id="rId1" Type="%s" '
            'Target="../slideMasters/slideMaster1.xml"/></Relationships>'
            % (pptx_io.REL_NS, pptx_io.RT["slideMaster"])).encode()
    master_ph = []
    for order, (ph_type, x, y, cx, cy) in enumerate(
            [("title", 685800, 274638, 10820400, 1143000),
             ("body", 685800, 1600200, 10820400, 3962400),
             ("ftr", 685800, 6356350, 8229600, 365125),
             ("sldNum", 9906000, 6356350, 1473200, 365125)], start=2):
        master_ph.append('<p:sp><p:nvSpPr><p:cNvPr id="%d" name="Master %s"/>'
                         '<p:cNvSpPr/><p:nvPr><p:ph type="%s"/></p:nvPr></p:nvSpPr>'
                         '<p:spPr><a:xfrm><a:off x="%d" y="%d"/><a:ext cx="%d" cy="%d"/></a:xfrm>'
                         '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>'
                         '<p:txBody><a:bodyPr/><a:lstStyle/><a:p/></p:txBody></p:sp>'
                         % (order, ph_type, ph_type, x, y, cx, cy))
    parts["ppt/slideMasters/slideMaster1.xml"] = (
        pptx_io.XML_DECL + '<p:sldMaster %s><p:cSld><p:spTree><p:nvGrpSpPr>'
        '<p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>%s'
        "</p:spTree></p:cSld>"
        '<p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" '
        'accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" '
        'hlink="hlink" folHlink="folHlink"/>'
        "<p:sldLayoutIdLst>%s</p:sldLayoutIdLst>"
        "<p:txStyles><p:titleStyle/><p:bodyStyle/><p:otherStyle/></p:txStyles></p:sldMaster>"
        % (pptx_io.NS_DECL_SLIDE, "".join(master_ph),
           "".join('<p:sldLayoutId id="%d" r:id="rId%d"/>' % (2147483649 + i, i + 1)
                   for i in range(len(layouts))))).encode()
    master_rels = ['<Relationships xmlns="%s">' % pptx_io.REL_NS]
    for i in range(len(layouts)):
        master_rels.append('<Relationship Id="rId%d" Type="%s" '
                           'Target="../slideLayouts/slideLayout%d.xml"/>'
                           % (i + 1, pptx_io.RT["slideLayout"], i + 1))
    master_rels.append('<Relationship Id="rId%d" Type="%s" Target="../theme/theme1.xml"/>'
                       % (len(layouts) + 1, pptx_io.RT["theme"]))
    master_rels.append("</Relationships>")
    parts["ppt/slideMasters/_rels/slideMaster1.xml.rels"] = (pptx_io.XML_DECL
                                                             + "".join(master_rels)).encode()
    parts["ppt/presentation.xml"] = (
        pptx_io.XML_DECL + '<p:presentation %s saveSubsetFonts="1">'
        '<p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst>'
        '<p:sldIdLst/><p:sldSz cx="12192000" cy="6858000"/><p:notesSz cx="6858000" cy="9144000"/>'
        "</p:presentation>" % pptx_io.NS_DECL_SLIDE).encode()
    parts["ppt/_rels/presentation.xml.rels"] = (
        pptx_io.XML_DECL + '<Relationships xmlns="%s">'
        '<Relationship Id="rId1" Type="%s" Target="slideMasters/slideMaster1.xml"/>'
        '<Relationship Id="rId2" Type="%s" Target="presProps.xml"/>'
        '<Relationship Id="rId3" Type="%s" Target="viewProps.xml"/>'
        '<Relationship Id="rId4" Type="%s" Target="tableStyles.xml"/>'
        '<Relationship Id="rId5" Type="%s" Target="theme/theme1.xml"/></Relationships>'
        % (pptx_io.REL_NS, pptx_io.RT["slideMaster"], pptx_io.RT["presProps"],
           pptx_io.RT["viewProps"], pptx_io.RT["tableStyles"], pptx_io.RT["theme"])).encode()
    parts["[Content_Types].xml"] = pptx_io._content_types(parts, None).encode()
    return parts


def write_case(root: pathlib.Path, case: str) -> dict:
    case_dir = root / case
    (case_dir / "artifacts").mkdir(parents=True, exist_ok=True)
    material_src = ROOT / "examples" / "example-case" / "EX01" / "material.md"
    material = material_src.read_text(encoding="utf-8") if material_src.is_file() else SHORT_MATERIAL
    (case_dir / "material.md").write_text(material, encoding="utf-8")
    if case == "EX01":
        workorder = {"case_id": "EX01", "mode": "generate", "audience": "导师与课题组组会",
                     "duration_seconds": 600, "slide_count": 9, "language": "zh-CN",
                     "target_template": "target-template.pptx", "starting_deck": "",
                     "required_sections": ["title", "agenda", "background", "methods",
                                           "results_figure", "limitations", "conclusion"],
                     "allowed_omissions": ["decorative logo"],
                     "full_source_rule": "every claim needs a locator + verbatim slice",
                     "notes_policy": "separate notesSlide parts",
                     "synthetic_notice": SYNTHETIC_NOTICE}
        family, theme_name, fonts = "organizer-like", "Synthetic Organizer Theme", \
            ("Calibri Light", "Calibri", "等线 Light", "等线")
        starting = None
    elif case == "EX02":
        workorder = {"case_id": "EX02", "mode": "edit", "audience": "项目评审专家",
                     "duration_seconds": 420, "slide_count": 6, "language": "zh-CN",
                     "target_template": "target-template.pptx",
                     "starting_deck": "starting-deck.pptx",
                     "required_sections": ["title", "background", "methods", "results_figure",
                                           "limitations", "conclusion"],
                     "allowed_omissions": ["appendix", "one duplicate logo"],
                     "full_source_rule": "keep every number, unit and citation from the starting deck",
                     "notes_policy": "separate notesSlide parts",
                     "synthetic_notice": SYNTHETIC_NOTICE}
        family, theme_name, fonts = "organizer-like", "Synthetic Reviewer Theme", \
            ("Times New Roman", "Times New Roman", "宋体", "宋体")
        starting = "starting"
    else:
        workorder = {"case_id": "EX03", "mode": "adapt", "audience": "同行听众",
                     "duration_seconds": 300, "slide_count": 5, "language": "zh-CN",
                     "target_template": "target-template.pptx",
                     "starting_deck": "starting-deck.pptx",
                     "required_sections": ["title", "methods", "results_figure", "limitations",
                                           "conclusion"],
                     "allowed_omissions": ["appendix"],
                     "full_source_rule": "full source: nothing may be dropped silently",
                     "notes_policy": "separate notesSlide parts",
                     "synthetic_notice": SYNTHETIC_NOTICE}
        family, theme_name, fonts = "slot-poor", "Synthetic Slot-Poor Theme", \
            ("Verdana", "Verdana", "黑体", "黑体")
        starting = "starting"
    parts = template_parts(family, theme_name, *fonts)
    pptx_io.deterministic_zip(case_dir / "target-template.pptx", parts)
    if starting:
        deck_plan = {
            "slides": [
                {"index": 1, "_layout_part": "ppt/slideLayouts/slideLayout1.xml",
                 "_blocks": [{"kind": "text", "is_title": True, "ph_type": "ctrTitle",
                              "geom": {"x": 685800, "y": 1371600, "cx": 10820400, "cy": 2743200},
                              "name": "Title 2", "size_pt": 32.0,
                              "paragraphs": [{"text": "离线漂移校正流程（起始稿）",
                                              "level": 0, "size_pt": 32.0}]},
                             {"kind": "text", "ph_type": "body", "ph_idx": "1",
                              "geom": {"x": 685800, "y": 1600200, "cx": 10820400, "cy": 3962400},
                              "name": "Content 3", "size_pt": 18.0,
                              "paragraphs": [{"text": "命中率 7/20 (30.0%)", "level": 0,
                                              "size_pt": 18.0},
                                             {"text": "峰值漂移 18.4% (约 15%) 降到 5.4%",
                                              "level": 0, "size_pt": 18.0}]}],
                 "speaker_notes": "起始稿备注：先把两条数字念清楚。"},
                {"index": 2, "_layout_part": "ppt/slideLayouts/slideLayout4.xml",
                 "_blocks": [{"kind": "text", "is_title": True, "ph_type": "title",
                              "geom": {"x": 685800, "y": 274638, "cx": 10820400, "cy": 1143000},
                              "name": "Title 2", "size_pt": 28.0,
                              "paragraphs": [{"text": "方法", "level": 0, "size_pt": 28.0}]},
                             {"kind": "text", "ph_type": "body", "ph_idx": "1",
                              "geom": {"x": 685800, "y": 1600200, "cx": 5156190, "cy": 3962400},
                              "name": "Content 3", "size_pt": 18.0,
                              "paragraphs": [{"text": "单次配准 2.5 h (150 min)", "level": 0,
                                              "size_pt": 18.0}]},
                             {"kind": "table", "name": "Table 4",
                              "geom": {"x": 6172200, "y": 1600200, "cx": 5156190, "cy": 2000000},
                              "table": {"grid_cols": []},
                              "rows": [["model", "passed", "total"], ["linear", "7", "20"],
                                       ["quadratic", "14", "20"]],
                              "sizes": [12.0, 12.0, 12.0]}],
                 "speaker_notes": "起始稿备注：表格可在 PowerPoint 里继续改。"}],
        }
        parts2, record = pptx_io.build_package(
            pptx_io.Package(parts), deck_plan,
            {"layouts": pptx_io.deck_layouts(pptx_io.Package(parts)),
             "slide_size_emu": [12192000, 6858000],
             "theme_fonts": pptx_io.theme_fonts(pptx_io.Package(parts))},
            theme={"minor_latin": "+mn-lt", "minor_ea": "+mn-ea", "minor_cs": "+mn-cs"},
            slide_size_emu=[12192000, 6858000])
        pptx_io.deterministic_zip(case_dir / "starting-deck.pptx", parts2)
    (case_dir / "artifacts" / "slide-workorder.json").write_text(
        json.dumps(workorder, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    case_json = {"_illustrative_notice": SYNTHETIC_NOTICE, "case_id": case,
                 "title": "Synthetic %s case" % case, "mode": workorder["mode"],
                 "constraints": {k: v for k, v in workorder.items()
                                 if k in ("audience", "duration_seconds", "slide_count",
                                          "language", "target_template", "starting_deck")},
                 "materials": ["material.md"],
                 "output_contract": ["case_id", "status", "editable_source", "export_artifact",
                                     "content_map", "compliance_checks", "exceptions"],
                 "synthetic_notice": SYNTHETIC_NOTICE}
    (case_dir / "case.json").write_text(json.dumps(case_json, ensure_ascii=False, indent=1) + "\n",
                                       encoding="utf-8")
    (case_dir / "README.md").write_text(
        "# Synthetic case %s (%s mode)\n\n%s\n\nGenerated by scripts/make_synthetic_case.py; "
        "the target template and any starting deck are reproducible stand-ins, not organizer files.\n"
        % (case, workorder["mode"], SYNTHETIC_NOTICE), encoding="utf-8")
    return {"case": case, "dir": str(case_dir), "layouts": family,
            "slides": workorder["slide_count"], "mode": workorder["mode"],
            "starting_deck": bool(starting)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Synthetic case generator (advisory, exit 0).")
    ap.add_argument("--out", default="/tmp/ea-deck-cases")
    ap.add_argument("--case", default="EX01", choices=["EX01", "EX02", "EX03", "all"])
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    out = pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    cases = ["EX01", "EX02", "EX03"] if args.case == "all" else [args.case]
    records = []
    for case in cases:
        try:
            records.append(write_case(out, case))
        except Exception as exc:                          # noqa: BLE001
            records.append({"case": case, "error": "%s: %s" % (type(exc).__name__, exc)})
    print(json.dumps(records, ensure_ascii=False, indent=1) if args.json else
          "make_synthetic_case: %s" % json.dumps(records, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
