#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""fixtures.py -- build every test case shape on the fly.

Nothing binary is shipped with the Skill: the .xlsx and .mat fixtures are written
here, byte by byte, so the readers are tested against a file constructed in the
test and not against a blob whose provenance nobody can check.
"""

from __future__ import annotations

import json
import math
import os
import struct
import zlib
import zipfile


def write_text(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    return path


def write_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    return path


def _trace_rows(name, batch, channel, slope, plateau, n=12, noise=0.0,
                saturate=None, offset=0.0, seed=0):
    rows = []
    for i in range(n):
        x = round(0.2 * i, 2)
        phase = (i + seed) % 3
        jitter = noise * ((phase - 1) / 1.0)
        y = slope * x * 100.0
        if x > plateau:
            y = slope * plateau * 100.0 + (x - plateau) * 4.0
        y = y * (1.0 - 0.02 * x) + offset + jitter
        if saturate is not None:
            y = min(y, saturate)
        rows.append([name, batch, channel, "%.1f" % x, "%.2f" % y])
    return rows


def curve_case(root, n_sweeps=197, with_contract=True, task_text=None):
    """197 raw bending sweeps across 4 batches; one gross outlier, one clipped."""
    rows = [["# synthetic bending export -- provenance line, not a record"],
            ["sample", "batch", "channel", "displacement_mm", "load_N"]]
    batches = ["B1", "B2", "B3", "B4"]
    for i in range(n_sweeps):
        name = "S%03d" % (i + 1)
        batch = batches[i % 4]
        channel = "CH1" if i % 2 == 0 else "CH2"
        slope = 1.00 + 0.004 * ((i * 37) % 11 - 5)
        offset = 0.5 * ((i * 13) % 5 - 2)
        sat = None
        if i == 11:
            slope, offset = 0.62, 12.0          # low stiffness + offset outlier
        if i == 23:
            sat = 152.30                         # clipped at the declared full scale
        rows.extend(_trace_rows(name, batch, channel, slope, 1.6, n=12,
                                noise=0.3, saturate=sat, offset=offset, seed=i))
    write_text(os.path.join(root, "data", "all_traces.csv"),
               "\n".join(",".join(r) for r in rows) + "\n")
    case = {"case_id": "test-curve", "question": "Which sweep deviates and why?"}
    if with_contract:
        case["output_contract"] = ["quantitative_summary", "trend_analysis", "anomalies",
                                  "possible_causes", "recheck_steps", "next_experiments",
                                  "experimental_plan", "evidence_and_risks", "confirmations",
                                  "cannot_determine", "status"]
    case["instrument"] = {"declared_range": [0.0, 152.3], "channel": "CH1/CH2"}
    write_json(os.path.join(root, "case.json"), case)
    write_text(os.path.join(root, "task.md"),
               task_text or "Interpret the 197 bending sweeps: trend, anomaly, cause, recheck.")
    return root


def metrics_case(root, with_contract="list"):
    rows = [["split", "estimator", "seed", "accuracy", "f1_macro"]]
    table = {
        ("1", "svm"): (0, 0.9667, 0.9667), ("1", "rf"): (0, 0.9600, 0.9583),
        ("2", "svm"): (0, 0.9778, 0.9773), ("2", "rf"): (0, 0.9556, 0.9512),
        ("3", "svm"): (0, 0.9556, 0.9545), ("3", "rf"): (0, 0.9333, 0.9298),
        ("4", "svm"): (0, 0.9889, 0.9886), ("4", "rf"): (0, 0.9778, 0.9762),
        ("5", "svm"): (1, 0.6444, 0.5917), ("5", "rf"): (1, 0.9778, 0.9762),
    }
    for (split, est), (seed, acc, f1) in sorted(table.items()):
        rows.append([split, est, str(seed), "%.4f" % acc, "%.4f" % f1])
    write_text(os.path.join(root, "data", "split_scores.csv"),
               "\n".join(",".join(r) for r in rows) + "\n")
    case = {"case_id": "test-metrics", "question": "Which split/estimator cell is off?"}
    if with_contract == "list":
        case["output_contract"] = ["summary", "anomalies", "causes", "recheck", "status"]
    elif with_contract == "schema":
        case["output_contract"] = {"required": ["anomalies", "causes"],
                                  "properties": {"anomalies": {"type": "array"},
                                                 "causes": {"type": "array"},
                                                 "status": {"type": "object"}}}
    elif with_contract == "text":
        case["output_contract"] = "quantitative_summary, anomalies, causes"
    elif with_contract == "none":
        pass
    write_json(os.path.join(root, "case.json"), case)
    write_text(os.path.join(root, "task.md"), "Interpret the 5-split x 2-estimator table.")
    return root


# --------------------------------------------------------------------------- #
# xlsx builder
# --------------------------------------------------------------------------- #

CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
%s
</Types>"""

ROOT_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>
</Relationships>"""


def _col(i):
    out = ""
    i += 1
    while i:
        i, rem = divmod(i - 1, 26)
        out = chr(65 + rem) + out
    return out


def _sheet_xml(rows, use_inline=False, shared=None):
    parts = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
             '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>']
    for r, row in enumerate(rows, start=1):
        parts.append('<row r="%d">' % r)
        for c, val in enumerate(row):
            ref = "%s%d" % (_col(c), r)
            if val is None or val == "":
                continue
            if isinstance(val, tuple) and val[0] == "s":
                if use_inline:
                    text = shared[val[1]] if shared and val[1] < len(shared) else str(val[1])
                    parts.append('<c r="%s" t="inlineStr"><is><t>%s</t></is></c>'
                                 % (ref, str(text).replace("&", "&amp;").replace("<", "&lt;")))
                else:
                    parts.append('<c r="%s" t="s"><v>%d</v></c>' % (ref, val[1]))
            elif isinstance(val, (int, float)) and not isinstance(val, bool):
                parts.append('<c r="%s"><v>%s</v></c>' % (ref, val))
            else:
                parts.append('<c r="%s" t="inlineStr"><is><t>%s</t></is></c>'
                             % (ref, str(val).replace("&", "&amp;").replace("<", "&lt;")))
        parts.append("</row>")
    parts.append("</sheetData></worksheet>")
    return "".join(parts)


def build_xlsx(path, sheets, inline=False):
    """sheets: list of (name, rows). String cells are given as ('s', index) or plain
    strings when use_inline is set per call."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    shared, index = [], {}
    prepared = []
    for name, rows in sheets:
        out = []
        for row in rows:
            new = []
            for val in row:
                if isinstance(val, str) and not val.replace(".", "").replace("-", "").isdigit():
                    if val not in index:
                        index[val] = len(shared)
                        shared.append(val)
                    new.append(("s", index[val]))
                else:
                    new.append(val)
            out.append(new)
        prepared.append((name, out))
    overrides = "\n".join(
        '<Override PartName="/xl/worksheets/sheet%d.xml" ContentType="application/vnd.'
        'openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>' % (i + 1)
        for i in range(len(prepared)))
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", CONTENT_TYPES % overrides)
        zf.writestr("_rels/.rels", ROOT_RELS)
        wb = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
              '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"',
              ' xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>']
        rels = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">']
        for i, (name, _rows) in enumerate(prepared):
            wb.append('<sheet name="%s" sheetId="%d" r:id="rId%d"/>' % (name, i + 1, i + 1))
            rels.append('<Relationship Id="rId%d" Type="http://schemas.openxmlformats.org/'
                        'officeDocument/2006/relationships/worksheet" Target="worksheets/sheet%d.xml"/>'
                        % (i + 1, i + 1))
        wb.append("</sheets></workbook>")
        rels.append('<Relationship Id="rId%d" Type="http://schemas.openxmlformats.org/'
                    'officeDocument/2006/relationships/sharedStrings" Target="sharedStrings.xml"/>'
                    % (len(prepared) + 1))
        rels.append("</Relationships>")
        zf.writestr("xl/workbook.xml", "".join(wb))
        zf.writestr("xl/_rels/workbook.xml.rels", "".join(rels))
        zf.writestr("xl/sharedStrings.xml",
                    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                    '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                    'count="%d" uniqueCount="%d">%s</sst>'
                    % (len(shared), len(shared),
                       "".join("<si><t>%s</t></si>" % s.replace("&", "&amp;").replace("<", "&lt;")
                               for s in shared)))
        for i, (_n, rows) in enumerate(prepared):
            zf.writestr("xl/worksheets/sheet%d.xml" % (i + 1), _sheet_xml(rows, use_inline=inline, shared=shared))
    return path


def workbook_case(root):
    """12 sheets: a primary assay sheet, a summary that disagrees, a notes sheet."""
    sheets = []
    primary = [["# Cefixime assay workbook -- synthetic"],
               ["sample", "batch", "replicate", "conc_mg_per_L", "peak_area"],
               ["X01", "B1", 1, 12.4, 88123], ["X01", "B1", 2, 12.6, 88410],
               ["X02", "B2", 1, 30.1, 210455], ["X02", "B2", 2, 30.4, 211002],
               ["X03", "B3", 1, 8.2, 60112], ["X03", "B3", 2, 8.4, 60301]]
    summary = [["# summary sheet typed from the primary sheet"],
               ["sample", "batch", "conc_mg_per_L"],
               ["X01", "B1", 12.5], ["X02", "B2", 30.25], ["X03", "B3", 0.0083]]
    notes = [["# analyst notes"], ["note"], ["X03 second injection repeated"]]
    sheets.append(("assay_primary", primary))
    sheets.append(("summary", summary))
    sheets.append(("notes", notes))
    for i in range(9):
        sheets.append(("run_%02d" % (i + 1),
                       [["sample", "batch", "conc_mg_per_L"],
                        ["X%02d" % (i + 1), "B%d" % (i % 3 + 1), 10.0 + i]]))
    build_xlsx(os.path.join(root, "data", "cefixime_workbook.xlsx"), sheets)
    write_json(os.path.join(root, "case.json"),
               {"case_id": "test-workbook",
                "question": "Do the twelve sheets agree, and which values are anomalous?",
                "output_contract": ["summary", "anomalies", "causes", "recheck"]})
    write_text(os.path.join(root, "task.md"), "Twelve-sheet workbook plus full paper.")
    return root


# --------------------------------------------------------------------------- #
# .mat builder (level 5)
# --------------------------------------------------------------------------- #

def _element(dtype, payload, endian="<"):
    pad = (-len(payload)) % 8
    return struct.pack(endian + "II", dtype, len(payload)) + payload + b"\x00" * pad


def build_mat(path, name, values, dims, compress=False):
    """Write a level-5 MAT file holding one real double matrix (column-major)."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    header = bytearray(128)
    text = b"MATLAB 5.0 MAT-file, written by fixtures.py"
    header[0:len(text)] = text
    struct.pack_into("<H", header, 124, 0x0100)
    header[126:128] = b"IM"
    flags = struct.pack("<II", 6, 0)                      # miUINT32, class double
    dims_payload = struct.pack("<" + "i" * len(dims), *dims)
    name_bytes = name.encode("ascii")
    data_payload = struct.pack("<" + "d" * len(values), *values)
    matrix = (_element(6, flags) + _element(5, dims_payload) +
              _element(1, name_bytes) + _element(9, data_payload))
    element = _element(14, matrix)
    if compress:
        full = _element(14, matrix)          # the compressed element holds the whole tag+payload
        compressor = zlib.compressobj(9)
        blob = compressor.compress(full) + compressor.flush()
        element = _element(15, blob)
    with open(path, "wb") as fh:
        fh.write(bytes(header))
        fh.write(element)
    return path


def mat_case(root):
    """Two columns (x, y) in a compressed MAT array, y with one clear outlier."""
    xs = [i * 0.5 for i in range(20)]
    ys = [10.0 + 4.0 * x for x in xs]
    ys[13] = 300.0
    values = xs + ys                                        # column-major: col 1 = x
    build_mat(os.path.join(root, "data", "sweep.mat"), "sweep", values, [20, 2],
              compress=True)
    write_json(os.path.join(root, "case.json"),
               {"case_id": "test-mat", "question": "Read the MATLAB sweep and find the spike."})
    write_text(os.path.join(root, "task.md"), "MATLAB level-5 numeric array.")
    return root


def edge_case(root, kind):
    """A family of small adversarial inputs; each returns the input dir."""
    data = os.path.join(root, "data")
    if kind == "empty_file":
        write_text(os.path.join(data, "empty.csv"), "")
        write_json(os.path.join(root, "case.json"), {"case_id": "edge-empty"})
    elif kind == "header_only":
        write_text(os.path.join(data, "h.csv"), "x,y\n")
        write_json(os.path.join(root, "case.json"), {"case_id": "edge-header-only"})
    elif kind == "no_case":
        write_text(os.path.join(data, "h.csv"), "x,y\n1,2\n2,4\n3,6\n")
    elif kind == "all_missing_column":
        write_text(os.path.join(data, "m.csv"),
                   "sample,x,y,z\nA,1,2,\nA,2,4,\nA,3,6,\nA,4,8,\nB,1,2,\nB,2,4,\n")
        write_json(os.path.join(root, "case.json"), {"case_id": "edge-missing"})
    elif kind == "bom_semicolon_thousands":
        write_text(os.path.join(data, "b.csv"),
                   "\ufeffsample;time_s;value_N\nA;0;1.234,5\nA;1;2.000,0\n"
                   "A;2;3.100,5\nA;3;4.000,0\nA;4;5.200,5\n")
        write_json(os.path.join(root, "case.json"), {"case_id": "edge-bom"})
    elif kind == "unicode_minus_ambiguous_comma":
        write_text(os.path.join(data, "u.csv"),
                   "sample,x,y\nA,0,\u22121.5\nA,1,3,1\nA,2,4.5\nA,3,6.0\nA,4,7.5\n")
        write_json(os.path.join(root, "case.json"), {"case_id": "edge-unicode"})
    elif kind == "unsupported_binary":
        os.makedirs(data, exist_ok=True)
        with open(os.path.join(data, "legacy.xls"), "wb") as fh:
            fh.write(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 64)
        write_text(os.path.join(data, "ok.csv"), "sample,x,y\nA,0,1\nA,1,2\nA,2,3\n")
        write_json(os.path.join(root, "case.json"), {"case_id": "edge-binary"})
    elif kind == "single_replicate_levels":
        write_text(os.path.join(data, "s.csv"),
                   "site,response\na,1.0\nb,1.1\nc,1.2\nd,9.9\ne,1.05\n")
        write_json(os.path.join(root, "case.json"), {"case_id": "edge-single-rep"})
    elif kind == "no_numeric":
        write_text(os.path.join(data, "t.csv"),
                   "sample,comment\nA,ok\nB,re-run\nC,ok\n")
        write_json(os.path.join(root, "case.json"), {"case_id": "edge-text"})
    elif kind == "duplicate_block":
        write_text(os.path.join(data, "d.csv"),
                   "sample,x,y\nA,0,1\nA,1,2\nA,2,3\nA,0,1\nA,1,2\nA,2,3\n")
        write_json(os.path.join(root, "case.json"), {"case_id": "edge-duplicate"})
    elif kind == "time_reversal":
        rows = ["sample,time_s,value"]
        for i in range(10):
            rows.append("A,%d,%.2f" % (i, 10 + i))
        rows.append("A,3,13.0")
        write_text(os.path.join(data, "r.csv"), "\n".join(rows) + "\n")
        write_json(os.path.join(root, "case.json"), {"case_id": "edge-time"})
    elif kind == "unit_conflict":
        write_text(os.path.join(data, "a.csv"), "sample,conc_mg_per_L\nA,12.5\nB,30.2\n")
        write_text(os.path.join(data, "b.csv"), "sample,conc_ug_per_mL\nA,12.5\nB,30.4\n")
        write_json(os.path.join(root, "case.json"), {"case_id": "edge-unit"})
    elif kind == "json_records":
        write_json(os.path.join(data, "rec.json"),
                   [{"sample": "A", "x": 0, "y": 1.0}, {"sample": "A", "x": 1, "y": 2.0},
                    {"sample": "B", "x": 0, "y": 5.0}, {"sample": "B", "x": 1, "y": 6.0}])
        write_json(os.path.join(root, "case.json"), {"case_id": "edge-json"})
    elif kind == "contract_text":
        write_text(os.path.join(data, "s.csv"), "split,score\n1,0.9\n2,0.8\n3,0.4\n4,0.9\n")
        write_json(os.path.join(root, "case.json"),
                   {"case_id": "edge-contract-text",
                    "output_contract": "趋势, 异常点, 可能原因, 复核步骤, 无法判断"})
    elif kind == "contract_unknown_fields":
        write_text(os.path.join(data, "s.csv"), "split,score\n1,0.9\n2,0.8\n3,0.4\n4,0.9\n")
        write_json(os.path.join(root, "case.json"),
                   {"case_id": "edge-contract-unknown",
                    "output_contract": ["anomalies", "quantum_flux_estimate"]})
    elif kind == "saturation_below_threshold":
        rows = ["sample,x,y"]
        for i in range(10):
            rows.append("A,%.1f,%.2f" % (0.2 * i, min(1.0 * i, 8.0) + (0 if i < 9 else 0.01)))
        write_text(os.path.join(data, "sat.csv"), "\n".join(rows) + "\n")
        write_json(os.path.join(root, "case.json"),
                   {"case_id": "edge-near-saturation",
                    "instrument": {"declared_range": [0, 8.0]}})
    elif kind == "inline_data":
        write_json(os.path.join(root, "case.json"),
                   {"case_id": "edge-inline",
                    "question": "Inline measurements",
                    "measurements": {"time_s": [0, 1, 2, 3, 4, 5],
                                     "load_N": [1.0, 2.1, 3.0, 4.2, 5.0, 12.0]}})
    elif kind == "clean_control":
        rows = ["sample,x,y"]
        for s in range(5):
            for i in range(10):
                rows.append("S%d,%.1f,%.2f" % (s, 0.2 * i, 2.0 * i + s * 0.01))
        write_text(os.path.join(data, "clean.csv"), "\n".join(rows) + "\n")
        write_json(os.path.join(root, "case.json"), {"case_id": "edge-clean"})
    else:
        raise ValueError("unknown edge case %r" % kind)
    write_text(os.path.join(root, "task.md"), "Adversarial shape: %s" % kind)
    return root


def many_files_case(root, n_files=120):
    """One file per trace: the shape of a 197-trace delivery."""
    data = os.path.join(root, "data")
    os.makedirs(data, exist_ok=True)
    batches = ["B1", "B2", "B3", "B4"]
    for i in range(n_files):
        name = "trace_%03d" % (i + 1)
        batch = batches[i % 4]
        channel = "CH1" if i % 2 == 0 else "CH2"
        slope = 1.00 + 0.004 * ((i * 37) % 11 - 5)
        sat = None
        if i == 6:
            slope = 0.61           # the gross outlier
        if i == 13:
            sat = 152.30           # clipped
        rows = ["# %s / %s / %s" % (name, batch, channel), "displacement_mm,load_N"]
        for j in range(12):
            x = round(0.2 * j, 2)
            y = slope * x * 100.0
            if x > 1.6:
                y = slope * 160.0 + (x - 1.6) * 4.0
            if sat is not None:
                y = min(y, sat)
            rows.append("%.1f,%.2f" % (x, y))
        write_text(os.path.join(data, "%s.csv" % name), "\n".join(rows) + "\n")
    write_text(os.path.join(data, "batch_map.csv"),
               "sample,batch,channel\n" + "\n".join(
                   "trace_%03d,%s,%s" % (i + 1, batches[i % 4],
                                         "CH1" if i % 2 == 0 else "CH2")
                   for i in range(n_files)) + "\n")
    write_json(os.path.join(root, "case.json"),
               {"case_id": "test-many-files",
                "question": "197-style delivery: one file per trace. Which traces deviate?",
                "instrument": {"declared_range": [0.0, 152.3]}})
    write_text(os.path.join(root, "task.md"), "Raw traces delivered one file per trace.")
    return root
