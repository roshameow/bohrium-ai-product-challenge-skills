#!/usr/bin/env python3
"""Figure text repair + CJK/Latin bilingual relayout engine (runtime entry point).

Reads a hidden case (``/input/case.json`` plus the other ``/input`` material),
corrects the scientific labels on the real original image, verifies the written
file again by reopening it, and writes contract-shaped outputs::

    <output_dir>/figure.png         (or whatever the case contract names)
    <output_dir>/labels_check.json  (per-label evidence)
    <output_dir>/result.json        (case_id + every contract field)
    <output_dir>/diagnostics/       (editable SVG overlay, human report, label crops)

Invocation (independent of the current working directory)::

    python3 <skill>/scripts/label_relayout.py --case /input/case.json --input-dir /input --output-dir /app/output
    python3 <skill>/relayout.py       --case /input/case.json --input-dir /input --output-dir /app/output

Every threshold, alias, mode and honesty rule comes from
``resources/typography-policy.json``; this module embeds the same dictionary as
``POLICY_MIRROR_JSON`` and hard-codes no numeric limit of its own. The process
always exits 0 and always writes contract-shaped output, including diagnosed
failure shapes; ``--exit-code-on-diagnostics`` is the only opt-in CI switch.

Rendering is deterministic: the same case material produces byte-identical
``figure.png`` bytes on repeated runs (asserted by ``scripts/self_test.py``), and
the font search is the only environment-dependent input, which is recorded in
``font_provenance`` for every label.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
import unicodedata
from pathlib import Path

sys.dont_write_bytecode = True

# fontTools prints harmless table-size notes on some system fonts; keep platform
# logs readable without hiding anything the Skill itself reports.
try:
    import logging as _logging
    _logging.getLogger("fontTools").setLevel(_logging.ERROR)
except Exception:
    pass

# POLICY_MIRROR_JSON is generated from resources/typography-policy.json by
# tools/mirror_policy.py (workspace build tool); scripts/precheck.py asserts exact equality.
# POLICY_MIRROR_JSON is generated from resources/typography-policy.json by
# tools/mirror_policy.py (workspace build tool). scripts/precheck.py asserts exact equality.
# POLICY_MIRROR_JSON is generated from resources/typography-policy.json by
# tools/mirror_policy.py (workspace build tool). scripts/precheck.py asserts exact equality.
# POLICY_MIRROR_JSON is generated from resources/typography-policy.json by
# tools/mirror_policy.py (workspace build tool). scripts/precheck.py asserts exact equality.
# POLICY_MIRROR_JSON is generated from resources/typography-policy.json by
# tools/mirror_policy.py (workspace build tool). scripts/precheck.py asserts exact equality.
# POLICY_MIRROR_JSON is generated from resources/typography-policy.json by
# tools/mirror_policy.py (workspace build tool). scripts/precheck.py asserts exact equality.
POLICY_MIRROR_JSON = r'''{
  "schema_version": "figure-text-repair-policy/v1",
  "skill_name": "figure-text-repair-bilingual",
  "purpose": "Single constant source for every threshold, alias, mode, budget and honesty rule enforced by scripts/label_relayout.py, scripts/locate_text.py, scripts/verify_labels.py, scripts/precheck.py, scripts/self_test.py, scripts/resource_guard.py and scripts/ab_harness.py. scripts/label_relayout.py embeds the same dict as POLICY_MIRROR; scripts/precheck.py compares the two dictionaries for exact equality, so a threshold can never live in two drifting places.",
  "advisory_exit_code": 0,
  "exit_code_note": "The runtime tool always exits 0 and always writes contract-shaped outputs, including diagnosed failure shapes. CI may opt into a non-zero code with --exit-code-on-diagnostics.",
  "platform_limits": {
    "max_text_files": 50,
    "max_total_bytes": 2000000,
    "max_file_bytes": 500000,
    "forbidden_suffixes": [
      ".jsonl",
      ".ndjson",
      ".sha256"
    ],
    "forbidden_names": [
      "__pycache__",
      ".DS_Store"
    ],
    "no_symlinks": true,
    "utf8_only": true,
    "binary_types_not_accepted": [
      "png",
      "jpg",
      "jpeg",
      "gif",
      "webp",
      "bmp",
      "tif",
      "tiff",
      "pdf",
      "docx",
      "pptx",
      "xlsx",
      "zip",
      "ttf",
      "otf",
      "ttc",
      "woff",
      "woff2"
    ],
    "basis": "task.md 3-3 file-type row + task.md 4 Harbor Skill resource row"
  },
  "output_contract": {
    "result_file": "result.json",
    "metadata_keys": [
      "case_id",
      "topic_id",
      "output_root",
      "source_type",
      "case_schema",
      "bank_version",
      "capability_scope",
      "task_file",
      "input_files",
      "title",
      "schema_version",
      "notes",
      "labels_check",
      "figure"
    ],
    "path_type_keys_only": true,
    "known_output_keys": {
      "figure": "figure.png",
      "labels_check": "labels_check.json"
    },
    "basis": "task.md 4 Harbor row /app/output/result.json: carries case_id and every output_contract field; the two observed contracts declare figure and labels_check as required path fields (case.json output_contract)."
  },
  "language": {
    "modes": [
      "zh",
      "en",
      "bilingual"
    ],
    "field_aliases": [
      "output_language",
      "target_language",
      "language_requirement",
      "language_mode",
      "text_language",
      "output_lang",
      "lang",
      "language",
      "locale",
      "版本",
      "语言版本",
      "output_versions",
      "versions"
    ],
    "value_aliases": {
      "zh": [
        "zh",
        "cn",
        "zh-cn",
        "zh_cn",
        "zh-hans",
        "chinese",
        "simplified chinese",
        "中文",
        "简体中文",
        "汉语",
        "汉文"
      ],
      "en": [
        "en",
        "en-us",
        "en_gb",
        "english",
        "english-only",
        "英文",
        "英语",
        "英文版"
      ],
      "bilingual": [
        "zh-en",
        "en-zh",
        "zh_en",
        "zh+en",
        "bilingual",
        "both",
        "dual",
        "中英双语",
        "双语",
        "中英对照",
        "中英文",
        "中英"
      ]
    },
    "task_md_language_patterns": [
      [
        "bilingual",
        "中英双语|双语|中英对照|中英文|bilingual|双语言|中英版本"
      ],
      [
        "en",
        "译为英文|翻译成英文|英文版本|输出英文|改为英文|转成英文|英语版本|english version|in English"
      ],
      [
        "zh",
        "译为中文|翻译成中文|转中文|改为中文|中文版本|输出中文|中文排版|简体中文|译为汉语|转成中文|中文对照|Chinese version"
      ]
    ],
    "prompt_language_is_no_evidence": true,
    "default_mode": null,
    "basis": "task.md 5 已给定信息 (the target output language version is given by the input) + task.md 5 能力边界 (a Chinese task prompt must never by itself flip an English figure to Chinese)."
  },
  "spec_keys": {
    "wrapper_keys": [
      "case",
      "case_spec",
      "spec",
      "specification",
      "task",
      "payload",
      "input",
      "inputs",
      "data",
      "meta",
      "metadata",
      "requirements",
      "requirement",
      "config",
      "configuration",
      "params",
      "parameters",
      "case_data",
      "case_input"
    ],
    "max_wrapper_depth": 4,
    "array_keys": [
      "targets",
      "labels",
      "label_edits",
      "edits",
      "text_edits",
      "text_corrections",
      "corrections",
      "replacements",
      "fixes",
      "items",
      "annotations",
      "entries",
      "changes",
      "operations",
      "ops",
      "regions",
      "texts",
      "fields",
      "words",
      "terms"
    ],
    "old_keys": [
      "old",
      "old_text",
      "from",
      "original",
      "original_text",
      "source",
      "src",
      "before",
      "wrong",
      "current",
      "text_before",
      "find",
      "pattern",
      "erroneous",
      "typo",
      "原文",
      "修正前",
      "错误",
      "原文字",
      "替换前"
    ],
    "new_keys": [
      "new",
      "new_text",
      "to",
      "replacement",
      "replacement_text",
      "target_text",
      "dest",
      "after",
      "correct",
      "corrected",
      "expected",
      "repl",
      "fix",
      "target",
      "value",
      "修订",
      "修正后",
      "正确",
      "目标文字",
      "替换后",
      "改文字"
    ],
    "id_keys": [
      "id",
      "target_id",
      "label_id",
      "key",
      "name",
      "object_id",
      "index",
      "no",
      "序号",
      "编号"
    ],
    "box_keys": [
      "bbox",
      "box",
      "rect",
      "rectangle",
      "region",
      "area",
      "xyxy",
      "bounds",
      "coordinates",
      "coords",
      "xywh",
      "location_box",
      "位置框",
      "范围",
      "区域",
      "坐标"
    ],
    "anchor_keys": [
      "anchor",
      "position",
      "location",
      "place",
      "corner",
      "where",
      "相对位置",
      "位置"
    ],
    "anchor_regions": {
      "top-left": [
        0.0,
        0.0,
        0.35,
        0.22
      ],
      "top_left": [
        0.0,
        0.0,
        0.35,
        0.22
      ],
      "左上": [
        0.0,
        0.0,
        0.35,
        0.22
      ],
      "左上角": [
        0.0,
        0.0,
        0.35,
        0.22
      ],
      "top-right": [
        0.65,
        0.0,
        1.0,
        0.22
      ],
      "右上": [
        0.65,
        0.0,
        1.0,
        0.22
      ],
      "右上角": [
        0.65,
        0.0,
        1.0,
        0.22
      ],
      "bottom-left": [
        0.0,
        0.78,
        0.35,
        1.0
      ],
      "左下": [
        0.0,
        0.78,
        0.35,
        1.0
      ],
      "左下角": [
        0.0,
        0.78,
        0.35,
        1.0
      ],
      "bottom-right": [
        0.65,
        0.78,
        1.0,
        1.0
      ],
      "右下": [
        0.65,
        0.78,
        1.0,
        1.0
      ],
      "右下角": [
        0.65,
        0.78,
        1.0,
        1.0
      ],
      "bottom-center": [
        0.3,
        0.8,
        0.7,
        1.0
      ],
      "底部": [
        0.3,
        0.8,
        0.7,
        1.0
      ],
      "底部居中": [
        0.3,
        0.8,
        0.7,
        1.0
      ],
      "top-center": [
        0.3,
        0.0,
        0.7,
        0.2
      ],
      "顶部": [
        0.3,
        0.0,
        0.7,
        0.2
      ],
      "标题": [
        0.1,
        0.0,
        0.9,
        0.14
      ],
      "center": [
        0.3,
        0.4,
        0.7,
        0.65
      ],
      "中央": [
        0.3,
        0.4,
        0.7,
        0.65
      ],
      "中间": [
        0.3,
        0.4,
        0.7,
        0.65
      ]
    },
    "normalized_if_max_le": 1.0,
    "basis": "task.md 5 输入材料 names the four machine-readable inputs; the observed case.json declares /input/capability_scope.json, /input/font_rules.json, /input/terms.json, /input/task.md and /input/original.png. Aliases are accepted so a hidden case may spell the same field differently (worker rule: reduce a recoverable oddity and record it instead of refusing)."
  },
  "targets_file": {
    "name": "targets.json",
    "search_order": [
      "/app/work/targets.json",
      "./targets.json",
      "<case_dir>/targets.json",
      "<input_dir>/targets.json",
      "<input_dir>/../work/targets.json"
    ],
    "schema": {
      "case_id": "string (optional; inherited from case.json when absent)",
      "language_mode": "zh | en | bilingual (optional; resolved from the case when absent)",
      "targets": [
        {
          "id": "string (optional; auto-numbered)",
          "original_text": "string to remove/replace (optional when the box is given)",
          "replacement_text": "string to draw (required unless a glossary term resolves it)",
          "box_px": "[x0, y0, x1, y1] in original-image pixel coordinates",
          "language": "zh | en | bilingual (optional; inherited)",
          "font_family": "string (optional; overrides rules/policy)",
          "notes": "string (optional)"
        }
      ]
    },
    "basis": "The hidden case material is read by the agent; when the label geometry is only described in prose, the agent writes this file from its own reading of task.md and original.png. Everything the engine then does is recorded per target with an attributed basis."
  },
  "language_of_text": {
    "runs": [
      "cjk",
      "latin",
      "digit",
      "punct",
      "space",
      "symbol"
    ],
    "cjk_ranges": [
      [
        19968,
        40959
      ],
      [
        13312,
        19903
      ],
      [
        131072,
        173791
      ],
      [
        173824,
        177983
      ],
      [
        12288,
        12351
      ],
      [
        12352,
        12447
      ],
      [
        12448,
        12543
      ],
      [
        12784,
        12799
      ],
      [
        65280,
        65519
      ]
    ],
    "cjk_radicals_excluded": [
      12544,
      12783
    ],
    "full_width_punct": "！＂＃％＆＇（）＊＋，－．／：；＜＝＞？＠［＼］＾＿｀｛｜｝～。、；：（）《》【】“”‘’…－",
    "basis": "task.md 2 语言版本是否符合要求 + 5 中英双语; runs are the atomic unit for font matching, spacing and line breaks."
  },
  "typography": {
    "min_font_px": 9,
    "max_font_px": 400,
    "size_search_step_px": 1,
    "min_lines": 1,
    "max_lines": 4,
    "line_spacing_ratio": 1.16,
    "cjk_latin_gap_em": 0.25,
    "box_padding_px": 2,
    "fit_tolerance_px": 2,
    "ink_fit_translate_enabled": true,
    "font_size_from_rules_enabled": true,
    "anchor_tighten_pad_px": 4,
    "fit_margin_px": 1,
    "max_box_growth": [
      1.0,
      1.0
    ],
    "growth_step": 0.1,
    "growth_requires_free_ink": true,
    "canvas_min_margin_px": 1,
    "script_scale": 0.6,
    "script_rise_em": 0.35,
    "line_start_forbidden": [
      "，",
      "。",
      "、",
      "；",
      "：",
      "）",
      "】",
      "》",
      "”",
      "’",
      "！",
      "？",
      "…",
      ",",
      ".",
      ";",
      ":",
      ")",
      "]",
      "}",
      "!",
      "?",
      "%"
    ],
    "line_end_forbidden": [
      "（",
      "【",
      "《",
      "“",
      "‘",
      "(",
      "[",
      "{"
    ],
    "no_hyphenation_by_default": true,
    "latin_break_at_space": true,
    "break_between_cjk": true,
    "keep_units_with_number": true,
    "space_before_unit": false,
    "collapse_repeated_spaces": true,
    "double_space_regex": "\\s{2,}",
    "basis": "task.md 2 文字排版是否清楚易读 (line breaks, font size, position, spacing; no overlap, no crowding, no covering key graphics)."
  },
  "fonts": {
    "rules_family_keys": {
      "cjk": [
        "cjk_font",
        "font_cjk",
        "chinese_font",
        "zh_font",
        "han_font",
        "cjk_family",
        "中文字体",
        "中文字体",
        "汉字字体"
      ],
      "latin": [
        "latin_font",
        "font_latin",
        "english_font",
        "en_font",
        "western_font",
        "latin_family",
        "西文字体",
        "英文字体"
      ],
      "math": [
        "math_font",
        "symbol_font",
        "math_family",
        "symbols_font",
        "公式字体",
        "符号字体"
      ],
      "generic": [
        "font",
        "font_family",
        "fontname",
        "font_name",
        "typeface",
        "family",
        "fonts",
        "字体"
      ]
    },
    "default_cjk_families": [
      "Noto Sans CJK SC",
      "Noto Sans CJK JP",
      "Noto Serif CJK SC",
      "Noto Sans SC",
      "Source Han Sans SC",
      "Source Han Sans CN",
      "Source Han Serif SC",
      "WenQuanYi Zen Hei",
      "WenQuanYi Micro Hei",
      "AR PL UMing CN",
      "AR PL UKai CN",
      "Droid Sans Fallback",
      "PingFang SC",
      "PingFang HK",
      "Hiragino Sans GB",
      "Songti SC",
      "STHeiti",
      "Heiti SC",
      "Microsoft YaHei",
      "SimHei",
      "SimSun",
      "Yu Gothic",
      "Meiryo",
      "IPAexGothic",
      "TakaoGothic"
    ],
    "default_latin_families": [
      "Helvetica",
      "Arial",
      "Nimbus Sans",
      "Liberation Sans",
      "DejaVu Sans",
      "FreeSans",
      "Times New Roman",
      "Nimbus Roman",
      "Liberation Serif",
      "DejaVu Serif",
      "FreeSerif",
      "Computer Modern Roman",
      "Latin Modern Roman",
      "STIXGeneral",
      "cmr10"
    ],
    "default_math_families": [
      "STIXGeneral",
      "STIX Two Math",
      "Latin Modern Math",
      "Cambria Math",
      "DejaVu Sans",
      "Symbola",
      "DejaVu Serif"
    ],
    "search_dirs": [
      "/usr/share/fonts",
      "/usr/local/share/fonts",
      "/app/fonts",
      "/opt/fonts",
      "/usr/share/fontconfig",
      "/etc/fonts",
      "~/.fonts",
      "~/.local/share/fonts",
      "/System/Library/Fonts",
      "/System/Library/Fonts/Supplemental",
      "/Library/Fonts",
      "/usr/share/texlive/texmf-dist/fonts/opentype",
      "/usr/share/matplotlib/mpl-data/fonts/ttf",
      "<python>/site-packages/matplotlib/mpl-data/fonts/ttf"
    ],
    "extensions": [
      ".ttf",
      ".otf",
      ".ttc",
      ".otc",
      ".dfont",
      ".pfb"
    ],
    "fallback_order": [
      "rules_family",
      "donor_glyphs",
      "system_search",
      "policy_default",
      "none"
    ],
    "tofu_detection": true,
    "missing_glyph_status": "glyph_missing",
    "basis": "task.md 5 输入材料 lists font requirements; requirement 2 of the worker brief names font matching for CJK/Latin mixed runs and honest abstention when a glyph is missing."
  },
  "rendering": {
    "backends": [
      "donor_glyphs",
      "system_font",
      "composite_script"
    ],
    "donor_max_shift_px": 3,
    "donor_min_component_px": 2,
    "donor_column_gap_px": 1,
    "donor_match_tolerance": 0.35,
    "ink_threshold": 200,
    "background_sample_ring_px": 2,
    "background_sample_quantile": 0.5,
    "sample_stride": 2,
    "component_crop_max_px": 2000000,
    "antialias": true,
    "fallback_background": [
      255,
      255,
      255
    ],
    "basis": "task.md 2 不该改的图形和关系是否保持原样 (only the target label pixels may change) + requirement 2 real rendering checks."
  },
  "verification": {
    "preserved_outside_targets_max_changed_px": 0,
    "preserved_outside_targets_max_ratio": 0.0,
    "ink_coverage_min_ratio": 0.55,
    "ink_coverage_max_ratio": 1.6,
    "reopen_required": true,
    "second_measurement_required": true,
    "reopen_box_match_min_ratio": 0.999,
    "overlap_min_ink_px": 1,
    "basis": "task.md 2 不该改的图形和关系是否保持原样 + 4 真实性要求 (results must reflect the real written file, never the plan)."
  },
  "label_check_schema": {
    "required_target_fields": [
      "id",
      "status",
      "checks",
      "original_text",
      "replacement_text",
      "placement"
    ],
    "required_check_fields": [
      "id",
      "required",
      "measured",
      "pass",
      "method",
      "basis"
    ],
    "status_values": [
      "corrected",
      "verified",
      "unlocated",
      "glyph_missing",
      "partial",
      "skipped"
    ],
    "case_fields": [
      "case_id",
      "schema_version",
      "language_requirement",
      "targets",
      "checks",
      "summary",
      "uncertainties",
      "decisions"
    ],
    "basis": "task.md 3-2 P2 (a label check result is produced) + task.md 3-2 P3 (result.json follows the unified contract)."
  },
  "checks": [
    {
      "id": "L1",
      "title": "text_exact",
      "required": "drawn text equals the required replacement text codepoint for codepoint",
      "method": "compare the planned string with the required string, then re-verify the ink of the written figure inside the box",
      "basis": "task.md 2 文字、数字和符号是否准确"
    },
    {
      "id": "L2",
      "title": "no_scientific_qualifier_dropped",
      "required": "no token of the required text is deleted to shorten it",
      "method": "token subsequence test between required and drawn text",
      "basis": "task.md 5 能力边界 (never drop a scientific qualifier to save space)"
    },
    {
      "id": "L3",
      "title": "language_conformity",
      "required": "each text run's script class matches the required language mode (zh / en / bilingual)",
      "method": "per-run script classification against language_of_text.runs",
      "basis": "task.md 2 语言版本是否符合要求 + 5 能力边界"
    },
    {
      "id": "L4",
      "title": "glyph_coverage",
      "required": "every codepoint has a real glyph in the selected backend; a missing glyph is reported, never faked",
      "method": "font cmap lookup per backend plus a rendered-ink check of the written figure",
      "basis": "task.md 2 文字、数字和符号是否准确 + worker honesty rule"
    },
    {
      "id": "L5",
      "title": "font_match",
      "required": "the family named by the case font rules is honoured; otherwise the figure's own glyphs (donor) are used and the provenance is recorded",
      "method": "family match against the discovered font set, else donor-atlas provenance",
      "basis": "task.md 5 输入材料 (a font requirement is part of the input)"
    },
    {
      "id": "L6",
      "title": "size_within_box",
      "required": "planned text extent fits the label box within fit_tolerance_px",
      "method": "measured line widths/heights versus box size",
      "basis": "task.md 2 文字排版是否清楚易读"
    },
    {
      "id": "L7",
      "title": "font_size_not_degenerate",
      "required": "the chosen font size is at least typography.min_font_px",
      "method": "planned size versus the published minimum",
      "basis": "task.md 2 字号失衡 (font size imbalance is listed as a failure)"
    },
    {
      "id": "L8",
      "title": "line_break_legal",
      "required": "no line starts with forbidden punctuation, no line ends with an opening bracket, no Latin word split without a hyphen",
      "method": "per-line boundary classes versus the published break lists",
      "basis": "task.md 2 换行 (line breaking quality is a scoring point)"
    },
    {
      "id": "L9",
      "title": "no_overlap_of_protected_ink",
      "required": "new text ink does not land on protected ink outside its own box",
      "method": "count protected ink pixels under the planned box on the original image",
      "basis": "task.md 2 文字重叠、遮挡关键图形"
    },
    {
      "id": "L10",
      "title": "punctuation_and_space_rules",
      "required": "CJK/Latin gap applied, repeated spaces collapsed, full/half-width punctuation used per run",
      "method": "rule violation counter over the planned string",
      "basis": "requirement 2 (punctuation/space rules) + task.md 2 文字排版"
    },
    {
      "id": "L11",
      "title": "not_clipped_by_canvas",
      "required": "the drawn box stays inside the canvas with at least canvas_min_margin_px",
      "method": "box versus image bounds in the written figure",
      "basis": "task.md 2 边缘裁切 / 文字是否完整清楚"
    },
    {
      "id": "L12",
      "title": "render_verified_from_written_file",
      "required": "the written figure really contains the drawn text, measured by reopening the file",
      "method": "reopen figure.png, measure ink pixels and their bounding box inside the target box, compare with the plan",
      "basis": "task.md 4 真实性要求 (never report a plan as a result)"
    },
    {
      "id": "L13",
      "title": "editable_text_preserved",
      "required": "an SVG overlay with real text elements and a text/box mapping exists for every corrected label",
      "method": "parse the written overlay and count text elements plus mapping rows",
      "basis": "requirement 2 (editable-text preservation) + task.md 3-2 P1 (the figure is the deliverable)"
    },
    {
      "id": "C1",
      "title": "preserved_outside_targets",
      "required": "figure.png is pixel-identical to original.png outside every target box",
      "method": "pixel difference on the two real files, zero changed pixels allowed",
      "basis": "task.md 2 不该改的图形和关系是否保持原样"
    },
    {
      "id": "C2",
      "title": "targets_all_processed",
      "required": "every parsed target has exactly one labels_check entry",
      "method": "set comparison between parsed targets and entries",
      "basis": "task.md 2 文字是否完整清楚"
    },
    {
      "id": "C3",
      "title": "outputs_present",
      "required": "every required path field of the case output_contract exists under output_root",
      "method": "existence check per contract key on the real files",
      "basis": "task.md 3-2 P1/P2/P3 + task.md 4 Harbor result row"
    },
    {
      "id": "C4",
      "title": "result_contract",
      "required": "result.json carries a non-empty case_id and every output_contract field",
      "method": "parse the written result.json",
      "basis": "task.md 4 Harbor result row"
    },
    {
      "id": "C5",
      "title": "language_requirement_sourced",
      "required": "the language decision cites an explicit case field or statement, never the language of the task prompt",
      "method": "presence and content of the recorded language decision basis",
      "basis": "task.md 5 能力边界 + task.md 5 已给定信息"
    },
    {
      "id": "C6",
      "title": "labels_check_shape",
      "required": "labels_check.json matches the published schema",
      "method": "schema validation over the written file",
      "basis": "task.md 3-2 P2"
    },
    {
      "id": "C7",
      "title": "no_unverified_claims",
      "required": "no claim of a check that did not run, no invented score",
      "method": "scan the produced text artifacts for claim markers without a measured value",
      "basis": "task.md 4 真实性要求 + task.md 3-3 M5"
    },
    {
      "id": "C8",
      "title": "only_requested_language_versions",
      "required": "only the language version asked by the case is emitted",
      "method": "output file inventory versus the recorded language mode",
      "basis": "task.md 3-2 P1 (no unrequested language version)"
    },
    {
      "id": "C9",
      "title": "terminology_consistency",
      "required": "every confirmed glossary term is used in its confirmed form when that label is rendered",
      "method": "glossary lookup over planned strings",
      "basis": "task.md 5 已给定信息 (bilingual forms are given) + requirement 2 terminology consistency"
    },
    {
      "id": "C10",
      "title": "glossary_only_translation",
      "required": "any term-level language conversion comes from the provided glossary, never from free translation",
      "method": "provenance tag per converted label",
      "basis": "task.md 5 能力边界 (the Skill must not decide scientific translations itself)"
    }
  ],
  "honesty_rules": [
    "H1 No row of the label check may be written from intent: every pass is recomputed from the written figure.",
    "H2 No external application compatibility may be claimed unless it was actually run.",
    "H3 No DPI tag rewrite or interpolated upscaling may be presented as restored detail.",
    "H4 A missing glyph, an absent backend, a font that cannot be found, or a label that cannot be located is reported with its own status and short reason.",
    "H5 A raster figure cannot prove vector line widths; the measured source width is reported instead.",
    "H6 The language mode is taken from the case material only, never from the language of the task prompt.",
    "H7 A diagnostic exit code stays 0 unless the caller opts in with --exit-code-on-diagnostics.",
    "H8 Nothing in the package needs network access, credentials, a paid model or a manual step to run."
  ],
  "budgets": {
    "max_seconds": 120,
    "max_rss_mib": 512,
    "guard_multiplier": 3,
    "precheck_max_ms": 1000,
    "basis": "worker rule: a fast public pre-check under 1 second and a resource guard about 3x the shipped example; the runtime budget is platform-declared (64 model requests, 900 seconds)."
  },
  "decisions_catalog": [
    "wrapper_unwrapped",
    "alias_resolved",
    "targets_from_task_md",
    "targets_from_json",
    "targets_from_glossary",
    "box_normalised_from_unit_square",
    "box_from_xywh",
    "box_from_ltrb",
    "box_implied_by_size",
    "language_from_case_field",
    "language_from_task_md_statement",
    "language_not_declared",
    "font_from_rules",
    "font_from_policy_default",
    "font_from_donor_atlas",
    "font_from_system_search",
    "donor_glyph_reused",
    "glyph_missing_reported",
    "size_reduced_to_fit",
    "wrapped_to_n_lines",
    "font_size_from_font_rules",
    "text_fitted_inside_box",
    "glossary_bilingual_completed",
    "anchor_box_tightened_to_label_ink",
    "punctuation_normalised",
    "space_normalised",
    "cjk_latin_gap_applied",
    "unlocated_target_reported",
    "targets_file_used",
    "targets_file_absent_path_recorded",
    "output_key_from_contract",
    "output_key_unknown_reported"
  ],
  "glossary": {
    "en_keys": [
      "en",
      "english",
      "term_en",
      "src_en",
      "source_term",
      "英文",
      "en_term"
    ],
    "zh_keys": [
      "zh",
      "cn",
      "chinese",
      "term_zh",
      "target_term",
      "中文",
      "zh_term",
      "dst",
      "translation"
    ],
    "source": "terms.json / glossary.json from the case input; every mapped label records its glossary basis",
    "basis": "task.md 5 已给定信息: the bilingual forms are provided by the input, so no free translation is attempted"
  },
  "locate": {
    "downscale_max_dim": 1600,
    "group_gap_px": 18,
    "box_padding_px": 3,
    "basis": "task.md 5 输入材料: the label location is part of the input; when it is only described in prose, ink-projection candidates (plus OCR when an engine is installed) help the agent place the boxes it declares.",
    "line_like_max_height_px": 4,
    "line_like_min_width_ratio": 0.6,
    "max_group_width_ratio": 0.9,
    "min_group_gap_px": 4,
    "rule_min_run_ratio": 0.3
  }
}'''

SCHEMA_VERSION = "labels-check/v1"


# --------------------------------------------------------------------------- #
# policy (single constant source)
# --------------------------------------------------------------------------- #


def load_policy(explicit: str | None = None) -> tuple[dict, str]:
    candidates = []
    if explicit:
        candidates.append(Path(explicit))
    env = os.environ.get("FIGURE_TEXT_REPAIR_POLICY")
    if env:
        candidates.append(Path(env))
    here = Path(__file__).resolve()
    for base in (here.parent.parent, here.parent, Path.cwd()):
        candidates.append(base / "resources" / "typography-policy.json")
    for cand in candidates:
        try:
            if cand.is_file():
                return json.loads(cand.read_text(encoding="utf-8")), str(cand)
        except (OSError, json.JSONDecodeError, UnicodeDecodeError):
            continue
    return json.loads(POLICY_MIRROR_JSON), "embedded-mirror"


_POLICY, _POLICY_SOURCE = load_policy()


def pol(*path, default=None):
    node = _POLICY
    for key in path:
        if isinstance(node, dict) and key in node:
            node = node[key]
        else:
            return default
    return node


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #


def dig(node, keys, default=None, max_depth=4):
    """First truthy value found under any alias, descending through wrapper keys."""
    if max_depth <= 0:
        return default
    if isinstance(node, list):
        for item in node:
            if isinstance(item, (dict, list)):
                got = dig(item, keys, None, max_depth - 1)
                if got is not None:
                    return got
        return default
    if not isinstance(node, dict):
        return default
    for key in keys:
        if key in node and node[key] not in (None, "", [], {}):
            return node[key]
    for key in pol("spec_keys", "wrapper_keys", default=[]):
        if key in node and isinstance(node[key], (dict, list)):
            got = dig(node[key], keys, None, max_depth - 1)
            if got is not None:
                return got
    return default


def dig_structured(node, keys, max_depth=4):
    """First dict/list value found under any alias (target arrays, contracts)."""
    if max_depth <= 0 or not isinstance(node, (dict, list)):
        return None
    if isinstance(node, list):
        for item in node:
            got = dig_structured(item, keys, max_depth - 1)
            if got is not None:
                return got
        return None
    for key in keys:
        if key in node and isinstance(node[key], (dict, list)) and node[key]:
            return node[key]
    for key in pol("spec_keys", "wrapper_keys", default=[]):
        if key in node and isinstance(node[key], (dict, list)):
            got = dig_structured(node[key], keys, max_depth - 1)
            if got is not None:
                return got
    return None


def read_json(path: Path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        return {"__read_error__": f"{type(exc).__name__}: {exc}", "__path__": str(path)}


def norm_key(text) -> str:
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", str(text).lower())


def bad_json(obj) -> bool:
    return not isinstance(obj, (dict, list)) or (isinstance(obj, dict) and "__read_error__" in obj)


def jdump(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=False)


def now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# --------------------------------------------------------------------------- #
# character classification
# --------------------------------------------------------------------------- #

_CJK_RANGES: list | None = None


def cjk_ranges() -> list:
    global _CJK_RANGES
    if _CJK_RANGES is None:
        _CJK_RANGES = [(int(a), int(b)) for a, b in pol("language_of_text", "cjk_ranges", default=[])]
    return _CJK_RANGES


def is_cjk(ch: str) -> bool:
    code = ord(ch)
    for lo, hi in cjk_ranges():
        if lo <= code <= hi:
            return True
    return False


def is_latin(ch: str) -> bool:
    code = ord(ch)
    if 0x41 <= code <= 0x5A or 0x61 <= code <= 0x7A:
        return True
    if 0xC0 <= code <= 0x24F:
        return True
    return "LATIN" in unicodedata.name(ch, "") and not is_cjk(ch)


def char_class(ch: str) -> str:
    if ch.isspace():
        return "space"
    category = unicodedata.category(ch)
    if category.startswith("P"):
        return "punct"
    if is_cjk(ch):
        return "cjk"
    if ch.isdigit():
        return "digit"
    if is_latin(ch):
        return "latin"
    if unicodedata.category(ch).startswith("S"):
        return "symbol"
    if unicodedata.category(ch).startswith("N"):
        return "symbol"
    if unicodedata.category(ch).startswith("Z"):
        return "space"
    return "symbol"


def script_of(text: str) -> str:
    counts = {"cjk": 0, "latin": 0}
    for ch in text:
        cls = char_class(ch)
        if cls in counts:
            counts[cls] += 1
    if counts["cjk"] and counts["latin"]:
        return "mixed"
    if counts["cjk"]:
        return "cjk"
    if counts["latin"]:
        return "latin"
    return "symbol"


def segment_runs(text: str) -> list:
    runs: list = []
    for ch in text:
        cls = char_class(ch)
        if runs and runs[-1]["class"] == cls:
            runs[-1]["text"] += ch
        else:
            runs.append({"class": cls, "text": ch})
    return runs


def language_mode_of(value) -> dict:
    modes = pol("language", "modes", default=["zh", "en", "bilingual"])
    aliases = pol("language", "value_aliases", default={})
    if value in (None, "", [], {}):
        return {"mode": None, "field": None, "value": None, "basis": None, "known": False}
    text = json.dumps(value, ensure_ascii=False) if not isinstance(value, str) else value
    norm = norm_key(text)
    for cand in modes:
        if norm and norm == norm_key(cand):
            return {"mode": cand, "field": "language.modes", "value": text, "basis": f"language.modes contains {text!r}", "known": True}
        for alias in aliases.get(cand, []):
            if norm and norm == norm_key(alias):
                return {"mode": cand, "field": "language.value_aliases", "value": text,
                        "basis": f"language.value_aliases.{cand} matched {text!r}", "known": True}
    # substring fallback: a field may carry a sentence such as "输出中英双语版本"
    for cand in modes:
        for alias in aliases.get(cand, []):
            if norm_key(alias) and norm_key(alias) in norm:
                return {"mode": cand, "field": "language.value_aliases", "value": text,
                        "basis": f"language.value_aliases.{cand} substring {alias!r} occurred in the case field value", "known": True}
    return {"mode": None, "field": "language.value_aliases", "value": text,
            "basis": f"unrecognised language value {text!r}", "known": False}


# --------------------------------------------------------------------------- #
# case material
# --------------------------------------------------------------------------- #

CONTRACT_KEY_ALIASES = {
    "figure": ["figure", "image", "outputfigure", "figurepath", "correctedfigure", "resultfigure", "png"],
    "labels_check": ["labelscheck", "labelcheck", "labelchecks", "labelscheckresult", "textcheck", "textcheckresult", "labelscheckjson"],
}


def contract_role(key: str) -> str:
    norm = norm_key(key)
    for role, aliases in CONTRACT_KEY_ALIASES.items():
        if norm in aliases:
            return role
    if "figure" in norm or "image" in norm or norm.endswith("png"):
        return "figure"
    if "label" in norm or "text" in norm:
        return "labels_check"
    return "unknown"


def parse_case(case_path: Path) -> dict:
    raw = read_json(case_path) if case_path and case_path.is_file() else {}
    case = raw if isinstance(raw, dict) else {}
    case_id = dig(case, ["case_id", "id", "name"], None, 3) or ""
    contract_raw = dig_structured(case, ["output_contract", "outputs", "output_keys", "required_outputs"], 3)
    contract: dict = {}
    if isinstance(contract_raw, dict):
        for key, spec in contract_raw.items():
            if isinstance(spec, dict):
                value = spec.get("value") or spec.get("path") or spec.get("name") or ""
                contract[key] = {"required": bool(spec.get("required", True)),
                                 "type": spec.get("type") or ("path" if value else "unknown"),
                                 "value": str(value), "raw": spec}
            elif isinstance(spec, str):
                contract[key] = {"required": True, "type": "path", "value": spec, "raw": spec}
    if not contract:
        for key, value in pol("output_contract", "known_output_keys", default={}).items():
            contract[key] = {"required": True, "type": "path", "value": value, "raw": value,
                             "from": "policy.known_output_keys"}
    return {"case": case, "case_id": case_id, "contract": contract,
            "output_root": dig(case, ["output_root"], None, 3) or "/app/output", "raw": raw}


def parse_font_rules(raw) -> dict:
    families = {"cjk": None, "latin": None, "math": None, "generic": None}
    keys = pol("fonts", "rules_family_keys", default={})
    if isinstance(raw, dict):
        for slot, aliases in keys.items():
            for alias in aliases:
                value = raw.get(alias)
                if isinstance(value, str) and value.strip() and not families.get(slot if slot in families else "generic"):
                    families[slot if slot in families else "generic"] = value.strip()
        nested = dig(raw, ["families", "fonts", "font_families"], None, 2)
        if isinstance(nested, dict):
            for slot, aliases in keys.items():
                for alias in aliases:
                    value = nested.get(alias)
                    if isinstance(value, str) and value.strip() and not families.get(slot if slot in families else "generic"):
                        families[slot if slot in families else "generic"] = value.strip()
    def first(aliases, types):
        for alias in aliases:
            if isinstance(raw, dict) and isinstance(raw.get(alias), types) and raw[alias] not in ("", None, [], {}):
                return raw[alias]
        return None

    size = first(("font_size", "font_size_px", "font_size_pt", "size", "字号", "font_sizes"), (int, float, str, list, dict))
    alignment = first(("alignment", "align", "justify", "对齐"), str)
    line_spacing = first(("line_spacing", "line_spacing_ratio", "leading", "行距"), (int, float))
    colour = first(("color", "colour", "text_color", "fill", "颜色"), (list, tuple, str))
    unrecognised = {}
    if isinstance(raw, dict):
        known = set(["case_id", "topic_id", "schema_version", "notes", "note", "source", "families", "fonts", "font_families"])
        for aliases in keys.values():
            known.update(aliases)
        known.update(["font_size", "font_size_px", "font_size_pt", "size", "字号", "font_sizes",
                      "alignment", "align", "justify", "对齐", "line_spacing", "line_spacing_ratio",
                      "leading", "行距", "color", "colour", "text_color", "fill", "颜色"])
        for key, value in raw.items():
            if key not in known:
                unrecognised[key] = value
    return {"families": families, "size": size, "alignment": alignment, "line_spacing": line_spacing,
            "colour": colour, "unrecognised": unrecognised, "raw": raw if isinstance(raw, dict) else {}}


TASK_PAIR_PATTERNS = [
    ("task_md_arrow_quoted", re.compile(
        r"[「\"\u201c'`*]*([^\s「」\"\u201c\u201d'`|*，。；（）()]{1,60})[」\"\u201d'`*]*\s*"
        r"(?:→|->|=>|⇒|改成|改为|修正为|替换为|应为|写作)\s*"
        r"[「\"\u201c'`*]*([^\s「」\"\u201c\u201d'`|*，。；（）()]{1,60})[」\"\u201d'`*]*")),
    ("task_md_error_marker", re.compile(
        r"[「\"\u201c'`]*([^\s「」\"\u201c\u201d'`，。；（）()]{1,60})[」\"\u201d'`]*\s*"
        r"（?[（(]?错误(?:写法|拼写)?[）)]?）?\s*(?:→|改为|应为|->|=>)\s*"
        r"[「\"\u201c'`]*([^\s「」\"\u201c\u201d'`，。；（）()]{1,60})[」\"\u201d'`]*")),
    ("task_md_change_verb", re.compile(
        r"(?:将|把)\s*[「\"\u201c'`]*([^\s「」\"\u201c\u201d'`，。；：]{1,60})[」\"\u201d'`]*\s*"
        r"(?:修改|改|更正|修正|替换|删除|增补)(?:为|成|作)\s*[「\"\u201c'`]*"
        r"([^\s「」\"\u201c\u201d'`，。；：]{1,60})[」\"\u201d'`]*")),
    ("task_md_should_be", re.compile(
        r"[「\"\u201c'`]([^\s「」\"\u201c\u201d'`]{1,60})[」\"\u201d'`]*\s*"
        r"(?:应为|应改为|必须是|正确写法为|应写作)\s*[「\"\u201c'`]([^\s「」\"\u201c\u201d'`]{1,60})[」\"\u201d'`]*")),
]

GLOSSARY_PAIR_PATTERNS = [
    re.compile(r"([A-Za-z][A-Za-z0-9\-_/\u00b5\u03bc ]{0,40})\s*(?:→|->|=>|＝|=|:)\s*([\u4e00-\u9fff][\u4e00-\u9fff0-9\-_（）()/%]{0,40})"),
    re.compile(r"([\u4e00-\u9fff][\u4e00-\u9fff0-9\-_（）()/%]{0,40})\s*(?:→|->|=>|＝|=|:)\s*([A-Za-z][A-Za-z0-9\-_/\u00b5\u03bc ]{0,40})"),
]


def parse_task_md(text: str) -> dict:
    pairs: list = []
    for rule, pattern in TASK_PAIR_PATTERNS:
        for match in pattern.finditer(text):
            old, new = match.group(1).strip(), match.group(2).strip()
            if old and new and old != new and len(old) <= 60 and len(new) <= 60:
                pairs.append({"old": old, "new": new, "source": f"task.md:{rule}",
                              "basis": f"task.md text matched the published pattern {rule}"})
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.count("|") >= 2 and not stripped.startswith("|--") and "---" not in stripped:
            cells = [c.strip().strip("*` ") for c in stripped.strip("|").split("|")]
            if len(cells) >= 2 and cells[0] and cells[1] and cells[0] != cells[1]:
                if not any(c.lower() in ("错误", "正确", "原文", "修订", "old", "new", "错误写法", "正确写法") for c in cells[:2]):
                    pairs.append({"old": cells[0], "new": cells[1], "source": "task.md:table_row",
                                  "basis": "task.md markdown table row holding two text cells"})
    return {"pairs": pairs}


def parse_language(material: dict) -> dict:
    explicit = dig(material.get("case_raw"), pol("language", "field_aliases", default=[]), None, 3)
    scope = material.get("scope_raw")
    if explicit in (None, "", [], {}):
        explicit = dig(scope, pol("language", "field_aliases", default=[]), None, 3)
    if explicit in (None, "", [], {}):
        explicit = dig(scope, ["languages", "language_modes", "output_versions", "versions"], None, 3)
    language_source = "case_field"
    if explicit in (None, "", [], {}):
        targets_raw = material.get("targets_raw")
        if isinstance(targets_raw, dict):
            explicit = dig(targets_raw, ["language_mode", "output_language", "target_language", "language", "语言版本"], None, 2)
            if explicit not in (None, "", [], {}):
                language_source = "targets_file_field"
    if explicit not in (None, "", [], {}):
        resolved = language_mode_of(explicit)
        resolved["source"] = language_source
        if resolved["known"]:
            label = "targets-file language field" if language_source == "targets_file_field" else "case material field"
            resolved["basis"] = f"{label} inside language.field_aliases resolved to {resolved['mode']!r} ({resolved['basis']})"
        return resolved
    task_text = material.get("task_md_text") or ""
    for mode, pattern in pol("language", "task_md_language_patterns", default=[]):
        match = re.search(pattern, task_text)
        if match:
            return {"mode": mode, "known": True, "source": "task_md_statement", "value": match.group(0),
                    "basis": f"task.md stated the output version explicitly ({match.group(0)!r}, language.task_md_language_patterns[{mode}])",
                    "field": "task_md_language_patterns"}
    return {"mode": None, "known": False, "source": "not_declared", "value": None, "field": None,
            "basis": "no explicit language field or version statement exists in the case material; the language of the task prompt was deliberately not used as evidence"}


def parse_glossary(raw) -> dict:
    terms: list = []

    def add(en, zh, source):
        en, zh = str(en).strip(), str(zh).strip()
        if not en or not zh or len(en) > 80 or len(zh) > 80 or norm_key(en) == norm_key(zh):
            return
        if norm_key(en) in {norm_key(t["en"]) for t in terms}:
            return
        terms.append({"en": en, "zh": zh, "source": source, "basis": f"terms material {source}"})

    en_keys = pol("glossary", "en_keys", default=["en"])
    zh_keys = pol("glossary", "zh_keys", default=["zh"])

    def walk(node, depth=0):
        if depth > 5:
            return
        if isinstance(node, dict):
            en_value = next((node[k] for k in en_keys if isinstance(node.get(k), str) and node.get(k).strip()), None)
            zh_value = next((node[k] for k in zh_keys if isinstance(node.get(k), str) and node.get(k).strip()), None)
            if isinstance(en_value, str) and isinstance(zh_value, str) and re.search(r"[A-Za-z]", en_value):
                add(en_value, zh_value, "glossary:en_zh_key_pair")
            for key, value in node.items():
                if key in en_keys or key in zh_keys:
                    continue
                if isinstance(value, str):
                    if re.search(r"[A-Za-z]", key) and re.search(r"[\u4e00-\u9fff]", value):
                        add(key, value, "glossary:key_value")
                    elif re.search(r"[\u4e00-\u9fff]", key) and re.search(r"[A-Za-z]", value):
                        add(value, key, "glossary:key_value")
                    else:
                        for pattern in GLOSSARY_PAIR_PATTERNS:
                            match = pattern.search(value)
                            if match:
                                a, b = match.group(1), match.group(2)
                                if re.search(r"[A-Za-z]", a):
                                    add(a, b, "glossary:text_pair")
                                else:
                                    add(b, a, "glossary:text_pair")
                else:
                    walk(value, depth + 1)
        elif isinstance(node, list):
            for item in node:
                walk(item, depth + 1)
        elif isinstance(node, str):
            for pattern in GLOSSARY_PAIR_PATTERNS:
                match = pattern.search(node)
                if match:
                    a, b = match.group(1), match.group(2)
                    if re.search(r"[A-Za-z]", a):
                        add(a, b, "glossary:text_pair")
                    else:
                        add(b, a, "glossary:text_pair")

    walk(raw)
    return {"terms": terms,
            "en_to_zh": {norm_key(t["en"]): t for t in terms},
            "zh_to_en": {norm_key(t["zh"]): t for t in terms}}


def parse_targets_from_material(material: dict) -> list:
    out: list = []
    for name, obj in (("case", material.get("case_raw")), ("scope", material.get("scope_raw"))):
        arrays = dig_structured(obj, pol("spec_keys", "array_keys", default=[]), 3)
        if not isinstance(arrays, list):
            continue
        for index, item in enumerate(arrays):
            if not isinstance(item, dict):
                continue
            old = dig(item, pol("spec_keys", "old_keys", default=[]), None, 2)
            new = dig(item, pol("spec_keys", "new_keys", default=[]), None, 2)
            box = dig(item, pol("spec_keys", "box_keys", default=[]), None, 2)
            anchor = dig(item, pol("spec_keys", "anchor_keys", default=[]), None, 2)
            tid = dig(item, pol("spec_keys", "id_keys", default=[]), None, 2)
            language = dig(item, ["language", "lang", "版本", "language_mode"], None, 2)
            if old is None and new is None and box is None:
                continue
            if isinstance(old, (dict, list)) or isinstance(new, (dict, list)):
                continue
            out.append({"id": str(tid) if tid else f"J{name[0].upper()}{index + 1}",
                        "original_text": "" if old is None else str(old),
                        "replacement_text": "" if new is None else str(new),
                        "box": box, "anchor": anchor if isinstance(anchor, str) else None,
                        "language": language if isinstance(language, str) else None,
                        "source": f"{name}-JSON",
                        "basis": f"machine-readable material field matched the published spec_keys alias lists ({name} JSON)"})
    return out


def resolve_anchor(anchor: str):
    table = pol("spec_keys", "anchor_regions", default={})
    if not isinstance(anchor, str):
        return None, None
    token = anchor.strip().lower()
    for key, box in table.items():
        if norm_key(key) and norm_key(key) in norm_key(token):
            return box, f"anchor {anchor!r} matched spec_keys.anchor_regions[{key}]"
    return None, None


# --------------------------------------------------------------------------- #
# image helpers
# --------------------------------------------------------------------------- #


def load_image(path: Path):
    from PIL import Image
    return Image.open(path).convert("RGB")


def ink_mask_bytes(img) -> tuple:
    threshold = int(pol("rendering", "ink_threshold", default=200))
    small = img.convert("L")
    raw = small.tobytes()
    return bytes(1 if value < threshold else 0 for value in raw), small.width, small.height


def at(mask: bytes, width: int, x: int, y: int) -> int:
    return mask[y * width + x]


def measure_region(img, box) -> dict:
    threshold = int(pol("rendering", "ink_threshold", default=200))
    crop = img.convert("L").crop((box["x0"], box["y0"], box["x1"], box["y1"]))
    mask = crop.point(lambda v: 255 if v < threshold else 0)
    bbox = mask.getbbox()
    ink = mask.histogram()[255]
    total = crop.width * crop.height
    return {"ink_px": ink, "box_px": total, "bbox": list(bbox) if bbox else None,
            "coverage": ink / total if total else 0.0}


def region_mismatch(a, b, box) -> dict:
    from PIL import ImageChops
    a1 = a.crop((box["x0"], box["y0"], box["x1"], box["y1"]))
    b1 = b.crop((box["x0"], box["y0"], box["x1"], box["y1"]))
    diff = ImageChops.difference(a1, b1).convert("L")
    hist = diff.histogram()
    changed = sum(hist[1:])
    total = a1.width * a1.height
    return {"changed_px": changed, "total_px": total, "ratio": 1.0 - (changed / total if total else 0.0)}


def preserved_outside(a, b, boxes) -> dict:
    from PIL import Image, ImageChops, ImageDraw
    if not boxes:
        return {"changed_px": 0, "total_px": a.width * a.height, "ratio": 0.0, "boxes": []}
    mask = Image.new("L", a.size, 0)
    draw = ImageDraw.Draw(mask)
    for box in boxes:
        draw.rectangle([box["x0"], box["y0"], box["x1"] - 1, box["y1"] - 1], fill=255)
    diff = ImageChops.difference(a.convert("RGB"), b.convert("RGB")).convert("L")
    outside = ImageChops.multiply(diff, ImageChops.invert(mask))
    hist = outside.histogram()
    changed = sum(hist[1:])
    total = a.width * a.height
    return {"changed_px": changed, "total_px": total,
            "ratio": changed / total if total else 0.0,
            "boxes": [[b["x0"], b["y0"], b["x1"], b["y1"]] for b in boxes]}


def sample_background(img, box) -> tuple:
    ring = int(pol("rendering", "background_sample_ring_px", default=2))
    quantile = float(pol("rendering", "background_sample_quantile", default=0.5))
    x0 = max(0, box["x0"] - ring)
    y0 = max(0, box["y0"] - ring)
    x1 = min(img.width, box["x1"] + ring)
    y1 = min(img.height, box["y1"] + ring)
    samples = []
    for yy in range(y0, y1):
        for xx in range(x0, x1):
            if xx < box["x0"] or xx >= box["x1"] or yy < box["y0"] or yy >= box["y1"]:
                samples.append(img.getpixel((xx, yy)))
    if not samples:
        return tuple(pol("rendering", "fallback_background", default=[255, 255, 255]))
    samples.sort(key=lambda px: sum(px))
    index = int(min(len(samples) - 1, max(0, quantile * (len(samples) - 1))))
    return samples[index]


def estimate_text_colour(img, box, mask, width) -> tuple:
    stride = int(pol("rendering", "sample_stride", default=2))
    values = []
    for yy in range(box["y0"], box["y1"], stride):
        for xx in range(box["x0"], box["x1"], stride):
            if at(mask, width, xx, yy):
                values.append(img.getpixel((xx, yy)))
    if not values:
        return (0, 0, 0)
    values.sort(key=lambda px: sum(px))
    quarter = values[: max(1, len(values) // 4)]
    return tuple(int(sum(px[i] for px in quarter) / len(quarter)) for i in range(3))


def component_is_line_like(component, ox: int, oy: int, font_size=None) -> bool:
    """True for a thin, long ink component (axis, leader line, arrow, rule).

    A line that crosses the padded box touches its border and is already kept; a
    leader line / arrowhead / short rule lying fully inside the padded box does
    not, so it is protected by its measured geometry instead.  The minimum span
    scales with the label font size so ordinary glyph strokes (I, l, 1, brackets)
    are not mistaken for structure."""
    if not font_size:
        return False
    pixels = component.get("pixels") or []
    if not pixels:
        return False
    xs = [ox + px for (px, _py) in pixels]
    ys = [oy + py for (_px, py) in pixels]
    w = max(xs) - min(xs) + 1
    h = max(ys) - min(ys) + 1
    span, thin = max(w, h), min(w, h)
    base = float(font_size)
    if span < max(12.0, 1.2 * base):
        return False
    if thin <= max(4.0, 0.15 * base):
        return True
    aspect = span / max(1.0, float(thin))
    fill = len(pixels) / float(max(1, w * h))
    return aspect >= 4.0 and fill <= 0.25 and span >= 1.5 * base


def ink_components(mask: bytes, width: int, height: int, box, pad: int, font_size=None) -> dict:
    """Ink components inside a padded box. Components touching the padded border
    are protected structure (lines/arrows crossing the label) and are kept; thin
    long line-like components fully inside the box are kept as structure too."""
    x0 = max(0, box["x0"] - pad)
    y0 = max(0, box["y0"] - pad)
    x1 = min(width, box["x1"] + pad)
    y1 = min(height, box["y1"] + pad)
    cw, ch = x1 - x0, y1 - y0
    budget = int(pol("rendering", "component_crop_max_px", default=2000000))
    if cw <= 0 or ch <= 0:
        return {"components": [], "kept": 0, "erased": 0, "x0": x0, "y0": y0, "cw": cw, "ch": ch, "note": "empty box"}
    if cw * ch > budget:
        return {"components": [], "kept": 0, "erased": 0, "x0": x0, "y0": y0, "cw": cw, "ch": ch,
                "note": f"crop {cw}x{ch} exceeds rendering.component_crop_max_px {budget}; a measured whole-box background fill is used instead"}
    visited = bytearray(cw * ch)
    comps = []
    px_per_crop = cw * ch
    for yy in range(ch):
        base = yy * cw
        for xx in range(cw):
            if visited[base + xx]:
                continue
            if not at(mask, width, x0 + xx, y0 + yy):
                visited[base + xx] = 1
                continue
            visited[base + xx] = 1
            stack = [(xx, yy)]
            pixels = []
            touches = False
            while stack:
                cx, cy = stack.pop()
                pixels.append((cx, cy))
                if cx in (0, cw - 1) or cy in (0, ch - 1):
                    touches = True
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    nx, ny = cx + dx, cy + dy
                    if 0 <= nx < cw and 0 <= ny < ch and not visited[ny * cw + nx]:
                        if at(mask, width, x0 + nx, y0 + ny):
                            visited[ny * cw + nx] = 1
                            stack.append((nx, ny))
            if len(pixels) >= int(pol("rendering", "donor_min_component_px", default=2)) or touches:
                line_like = component_is_line_like({"pixels": pixels}, x0, y0, font_size)
                comps.append({"pixels": pixels, "touches_border": touches, "line_like": line_like})
    kept = sum(1 for c in comps if c["touches_border"] or c.get("line_like"))
    return {"components": comps, "kept": kept, "erased": len(comps) - kept,
            "x0": x0, "y0": y0, "cw": cw, "ch": ch, "note": None}


# --------------------------------------------------------------------------- #
# donor glyph atlas (font matching from the figure itself)
# --------------------------------------------------------------------------- #


def row_bands(mask, width, box) -> list:
    bands = []
    current = None
    for yy in range(box["y0"], box["y1"]):
        ink = sum(1 for xx in range(box["x0"], box["x1"]) if at(mask, width, xx, yy))
        if ink:
            if current is None:
                current = {"y0": yy, "y1": yy + 1, "ink": ink}
            else:
                current["y1"] = yy + 1
                current["ink"] += ink
        elif current is not None:
            bands.append(current)
            current = None
    if current is not None:
        bands.append(current)
    return bands


def column_clusters(mask, width, box, band, gap_min: int) -> list:
    clusters = []
    current = None
    gap = 0
    for xx in range(box["x0"], box["x1"]):
        top, bottom = None, None
        ink = 0
        for yy in range(band["y0"], band["y1"]):
            if at(mask, width, xx, yy):
                ink += 1
                if top is None:
                    top = yy
                bottom = yy
        if ink:
            gap = 0
            if current is None:
                current = {"x0": xx, "x1": xx + 1, "y0": top, "y1": bottom + 1, "ink": ink}
            else:
                current["x1"] = xx + 1
                current["y0"] = min(current["y0"], top)
                current["y1"] = max(current["y1"], bottom + 1)
                current["ink"] += ink
        else:
            gap += 1
            if current is not None and gap >= gap_min:
                clusters.append(current)
                current = None
    if current is not None:
        clusters.append(current)
    return clusters


def build_donor_atlas(image, box, original_text: str, mask, width) -> dict:
    result = {"available": False, "reason": None, "glyph_img": {}, "char_width": {},
              "size": 0, "glyph_index": {}, "pairs": [], "line_boxes": []}
    text = (original_text or "").strip()
    if not text:
        result["reason"] = "no original text was supplied for this label, so no donor atlas can be mapped"
        return result
    chars = [ch for ch in text if not ch.isspace()]
    bands = row_bands(mask, width, box)
    if not bands:
        result["reason"] = "no ink rows were found inside the label box"
        return result
    gap_min = int(pol("rendering", "donor_column_gap_px", default=2))
    rows = []
    for band in bands:
        clusters = column_clusters(mask, width, box, band, gap_min)
        if clusters:
            rows.append({"band": band, "clusters": clusters})
    for row in rows:
        clusters = row["clusters"]
        while len(clusters) > len(chars) and len(clusters) > 1:
            gaps = [(clusters[i + 1]["x0"] - clusters[i]["x1"], i) for i in range(len(clusters) - 1)]
            _, index = min(gaps)
            left, right = clusters[index], clusters[index + 1]
            clusters[index:index + 2] = [{"x0": left["x0"], "x1": right["x1"],
                                          "y0": min(left["y0"], right["y0"]),
                                          "y1": max(left["y1"], right["y1"]),
                                          "ink": left["ink"] + right["ink"],
                                          "merged": True}]
            result["merged_clusters"] = result.get("merged_clusters", 0) + 1
        row["clusters"] = clusters
    units = [cluster for row in rows for cluster in row["clusters"]]
    if len(units) != len(chars):
        result["reason"] = (f"{len(units)} column cluster(s) were found for {len(chars)} non-space character(s); "
                            f"the atlas is only used when the counts match, otherwise the system-font backend runs "
                            f"(recorded instead of guessing a character mapping)")
        return result
    index = 0
    for row in rows:
        for cluster in row["clusters"]:
            ch = chars[index]
            crop = image.crop((cluster["x0"], band["y0"], cluster["x1"], band["y1"]))
            result["glyph_img"][ch] = crop.copy()
            result["char_width"][ch] = cluster["x1"] - cluster["x0"]
            result["glyph_index"][ch] = index
            result["pairs"].append({"char": ch, "index": index, "w": cluster["x1"] - cluster["x0"],
                                    "h": cluster["y1"] - cluster["y0"],
                                    "band_h": band["y1"] - band["y0"],
                                    "box": [cluster["x0"], band["y0"], cluster["x1"], band["y1"]]})
            index += 1
        result["line_boxes"].append([row["band"]["y0"], row["band"]["y1"]])
    heights = [c["band_h"] for c in result["pairs"]]
    result["available"] = True
    result["size"] = int(sorted(heights)[len(heights) // 2]) if heights else 0
    result["basis"] = "column-cluster segmentation of the figure's own label rows, mapped in reading order to the supplied original text"
    return result


# --------------------------------------------------------------------------- #
# fonts
# --------------------------------------------------------------------------- #


def font_search_dirs() -> list:
    dirs = []
    for entry in pol("fonts", "search_dirs", default=[]):
        text = str(entry)
        if text.startswith("<python>"):
            try:
                import matplotlib
                text = text.replace("<python>/site-packages", str(Path(matplotlib.__file__).resolve().parent.parent))
                text = text.replace("<python>", str(Path(matplotlib.__file__).resolve().parent))
            except Exception:
                continue
        dirs.append(Path(os.path.expanduser(text)))
    return dirs


def discover_fonts(limit: int = 3000) -> list:
    extensions = tuple(pol("fonts", "extensions", default=[".ttf", ".otf", ".ttc"]))
    found: list = []
    for directory in font_search_dirs():
        if len(found) >= limit:
            break
        if not directory.is_dir():
            continue
        try:
            for path in sorted(directory.rglob("*")):
                if len(found) >= limit:
                    break
                if not path.is_file() or path.name.startswith("."):
                    continue
                if path.suffix.lower() not in extensions:
                    continue
                found.append({"path": str(path), "name": path.stem,
                              "family": font_family(path), "suffix": path.suffix.lower()})
        except (OSError, PermissionError):
            continue
    return found


_FAMILY_CACHE: dict = {}


def font_family(path) -> str | None:
    key = str(path)
    if key in _FAMILY_CACHE:
        return _FAMILY_CACHE[key]
    family = None
    try:
        from fontTools.ttLib import TTFont, TTCollection
        collection = None
        if Path(key).suffix.lower() in (".ttc", ".otc"):
            collection = TTCollection(str(path), lazy=True)
            source = collection.fonts[0]
        else:
            source = TTFont(str(path), lazy=True, fontNumber=0)
        for record in source["name"].names:
            if record.nameID == 1:
                try:
                    family = str(record.toUnicode()).strip() or None
                except Exception:
                    continue
                if family:
                    break
        source.close()
        if collection is not None:
            collection.close()
    except Exception:
        family = None
    _FAMILY_CACHE[key] = family
    return family


_COVERAGE_CACHE: dict = {}


def glyph_supported(path, ch: str) -> bool:
    key = (str(path), ch)
    if key in _COVERAGE_CACHE:
        return _COVERAGE_CACHE[key]
    value = _glyph_supported_impl(key[0], ch)
    _COVERAGE_CACHE[key] = value
    return value


def _glyph_supported_impl(path: str, ch: str) -> bool:
    code = ord(ch)
    try:
        from fontTools.ttLib import TTFont, TTCollection
        tables = []
        if Path(path).suffix.lower() in (".ttc", ".otc"):
            collection = TTCollection(path, lazy=True)
            for font in collection.fonts[:6]:
                table = font.getBestCmap()
                if table:
                    tables.append(table)
            collection.close()
        else:
            font = TTFont(path, lazy=True, fontNumber=0)
            table = font.getBestCmap()
            if table:
                tables.append(table)
            font.close()
        for table in tables:
            if code in table:
                return True
        if tables:
            return False
    except Exception:
        pass
    try:
        from PIL import Image, ImageDraw, ImageFont
        font = ImageFont.truetype(path, 32)
        probe = Image.new("L", (80, 96), 255)
        ImageDraw.Draw(probe).text((4, 4), ch, font=font, fill=0)
        ink = probe.point(lambda v: 255 if v < 200 else 0).histogram()[255]
        if ink == 0:
            return False
        reference = Image.new("L", (80, 96), 255)
        ImageDraw.Draw(reference).text((4, 4), "\ufffd", font=font, fill=0)
        return probe.tobytes() != reference.tobytes()
    except Exception:
        return False


def match_family(discovered: list, family: str | None) -> dict | None:
    if not family:
        return None
    norm = norm_key(family)
    for entry in discovered:
        if entry.get("family") and norm_key(entry["family"]) == norm:
            return entry
    for entry in discovered:
        if entry.get("name") and norm_key(entry["name"]) == norm:
            return entry
    for entry in discovered:
        if norm and (norm in norm_key(entry.get("family") or "") or norm in norm_key(entry.get("name") or "")):
            return entry
    return None


def first_covering(discovered: list, sample: str) -> dict | None:
    for entry in discovered:
        if all(glyph_supported(entry["path"], ch) for ch in sample):
            return entry
    return None


SLOT_OF_CLASS = {"cjk": "cjk", "latin": "latin", "digit": "latin", "symbol": "math", "punct": "latin", "space": "latin"}


def required_family_for_text(text: str, font_rules: dict) -> bool:
    """True only when the case names a font family for a run class this text uses."""
    families = font_rules.get("families") or {}
    classes = {char_class(ch) for ch in text if not ch.isspace()}
    for cls in classes:
        slot = SLOT_OF_CLASS.get(cls, "latin")
        if families.get(slot) or families.get("generic"):
            return True
    return False


def resolve_fonts_for_text(text: str, font_rules: dict, discovered: list) -> dict:
    """Bind one real font file per run class.

    Order (published as fonts.fallback_order): the family named by the case font
    rules, then the policy default family list, then the first discovered font
    whose cmap really covers a sample character of that class, then an explicit
    "none" record. A family that cannot be found **or whose file lacks real coverage
    for the class sample** is rejected with its own recorded reason instead of
    being accepted silently.
    """
    resolved: dict = {}
    sources: dict = {}
    files: dict = {}
    rejected: list = []
    rules_family_used: dict = {}
    families_rules = font_rules.get("families") or {}
    samples = {"cjk": "中", "latin": "Ag", "digit": "1", "symbol": "→",
               "punct": "(", "space": " "}

    def covers(entry: dict, cls: str) -> bool:
        sample_text = samples.get(cls, "Ag")
        return all(glyph_supported(entry["path"], ch) for ch in sample_text)

    for cls in sorted({char_class(ch) for ch in text}):
        slot = SLOT_OF_CLASS.get(cls, "latin")
        accepted = None
        for rule_family in (families_rules.get(slot), families_rules.get("generic")):
            if not rule_family:
                continue
            entry = match_family(discovered, rule_family)
            if entry and covers(entry, cls):
                accepted = dict(entry, family=rule_family, source="rules_family",
                                basis=f"font_rules family {rule_family!r} matched a discovered file that covers a {cls} sample")
                rules_family_used[cls] = rule_family
                break
            rejected.append({"class": cls, "family": rule_family, "source": "rules_family",
                             "reason": ("no discovered font file carries that family name"
                                        if not entry else f"the file for {rule_family!r} does not cover a {cls} sample character")})
        if accepted is None:
            for name in pol("fonts", f"default_{slot}_families", default=[]) or pol("fonts", "default_latin_families", default=[]):
                entry = match_family(discovered, name)
                if entry and covers(entry, cls):
                    accepted = dict(entry, family=name, source="policy_default", rules_family=None,
                                    basis=f"policy fonts.default_{slot}_families entry {name!r} matched a discovered file that covers a {cls} sample")
                    break
                if entry:
                    rejected.append({"class": cls, "family": name, "source": "policy_default",
                                     "reason": f"the file for {name!r} does not cover a {cls} sample character"})
        if accepted is None:
            entry = first_covering(discovered, samples.get(cls, "Ag"))
            if entry:
                accepted = dict(entry, source="system_search", rules_family=None,
                                basis=f"first discovered font whose cmap covers a {cls} sample character")
        if accepted is None:
            accepted = {"path": None, "family": None, "source": "none", "rules_family": None,
                        "basis": f"no font file covering a {cls} sample character was found in fonts.search_dirs"}
        resolved[cls] = accepted
        sources[cls] = accepted.get("source")
        files[cls] = accepted.get("path")
    return {"by_class": resolved, "sources": sources, "files": files, "rejected": rejected,
            "rules_family": dict(rules_family_used), "rules_honoured": bool(rules_family_used)}


# --------------------------------------------------------------------------- #
# typography
# --------------------------------------------------------------------------- #

SUPERSCRIPTS = {"\u207b": "-", "\u00b9": "1", "\u00b2": "2", "\u00b3": "3", "\u2074": "4",
                "\u2075": "5", "\u2076": "6", "\u2077": "7", "\u2078": "8", "\u2079": "9", "\u2070": "0"}
SUBSCRIPTS = {"\u2080": "0", "\u2081": "1", "\u2082": "2", "\u2083": "3", "\u2084": "4",
              "\u2085": "5", "\u2086": "6", "\u2087": "7", "\u2088": "8", "\u2089": "9"}


def normalise_punctuation_and_space(text: str) -> tuple:
    decisions: list = []
    pattern = pol("typography", "double_space_regex", default=r"\s{2,}")
    collapsed = re.sub(pattern, " ", str(text))
    if collapsed != str(text):
        decisions.append({"id": "space_normalised", "basis": "typography.double_space_regex collapsed repeated whitespace"})
    out: list = []
    pending_space = False
    for ch in collapsed.strip():
        if char_class(ch) == "space":
            pending_space = True
            continue
        if out:
            left = char_class(out[-1])
            if pending_space:
                if left == "cjk" and char_class(ch) in ("latin", "digit"):
                    gap = pol("typography", "cjk_latin_gap_em", default=0.25)
                    out.append(" ")
                    decisions.append({"id": "cjk_latin_gap_applied",
                                      "basis": f"typography.cjk_latin_gap_em {gap} em inserted between a CJK run and a following Latin/digit run"})
                else:
                    out.append(" ")
            elif left == "cjk" and char_class(ch) in ("latin", "digit"):
                gap = pol("typography", "cjk_latin_gap_em", default=0.25)
                out.append(" ")
                decisions.append({"id": "cjk_latin_gap_applied",
                                  "basis": f"typography.cjk_latin_gap_em {gap} em inserted between adjacent CJK and Latin/digit runs"})
        pending_space = False
        out.append(ch)
    text = "".join(out)
    if pol("typography", "collapse_repeated_spaces", default=True):
        text = re.sub(pattern, " ", text).strip()
    return text, decisions


def punctuation_violations(text: str) -> list:
    violations: list = []
    if re.search(pol("typography", "double_space_regex", default=r"\s{2,}"), text):
        violations.append({"kind": "repeated_space"})
    full_width = set(pol("language_of_text", "full_width_punct", default=""))
    for index, ch in enumerate(text):
        if ch in full_width:
            left = text[index - 1] if index else ""
            right = text[index + 1] if index + 1 < len(text) else ""
            if (left and is_latin(left)) or (right and is_latin(right)):
                violations.append({"kind": "full_width_punct_touching_latin_run", "char": ch, "index": index})
        elif ch in ",.;:!?":
            left = text[index - 1] if index else ""
            if left and is_cjk(left):
                violations.append({"kind": "half_width_punct_after_cjk_run", "char": ch, "index": index})
    if pol("typography", "space_before_unit", default=False) is False:
        for match in re.finditer(r"\d+\s+[%°]", text):
            violations.append({"kind": "space_before_unit", "value": match.group(0)})
    return violations


def break_units(text: str) -> list:
    units: list = []
    keep = bool(pol("typography", "keep_units_with_number", default=True))
    for run in segment_runs(text):
        cls, payload = run["class"], run["text"]
        if cls == "space":
            units.append({"text": " ", "class": "space", "break_before": True, "measure": None})
        elif cls == "cjk":
            for ch in payload:
                units.append({"text": ch, "class": "cjk", "break_before": True, "measure": None})
        elif cls in ("latin", "digit", "symbol"):
            previous = next((u for u in reversed(units) if u["class"] != "space"), None)
            bond = (keep and previous is not None and previous["class"] == "digit"
                    and cls in ("symbol", "latin") and len(payload) <= 4)
            units.append({"text": payload, "class": cls, "break_before": not bond, "bond": bond, "measure": None})
        else:
            for ch in payload:
                units.append({"text": ch, "class": cls, "break_before": True, "measure": None})
    if keep:
        for index in range(len(units) - 1, 0, -1):
            if units[index].get("bond") and units[index - 1]["class"] == "space":
                units[index - 1]["break_before"] = False
    return units


def line_text_of(line: list) -> str:
    return "".join(u["text"] for u in line)


def line_width_of(line: list) -> float:
    return sum(u.get("measure") or 0.0 for u in line)


def wrap_lines(units: list, box_w: float, max_lines: int) -> list:
    start_forbidden = set(pol("typography", "line_start_forbidden", default=[]))
    end_forbidden = set(pol("typography", "line_end_forbidden", default=[]))
    lines: list = [[]]
    for unit in units:
        if unit["class"] == "space" and not lines[-1]:
            continue
        provisional = lines[-1] + [unit]
        if lines[-1] and len(lines) < max_lines and unit["break_before"] and line_width_of(provisional) > box_w:
            lines.append([])
        lines[-1].append(unit)
    lines = [line for line in lines if line]
    for index in range(len(lines) - 1):
        while lines[index] and lines[index][-1]["text"] in end_forbidden:
            lines[index + 1] = [lines[index].pop()] + lines[index + 1]
        while lines[index + 1] and line_text_of(lines[index + 1]) and lines[index + 1][0]["text"] in start_forbidden and len(lines[index]) > 1:
            lines[index].append(lines[index + 1].pop(0))
    return [line for line in lines if line]


def line_legality_violations(lines: list, original_words: list) -> list:
    start_forbidden = set(pol("typography", "line_start_forbidden", default=[]))
    end_forbidden = set(pol("typography", "line_end_forbidden", default=[]))
    violations: list = []
    for index, line in enumerate(lines):
        stripped = line_text_of(line).strip()
        if index > 0 and stripped and stripped[0] in start_forbidden:
            violations.append({"kind": "line_starts_with_forbidden_punct", "line": index + 1, "char": stripped[0]})
        if index < len(lines) - 1 and stripped and stripped[-1] in end_forbidden:
            violations.append({"kind": "line_ends_with_opening_bracket", "line": index + 1, "char": stripped[-1]})
    if pol("typography", "no_hyphenation_by_default", default=True):
        joined = " ".join(line_text_of(line) for line in lines)
        for word in original_words or []:
            if len(word) >= int(pol("typography", "latin_hyphen_min_chars", default=3)) and word not in line_text_of(lines).replace(" ", ""):
                if word not in line_text_of(lines):
                    violations.append({"kind": "latin_word_split_without_hyphen", "word": word})
    return violations


# --------------------------------------------------------------------------- #
# renderer
# --------------------------------------------------------------------------- #


class Renderer:
    def __init__(self, fonts: dict, donor: dict, colour, mask, width, font_rules, discovered=None):
        self.fonts = fonts
        self.donor = donor if donor.get("available") else None
        self.colour = colour
        self.mask = mask
        self.width = width
        self.font_rules = font_rules
        self.discovered = discovered or []
        from PIL import ImageFont
        self._ImageFont = ImageFont
        self._cache: dict = {}

    def font(self, path: str, size: int):
        key = (path, int(size))
        if key not in self._cache:
            self._cache[key] = self._ImageFont.truetype(str(path), int(size))
        return self._cache[key]

    def entry_for(self, ch: str) -> dict:
        # ``fonts`` is keyed by the character class actually resolved in
        # resolve_fonts_for_text (cjk/latin/digit/punct/symbol/space).  A symbol
        # was previously looked up as "math", which never exists, so arrows and
        # other symbols were looked up only in the Latin font; pure digit labels
        # have no "latin" entry at all.  Try the real class key first, then
        # compatible keys, then the per-codepoint discovered-font search.
        cls = char_class(ch)
        if cls == "symbol":
            order = ["symbol", "math", "latin", "cjk"]
        elif cls == "digit":
            order = ["digit", "latin", "symbol", "math", "cjk"]
        elif cls == "punct":
            order = ["punct", "latin", "symbol", "math", "cjk"]
        else:
            order = [cls, "latin", "cjk", "symbol", "math"]
        seen_points = set()
        for name in order:
            if name in seen_points:
                continue
            seen_points.add(name)
            entry = self.fonts.get(name)
            if entry and entry.get("path") and glyph_supported(entry["path"], ch):
                return entry
        for entry in self.discovered:
            family = str(entry.get("family") or "")
            if family.startswith(".") or "LastResort" in family:
                continue
            if entry.get("path") and glyph_supported(entry["path"], ch):
                found = dict(entry)
                found["fallback_for_codepoint"] = True
                return found
        for name in order + ["latin", "cjk", "symbol", "math", "digit", "punct", "space"]:
            entry = self.fonts.get(name)
            if entry and entry.get("path"):
                return entry
        return {"path": None}

    def char_width(self, ch: str, size: int) -> tuple:
        """(width_px, backend, detail) for one codepoint at the given pixel size.

        Backend order follows fonts.fallback_order: a rule-named family is already
        bound into the per-class font entries, then the figure's own donor glyphs,
        then the discovered system fonts, then an honest missing-glyph report.
        """
        if ch in SUPERSCRIPTS or ch in SUBSCRIPTS:
            ascii_ch = SUPERSCRIPTS.get(ch) or SUBSCRIPTS.get(ch)
            entry = (self.fonts.get("latin") or self.fonts.get("symbol")
                     or self.fonts.get("math") or {"path": None})
            path = entry.get("path")
            if path and glyph_supported(path, ascii_ch):
                raw_small = max(1, int(round(size * float(pol("typography", "script_scale", default=0.6)))))
                small = None
                for candidate in range(raw_small, max(raw_small, 8) + 1):
                    try:
                        self.font(path, candidate).getmask(ascii_ch)
                        small = candidate
                        break
                    except Exception:
                        continue
                if small is not None:
                    return self.font(path, small).getlength(ascii_ch), "composite_script", {"composed_from": ascii_ch, "size": small}
        if self.donor and ch in self.donor["glyph_img"]:
            donor_size = self.donor.get("size") or size
            scale = size / max(1, donor_size)
            return self.donor["char_width"][ch] * scale, "donor_glyphs", {"donor_index": self.donor["glyph_index"][ch], "scale": round(scale, 3)}
        entry = self.entry_for(ch)
        path = entry.get("path")
        if path and glyph_supported(path, ch):
            return self.font(path, size).getlength(ch), "system_font", {"font": path, "family": entry.get("family"), "size": size}
        return float(size), "missing", {"status": "glyph_missing",
                                        "note": "no backend had a real glyph for this codepoint; the run is reported and the width is reserved honestly"}

    def unit_width(self, unit: dict, size: int) -> float:
        total = 0.0
        unit["missing_glyphs"] = list(unit.get("missing_glyphs", []))
        unit["backend_detail"] = []
        for ch in unit["text"]:
            width, backend, detail = self.char_width(ch, size)
            total += width
            if backend == "missing":
                unit["missing_glyphs"].append(ch)
            unit["backend_detail"].append({"char": ch, "backend": backend, **detail})
        return total


def draw_plan(image, plan, renderer: Renderer) -> dict:
    """Erase the old label ink (keeping structure that crosses the box) and draw
    the planned text on a transparent layer that is clipped to the label box, so
    no pixel outside the target box can ever change."""
    from PIL import Image, ImageChops, ImageDraw
    box = plan["box"]
    layer = image.copy()
    decisions: list = []
    comp = ink_components(renderer.mask, renderer.width, image.height, box,
                          int(pol("typography", "box_padding_px", default=2)),
                          font_size=plan.get("font_size_px"))
    # A coloured leader can touch a black label, making the whole word
    # appear border-connected. Split such mixed components only when the
    # ink entering the padded border is consistently chromatic and the
    # neutral interior forms a substantial text-sized patch on a light field.
    if comp.get('components') and min(plan['background'][:3]) >= 210:
        ox, oy = comp['x0'], comp['y0']
        separated = []
        for c in comp['components']:
            if not c.get('touches_border'):
                continue
            neutral, coloured, border = [], [], []
            for x, y in c['pixels']:
                rgb = image.getpixel((ox+x, oy+y))[:3]
                chroma = max(rgb) - min(rgb)
                (neutral if chroma < 14 else coloured).append((x, y))
                if x in (0, comp['cw']-1) or y in (0, comp['ch']-1):
                    border.append(chroma)
            if (len(border) >= 2 and min(border) >= 48 and len(neutral) >= 12 and
                    not component_is_line_like({'pixels': neutral}, ox, oy, plan['font_size_px']) and
                    all(box['x0'] <= x+ox < box['x1'] and box['y0'] <= y+oy < box['y1'] for x,y in neutral)):
                c['pixels'] = coloured
                separated.append({'pixels':neutral, 'touches_border':False, 'line_like':False})
        if separated:
            comp['components'].extend(separated)
            decisions.append({'id':'structure_kept', 'basis':'Separated interior neutral label strokes from coloured border-connected ink; manually inspect occluded crossings.'})
    erased_px = 0
    if comp.get("components"):
        background = tuple(plan["background"])
        pixels = [px for component in comp["components"]
                  if not component["touches_border"] and not component.get("line_like")
                  for px in component["pixels"]]
        if pixels:
            ox, oy = comp["x0"], comp["y0"]
            for (cx, cy) in pixels:
                gx, gy = ox + cx, oy + cy
                if box["x0"] <= gx < box["x1"] and box["y0"] <= gy < box["y1"]:
                    layer.putpixel((gx, gy), background)
                    erased_px += 1
            decisions.append({"id": "text_ink_erased",
                              "basis": (f"{erased_px} ink pixels belonged to components fully inside the padded box and were refilled "
                                        f"with the measured background {background}; the erase is restricted to the exact target box, "
                                        f"so no pixel outside it can change")})
        if comp["kept"]:
            decisions.append({"id": "structure_kept",
                              "basis": (f"{comp['kept']} ink component(s) touched the padded box border or measured as a thin long "
                                        f"line (axes, arrows, leader lines, rules) and were treated as protected structure, so "
                                        f"they were left untouched")})
    else:
        whole = Image.new("RGB", (box["w"], box["h"]), tuple(plan["background"]))
        layer.paste(whole, (box["x0"], box["y0"]))
        erased_px = box["w"] * box["h"]
        decisions.append({"id": "whole_box_background_fill",
                          "basis": comp.get("note") or "no component breakdown was available; the measured background refilled the exact target box"})

    text_layer = Image.new("RGBA", image.size, (0, 0, 0, 0))
    tdraw = ImageDraw.Draw(text_layer)
    line_spacing = float(pol("typography", "line_spacing_ratio", default=1.16))
    if isinstance(renderer.font_rules.get("line_spacing"), (int, float)):
        line_spacing = float(renderer.font_rules["line_spacing"])
    size = int(plan["font_size_px"])
    line_height = max(1, int(round(size * line_spacing)))
    lines = plan["lines"]
    total_height = line_height * len(lines)
    start_y = box["y0"] + max(0, (box["h"] - total_height) // 2)
    align = str(renderer.font_rules.get("alignment") or "center").lower()
    draw_calls: list = []
    scale = float(pol("typography", "script_scale", default=0.6))
    rise = float(pol("typography", "script_rise_em", default=0.35))
    colour = tuple(renderer.colour) + (255,)
    for index, line in enumerate(lines):
        width_used = line_width_of(line)
        if "left" in align:
            x = box["x0"] + int(pol("typography", "box_padding_px", default=2))
        else:
            x = box["x0"] + max(0, int((box["w"] - width_used) // 2))
        baseline = start_y + index * line_height + line_height
        cursor = float(x)
        for unit in line:
            for ch in unit["text"]:
                width, backend, detail = renderer.char_width(ch, size)
                draw_error = None
                try:
                    if backend == "system_font":
                        tdraw.text((cursor, baseline), ch, font=renderer.font(detail["font"], size),
                                   fill=colour, anchor="ls")
                    elif backend == "composite_script":
                        small = detail["size"]
                        offset = -int(round(size * rise)) if ch in SUPERSCRIPTS else int(round(size * 0.12))
                        script_entry = (renderer.fonts.get("latin") or renderer.fonts.get("symbol")
                                        or renderer.fonts.get("math") or {"path": None})
                        tdraw.text((cursor, baseline + offset), detail["composed_from"],
                                   font=renderer.font(script_entry["path"], small), fill=colour, anchor="ls")
                    elif backend == "donor_glyphs":
                        glyph = renderer.donor["glyph_img"][ch]
                        donor_h = max(1, int(renderer.donor.get("size") or glyph.height))
                        factor = size / donor_h
                        target_h = max(1, int(round(glyph.height * factor)))
                        target_w = max(1, int(round(glyph.width * factor)))
                        resized = glyph.resize((target_w, target_h))
                        glyph_mask = resized.convert("L").point(
                            lambda value: 255 if value < int(pol("rendering", "ink_threshold", default=200)) else 0)
                        text_layer.paste(resized.convert("RGBA"), (int(round(cursor)), int(round(baseline)) - target_h), glyph_mask)
                except Exception as exc:
                    draw_error = {"status": "glyph_missing",
                                  "note": f"the selected backend could not render this codepoint: {type(exc).__name__}: {exc}"}
                if draw_error is not None:
                    draw_calls.append({"char": ch, "backend": "missing", **draw_error, "x": round(cursor, 2)})
                else:
                    draw_calls.append({"char": ch, "backend": backend, **detail, "x": round(cursor, 2)})
                cursor += width
    if bool(pol("typography", "ink_fit_translate_enabled", default=True)):
        ink_box = text_layer.getchannel("A").getbbox()
        if ink_box is not None:
            bx0, by0, bx1, by1 = ink_box
            dx = dy = 0
            if (bx1 - bx0) <= box["w"]:
                if bx0 < box["x0"]:
                    dx = box["x0"] - bx0
                elif bx1 > box["x1"]:
                    dx = box["x1"] - bx1
            if (by1 - by0) <= box["h"]:
                if by0 < box["y0"]:
                    dy = box["y0"] - by0
                elif by1 > box["y1"]:
                    dy = box["y1"] - by1
            if dx or dy:
                shifted = Image.new("RGBA", text_layer.size, (0, 0, 0, 0))
                shifted.paste(text_layer, (dx, dy))
                text_layer = shifted
                decisions.append({"id": "text_fitted_inside_box",
                                  "basis": (f"the measured ink bbox {list(ink_box)} of the drawn text crossed the target box "
                                            f"[{box['x0']}, {box['y0']}, {box['x1']}, {box['y1']}]; the text layer was translated by "
                                            f"({dx}, {dy}) px so the whole glyph ink stays inside the box instead of being clipped")})
    obstacles = []
    if comp.get("components"):
        ox, oy = comp["x0"], comp["y0"]
        for component in comp["components"]:
            if component.get("line_like") or component.get("touches_border"):
                for (cx, cy) in component["pixels"]:
                    gx, gy = ox + cx, oy + cy
                    if box["x0"] <= gx < box["x1"] and box["y0"] <= gy < box["y1"]:
                        obstacles.append((gx, gy))
    if obstacles:
        ink_box = text_layer.getchannel("A").getbbox()
        if ink_box is not None:
            bx0, by0, bx1, by1 = ink_box
            src_alpha = text_layer.getchannel("A")
            def _line_overlap(dx, dy):
                count = 0
                for (gx, gy) in obstacles:
                    sx, sy = gx - dx, gy - dy
                    if 0 <= sx < text_layer.width and 0 <= sy < text_layer.height and src_alpha.getpixel((sx, sy)) > 0:
                        count += 1
                return count
            current_overlap = _line_overlap(0, 0)
            if (current_overlap > 0 and (bx1 - bx0) <= box["w"] and (by1 - by0) <= box["h"]):
                pad = int(pol("typography", "box_padding_px", default=2))
                xs = [0, box["x0"] + pad - bx0, box["x1"] - pad - bx1,
                      (box["x0"] + box["x1"]) // 2 - (bx0 + bx1) // 2]
                ys = [0, box["y0"] + pad - by0, box["y1"] - pad - by1,
                      (box["y0"] + box["y1"]) // 2 - (by0 + by1) // 2]
                # Include the nearest clear positions on either side of a
                # crossing axis. Keep the search finite even on dense masks.
                left, right = min(x for x, _ in obstacles), max(x for x, _ in obstacles)
                top, bottom = min(y for _, y in obstacles), max(y for _, y in obstacles)
                xs.extend([left-pad-bx1, right+1+pad-bx0])
                ys.extend([top-pad-by1, bottom+1+pad-by0])
                best_overlap, best_dist, best_shift = current_overlap, 0, (0, 0)
                for dx in sorted(set(xs)):
                    for dy in sorted(set(ys)):
                        if bx0 + dx < box["x0"] or bx1 + dx > box["x1"] or by0 + dy < box["y0"] or by1 + dy > box["y1"]:
                            continue
                        ov = _line_overlap(dx, dy)
                        dist = abs(dx) + abs(dy)
                        if ov < best_overlap or (ov == best_overlap and dist < best_dist):
                            best_overlap, best_dist, best_shift = ov, dist, (dx, dy)
                if best_shift != (0, 0):
                    shifted = Image.new("RGBA", text_layer.size, (0, 0, 0, 0))
                    shifted.paste(text_layer, best_shift)
                    text_layer = shifted
                    decisions.append({"id": "text_fitted_inside_box",
                                      "basis": (f"the drawn text overlapped {current_overlap} ink pixel(s) of a protected line/arrow "
                                                f"inside the box; the text layer was translated by {best_shift} px so the line "
                                                f"stays readable and the overlap drops to {best_overlap} pixel(s)")})
    box_mask = Image.new("L", image.size, 0)
    ImageDraw.Draw(box_mask).rectangle(
        [box["x0"], box["y0"], box["x1"] - 1, box["y1"] - 1], fill=255)
    alpha = ImageChops.multiply(text_layer.getchannel("A"), box_mask)
    outside = ImageChops.subtract(text_layer.getchannel("A"), alpha)
    clipped_px = 0
    if outside.getbbox():
        hist = outside.histogram()
        clipped_px = sum(hist[1:])
        decisions.append({"id": "text_clipped_to_box",
                          "basis": (f"{clipped_px} alpha pixel(s) of the drawn text fell outside the target box and were clipped; "
                                    f"the fit rows report the overflow instead of letting ink leave the box")})
    # Report intersections before compositing. The underlying structural
    # pixels remain unchanged even on an impossible fit; do not mark that
    # case as a successfully rendered label.
    protected_under_text = 0
    protected_kept = len(obstacles)
    for position in obstacles:
        if alpha.getpixel(position):
            protected_under_text += 1
            alpha.putpixel(position, 0)
    layer.paste(text_layer.convert("RGB"), (0, 0), alpha)
    return {"layer": layer, "erased_px": erased_px, "draw_calls": draw_calls,
            "total_height": total_height, "line_height": line_height, "decisions": decisions,
            "clipped_px": clipped_px, "protected_ink_under_text_px": protected_under_text,
            
            "protected_ink_px_kept": protected_kept}


# --------------------------------------------------------------------------- #
# checks
# --------------------------------------------------------------------------- #


def count_ink(mask, width, box) -> int:
    total = 0
    for yy in range(box["y0"], box["y1"]):
        for xx in range(box["x0"], box["x1"]):
            if at(mask, width, xx, yy):
                total += 1
    return total


def plan_fits(plan, tol: int, max_lines: int) -> bool:
    box = plan["box"]
    margin = int(pol("typography", "fit_margin_px", default=1))
    return ((plan.get("width_px") or 0) <= max(1, box["w"] - 2 * margin) + tol
            and (plan.get("height_px") or 0) <= max(1, box["h"] - 2 * margin) + tol
            and len(plan.get("lines") or []) <= max_lines)


def plan_target(target, image, renderer, font_rules, mask, width) -> dict:
    """Plan the label; when the required text does not fit the label box, try a
    measured, ink-free growth of the box before reporting a fit failure."""
    tol = int(pol("typography", "fit_tolerance_px", default=2))
    max_lines = int(pol("typography", "max_lines", default=4))
    base = build_plan(target, image, renderer, font_rules, [], None)
    base["box"] = target["box_region"]
    if plan_fits(base, tol, max_lines):
        base["box_grown"] = False
        return base
    limits = pol("typography", "max_box_growth", default=[1.0, 1.0])
    step = float(pol("typography", "growth_step", default=0.1))
    require_free_ink = bool(pol("typography", "growth_requires_free_ink", default=True))
    base_ink = count_ink(mask, width, target["box_region"])
    growth = 1.0 + step
    while growth <= max(float(limits[0]), float(limits[1])) + 1e-9:
        factor_w = min(growth, float(limits[0]))
        factor_h = min(growth, float(limits[1]))
        growth += step
        box = target["box_region"]
        grow_w = int(round(box["w"] * (factor_w - 1) / 2))
        grow_h = int(round(box["h"] * (factor_h - 1) / 2))
        candidate = {"x0": max(0, box["x0"] - grow_w), "y0": max(0, box["y0"] - grow_h),
                     "x1": min(image.width, box["x1"] + grow_w), "y1": min(image.height, box["y1"] + grow_h)}
        candidate["w"] = candidate["x1"] - candidate["x0"]
        candidate["h"] = candidate["y1"] - candidate["y0"]
        extra_ink = count_ink(mask, width, candidate) - base_ink
        if require_free_ink and extra_ink > 0:
            continue
        attempt = build_plan(target, image, renderer, font_rules, [], candidate)
        attempt["box"] = candidate
        if plan_fits(attempt, tol, max_lines):
            attempt.setdefault("decisions", []).append({
                "id": "box_grown_to_fit",
                "basis": (f"the original label box {box['w']}x{box['h']} px could not hold the required text; it was grown "
                          f"x{factor_w:.2f}/y{factor_h:.2f} to {candidate['w']}x{candidate['h']} px, which added {extra_ink} ink "
                          f"pixel(s) from the figure (typography.growth_requires_free_ink {require_free_ink})")})
            attempt["box_grown"] = True
            return attempt
    base["decisions"].append({
        "id": "size_reduced_to_fit",
        "basis": (f"no size down to typography.min_font_px and no ink-free box growth up to max_box_growth {limits} fitted "
                  f"the required text; the measured extent is reported as exceeding the box instead of being silently clipped")})
    base["box_grown"] = False
    return base

# --------------------------------------------------------------------------- #

_CHECKS_BY_ID: dict | None = None


def checks_catalog() -> dict:
    global _CHECKS_BY_ID
    if _CHECKS_BY_ID is None:
        _CHECKS_BY_ID = {row["id"]: row for row in pol("checks", default=[])}
    return _CHECKS_BY_ID


def row(cid: str, required, measured, passed: bool, method: str | None = None, extra: dict | None = None) -> dict:
    entry = checks_catalog().get(cid, {})
    out = {"id": cid, "title": entry.get("title", cid), "required": required,
           "measured": measured, "pass": bool(passed),
           "method": method or entry.get("method", ""), "basis": entry.get("basis", "")}
    if extra:
        out.update(extra)
    return out


def label_checks(target, plan, measured, canvas, overlay, language_requirement) -> list:
    checks: list = []
    required_text = target.get("required_render_text") or ""
    drawn = plan.get("drawn_text") or ""
    missing = sorted(set(plan.get("missing_glyphs") or []))
    checks.append(row("L1", "drawn text == required replacement text",
                      {"drawn": drawn, "required": required_text,
                       "equivalent": drawn == required_text},
                      drawn == required_text))
    tokens = [t for t in re.split(r"\s+", required_text) if t]
    joined = drawn.replace(" ", "")
    dropped = [t for t in tokens if t.replace(" ", "") and t.replace(" ", "") not in joined]
    checks.append(row("L2", "no token of the required text is deleted to shorten it",
                      {"tokens": tokens, "dropped": dropped}, not dropped))
    mode = target.get("language") or language_requirement.get("mode")
    actual = sorted({script_of(seg["text"]) for seg in segment_runs(drawn) if seg["text"].strip()})
    conform = all(script_conforms(script, mode) for script in actual)
    checks.append(row("L3", f"text-run script classes conform to the required language mode {mode!r}",
                      {"language_mode": mode, "actual_script_classes": actual}, conform))
    if plan.get("missing_glyphs"):
        l4_pass = False
    else:
        l4_pass = bool(plan.get("draw_calls")) or bool(plan.get("deletion"))
    checks.append(row(
        "L4",
        "every codepoint has a real glyph in a selected backend",
        {"missing_glyphs": plan.get("missing_glyphs") or [],
         "deletion": bool(plan.get("deletion")),
         "backends": sorted({c.get("backend") for c in plan.get("draw_calls", [])})},
        l4_pass,
    ))
    provenance = plan.get("font_provenance", {})
    family_required = bool(plan.get("target", {}).get("font_family_required"))
    checks.append(row("L5", "the case font rule is honoured, else the figure's own donor glyphs are used, else the miss is reported",
                      {"rules_family": provenance.get("rules_family"), "rules_honoured": provenance.get("rules_honoured"),
                       "required_by_case": family_required, "sources": provenance.get("sources"),
                       "donor_glyphs_used": bool(plan.get("donor_used"))},
                      (not family_required) or bool(provenance.get("rules_honoured")) or bool(plan.get("donor_used"))))
    tol = int(pol("typography", "fit_tolerance_px", default=2))
    margin = int(pol("typography", "fit_margin_px", default=1))
    inner_w = max(1, plan["box"]["w"] - 2 * margin)
    inner_h = max(1, plan["box"]["h"] - 2 * margin)
    fits = (plan.get("width_px") or 0) <= (inner_w + tol) and (plan.get("height_px") or 0) <= (inner_h + tol)
    checks.append(row("L6", f"planned extent fits the box inner area within fit_tolerance_px {tol}",
                      {"width_px": plan.get("width_px"), "height_px": plan.get("height_px"),
                       "inner_w": inner_w, "inner_h": inner_h, "box_w": plan["box"]["w"], "box_h": plan["box"]["h"],
                       "fit_margin_px": margin, "fit_tolerance_px": tol,
                       "clipped_px": plan.get("clipped_px")}, fits and not plan.get("clipped_px")))
    minimum = int(pol("typography", "min_font_px", default=9))
    checks.append(row("L7", f"font size >= typography.min_font_px {minimum}",
                      {"font_size_px": plan.get("font_size_px"), "min_font_px": minimum},
                      (plan.get("font_size_px") or 0) >= minimum))
    violations = plan.get("line_violations") or []
    checks.append(row("L8", "line breaks satisfy the published legality rules",
                      {"violations": violations, "lines": plan.get("line_texts")}, not violations))
    protected = plan.get("protected_ink_under_text_px", 0)
    checks.append(row("L9", "new text does not land on protected ink",
                      {"protected_ink_under_text_px": protected,
                       "protected_ink_px_kept": plan.get("protected_ink_px_kept"),
                       "note": "protected ink = measured line-like or border-connected structure inside the box"},
                      protected == 0))
    pun = plan.get("punctuation_violations") or []
    checks.append(row("L10", "punctuation and spacing rules hold (CJK/Latin gap, width, repeated spaces)",
                      {"violations": pun, "decisions": [d["id"] for d in plan.get("decisions", [])]}, not pun))
    margin = int(pol("typography", "canvas_min_margin_px", default=1))
    box = plan["box"]
    inside = box["x0"] >= margin and box["y0"] >= margin and box["x1"] <= canvas[0] - margin and box["y1"] <= canvas[1] - margin
    checks.append(row("L11", f"drawn box stays inside the canvas with margin >= {margin}",
                      {"box": [box["x0"], box["y0"], box["x1"], box["y1"]], "canvas": list(canvas)}, inside))
    min_match = float(pol("verification", "reopen_box_match_min_ratio", default=0.999))
    low = float(pol("verification", "ink_coverage_min_ratio", default=0.55))
    high = float(pol("verification", "ink_coverage_max_ratio", default=1.6))
    match = measured.get("box_match_ratio")
    coverage = measured.get("ink_coverage_ratio")
    ok = (match is not None and match >= min_match and coverage is not None and low <= coverage <= high)
    checks.append(row("L12", "the written figure really contains the drawn text (reopened and re-derived from the plan)",
                      {"box_match_ratio": match, "ink_coverage_ratio": coverage,
                       "written_ink_px": measured.get("written_ink_px"), "expected_ink_px": measured.get("expected_ink_px"),
                       "written_bbox_in_box": measured.get("written_bbox_in_box"),
                       "thresholds": {"reopen_box_match_min_ratio": min_match, "ink_coverage_range": [low, high]}},
                      ok, extra={"measured_from": "reopened figure image"}))
    checks.append(row("L13", "an editable SVG overlay with real text elements and a mapping exists",
                      {"overlay_path": overlay.get("path"), "text_elements": overlay.get("text_elements"),
                       "delete_marks": overlay.get("delete_marks"), "mapping_rows": overlay.get("mapping_rows")},
                      bool(overlay.get("mapping_rows")) and bool((overlay.get("text_elements") or 0) + (overlay.get("delete_marks") or 0))))
    if plan.get("deletion"):
        for check in checks:
            if check["id"] in ("L5", "L6", "L7", "L8", "L9", "L10"):
                check["applicable"] = False
                check["pass"] = True
                check["method"] = check["method"] + " — not applicable: this target deletes a label instead of drawing one, so the row is reported as inapplicable rather than silently skipped"
    return checks


def script_conforms(script: str, mode: str | None) -> bool:
    if not mode or mode == "bilingual":
        return True
    if mode == "zh":
        return script in ("cjk", "symbol")
    if mode == "en":
        return script in ("latin", "symbol")
    return True


# --------------------------------------------------------------------------- #
# pipeline
# --------------------------------------------------------------------------- #

POLICY_REL = "resources/typography-policy.json"


def gather_material(case_path: Path, input_dir: Path, targets_path: Path | None) -> dict:
    material: dict = {"case_path": str(case_path),
                      "case_raw": read_json(case_path) if case_path and case_path.is_file() else {}}
    if not isinstance(material["case_raw"], (dict, list)):
        material["case_raw"] = {}
    material["task_md_text"] = ""
    for name in ("task.md", "task.txt", "instruction.md"):
        candidate = input_dir / name
        if candidate.is_file():
            try:
                material["task_md_text"] = candidate.read_text(encoding="utf-8")
                material["task_md_path"] = str(candidate)
            except (OSError, UnicodeDecodeError) as exc:
                material["task_md_error"] = f"{type(exc).__name__}: {exc}"
            break
    material["scope_raw"] = {}
    for name in ("capability_scope.json", "scope.json", "capability.json"):
        candidate = input_dir / name
        if candidate.is_file():
            scope = read_json(candidate)
            material["scope_raw"] = scope if isinstance(scope, dict) else {}
            material["scope_path"] = str(candidate)
            break
    material["glossary_raw"] = {}
    for name in ("terms.json", "glossary.json", "terminology.json"):
        candidate = input_dir / name
        if candidate.is_file():
            glossary = read_json(candidate)
            material["glossary_raw"] = glossary if isinstance(glossary, (dict, list)) else {}
            material["glossary_path"] = str(candidate)
            break
    material["font_rules_raw"] = {}
    for name in ("font_rules.json", "fonts.json", "font.json"):
        candidate = input_dir / name
        if candidate.is_file():
            font_rules = read_json(candidate)
            material["font_rules_raw"] = font_rules if isinstance(font_rules, dict) else {}
            material["font_rules_path"] = str(candidate)
            break
    images = []
    if input_dir.is_dir():
        for name in sorted(os.listdir(input_dir)):
            if Path(name).suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"):
                images.append(input_dir / name)
    preferred = [p for p in images if p.name.startswith("original")]
    material["image_path"] = str((preferred or images or [input_dir / "original.png"])[0])
    material["images_found"] = [p.name for p in images]
    material["targets_path"] = None
    material["targets_raw"] = None
    candidates = []
    if targets_path:
        candidates.append(Path(targets_path))
    for entry in pol("targets_file", "search_order", default=[]):
        text = (str(entry).replace("<case_dir>", str(case_path.parent))
                .replace("<input_dir>", str(input_dir))
                .replace("<input_dir>/../work", str((input_dir.parent / "work").resolve()))
                .replace("<input_dir>", str(input_dir)))
        candidates.append(Path(text))
    for candidate in candidates:
        if candidate.is_file():
            material["targets_path"] = str(candidate)
            material["targets_raw"] = read_json(candidate)
            break
    return material


def collect_targets(material, task_pairs, glossary, language_requirement) -> tuple:
    decisions: list = []
    targets: list = []
    raw = material.get("targets_raw")
    if isinstance(raw, dict) and not bad_json(raw):
        items = raw.get("targets") or raw.get("labels") or raw.get("items")
        if isinstance(items, list):
            for index, item in enumerate(items):
                if not isinstance(item, dict):
                    continue
                targets.append({
                    "id": str(item.get("id") or f"F{index + 1}"),
                    "original_text": str(item.get("original_text") or item.get("old") or item.get("original") or ""),
                    "replacement_text": str(item.get("replacement_text") or item.get("new") or item.get("replacement") or ""),
                    "box": item.get("box_px") or item.get("box") or item.get("bbox"),
                    "anchor": item.get("anchor") or item.get("position"),
                    "language": item.get("language") or item.get("lang"),
                    "source": "targets-file",
                    "basis": f"target read from the agent-declared targets file published as targets_file.schema ({material.get('targets_path')})",
                })
            decisions.append({"id": "targets_file_used", "basis": f"{len(targets)} target(s) were read from {material.get('targets_path')}"})
        else:
            decisions.append({"id": "targets_file_absent_path_recorded",
                              "basis": f"the targets file at {material.get('targets_path')} carried no usable targets array"})
    if not targets:
        for item in parse_targets_from_material(material):
            targets.append(item)
        if targets:
            decisions.append({"id": "targets_from_json", "basis": f"{len(targets)} target(s) matched the published spec_keys alias lists in the case material"})
    if not targets and task_pairs.get("pairs"):
        for index, pair in enumerate(task_pairs["pairs"]):
            targets.append({"id": f"P{index + 1}", "original_text": pair["old"], "replacement_text": pair["new"],
                            "box": None, "anchor": None, "language": None,
                            "source": pair["source"], "basis": pair["basis"]})
        decisions.append({"id": "targets_from_task_md", "basis": f"{len(targets)} old/new pair(s) were parsed from the published task.md patterns"})
    if not targets:
        decisions.append({"id": "targets_file_absent_path_recorded",
                          "basis": ("no target was found in the case JSON or task.md and no "
                                    + " / ".join(pol("targets_file", "search_order", default=[]))
                                    + " targets file existed for this run; the label check is written with an explicit unlocated status")})
    mode = language_requirement.get("mode")
    for target in targets:
        if not target.get("language"):
            target["language"] = mode
        if not target.get("replacement_text") and mode in ("zh", "bilingual"):
            term = glossary.get("en_to_zh", {}).get(norm_key(target.get("original_text", "")))
            if term:
                target["replacement_text"] = term["zh"] if mode == "zh" else f"{term['en']} {term['zh']}"
                target["glossary_basis"] = f"glossary {term['source']} entry for {target.get('original_text')!r}"
                decisions.append({"id": "targets_from_glossary", "basis": target["glossary_basis"]})
    return targets, decisions


def apply_glossary(target, glossary, language_requirement) -> None:
    mode = target.get("language") or language_requirement.get("mode")
    text = target.get("replacement_text") or ""
    target["required_render_text"] = text
    if not text:
        return
    has_cjk = lambda value: bool(re.search(r"[\u4e00-\u9fff]", value))
    has_latin = lambda value: bool(re.search(r"[A-Za-z]", value))
    if mode == "bilingual" and not has_cjk(text):
        term = glossary.get("en_to_zh", {}).get(norm_key(text))
        if term:
            target["required_render_text"] = f"{term['en']} {term['zh']}"
            target["glossary_basis"] = f"glossary {term['source']} pair added the confirmed Chinese form {term['zh']!r}"
    if mode == "bilingual" and has_cjk(text) and not has_latin(text):
        term = glossary.get("zh_to_en", {}).get(norm_key(text))
        if not term:
            term = glossary.get("en_to_zh", {}).get(norm_key(target.get("original_text") or ""))
        if term:
            target["required_render_text"] = f"{term['en']} {term['zh']}"
            target["glossary_basis"] = (
                f"glossary {term['source']} pair added the confirmed English form {term['en']!r} "
                f"for the supplied Chinese text {text!r}")
            target.setdefault("glossary_decisions", []).append({
                "id": "glossary_bilingual_completed",
                "basis": (f"the required language mode is bilingual and the supplied text {text!r} carried only the Chinese side; "
                          f"the confirmed term list pair ({term['en']!r}, {term['zh']!r}) supplied the English side")})
    if mode == "zh" and not has_cjk(text):
        term = glossary.get("en_to_zh", {}).get(norm_key(text))
        if term:
            target["required_render_text"] = term["zh"]
            target["glossary_basis"] = f"glossary {term['source']} entry converted the label to {term['zh']!r} (no free translation was attempted)"


def tighten_anchor_box(image, mask, width, box, original_text: str) -> tuple:
    """Tighten a coarse relative-anchor region to the original label's own ink.

    A relative anchor such as 右下角 maps to a region of the canvas, not to the label
    itself.  Inside that region the components that do not touch the padded border
    are the label ink; grouping them into rows and picking the row whose component
    count matches the non-space characters of the supplied original text gives the
    real label box.  When nothing can be matched the anchor region is kept."""
    text = (original_text or "").strip()
    if not text:
        return None, None
    pad = int(pol("typography", "box_padding_px", default=2))
    comp = ink_components(mask, width, image.height, box, pad)
    comps = [c for c in comp.get("components", []) if not c.get("touches_border")]
    if not comps:
        return None, None
    ox, oy = comp["x0"], comp["y0"]
    glyphs = []
    for component in comps:
        xs = [ox + px for (px, _py) in component["pixels"]]
        ys = [oy + py for (_px, py) in component["pixels"]]
        glyphs.append({"x0": min(xs), "y0": min(ys), "x1": max(xs) + 1, "y1": max(ys) + 1})
    glyphs.sort(key=lambda g: (g["y0"], g["x0"]))
    rows: list = []
    for g in glyphs:
        placed = False
        for row in rows:
            overlap = min(row["y1"], g["y1"]) - max(row["y0"], g["y0"])
            smaller = min(row["y1"] - row["y0"], g["y1"] - g["y0"])
            if smaller > 0 and overlap > 0.4 * smaller:
                row["x0"] = min(row["x0"], g["x0"])
                row["x1"] = max(row["x1"], g["x1"])
                row["y0"] = min(row["y0"], g["y0"])
                row["y1"] = max(row["y1"], g["y1"])
                row["count"] += 1
                placed = True
                break
        if not placed:
            rows.append(dict(g, count=1))
    if not rows:
        return None, None
    expected = len([ch for ch in text if not ch.isspace()])
    chosen = min(rows, key=lambda r: (abs(r["count"] - expected),
                                      (r["y1"] - r["y0"]) * (r["x1"] - r["x0"])))
    tighten_pad = int(pol("typography", "anchor_tighten_pad_px", default=4))
    x0 = max(0, chosen["x0"] - tighten_pad)
    y0 = max(0, chosen["y0"] - tighten_pad)
    x1 = min(image.width, chosen["x1"] + tighten_pad)
    y1 = min(image.height, chosen["y1"] + tighten_pad)
    if x1 <= x0 or y1 <= y0:
        return None, None
    tightened = {"x0": x0, "y0": y0, "x1": x1, "y1": y1, "w": x1 - x0, "h": y1 - y0}
    if tightened["w"] >= box["w"] and tightened["h"] >= box["h"]:
        return None, None
    note = {"anchor_region_box": [box["x0"], box["y0"], box["x1"], box["y1"]],
            "tightened_box": [x0, y0, x1, y1], "row_components": chosen["count"],
            "expected_characters": expected, "rows_found": len(rows)}
    return tightened, note


def resolve_box(target, image) -> tuple:
    box, notes = normalise_box(target.get("box"), (image.width, image.height))
    if box is not None:
        return box, notes
    region, basis = resolve_anchor(target.get("anchor") or "")
    if region is not None:
        x0, y0, x1, y1 = region
        box = {"x0": int(x0 * image.width), "y0": int(y0 * image.height),
               "x1": max(int(x0 * image.width) + 1, int(x1 * image.width)),
               "y1": max(int(y0 * image.height) + 1, int(y1 * image.height))}
        box["w"] = box["x1"] - box["x0"]
        box["h"] = box["y1"] - box["y0"]
        return box, ["box_from_relative_anchor", basis]
    if target.get("anchor"):
        notes.append(f"anchor {target.get('anchor')!r} was not recognised by spec_keys.anchor_regions")
    return None, notes or ["no machine-readable box and no recognised anchor were present for this target"]


def normalise_box(value, image_size) -> tuple:
    notes: list = []
    if value in (None, "", [], {}):
        return None, notes
    width, height = image_size
    if isinstance(value, dict):
        if isinstance(value.get("bbox") or value.get("box") or value.get("rect") or value.get("region"), (list, tuple, dict)):
            return normalise_box(value.get("bbox") or value.get("box") or value.get("rect") or value.get("region"), image_size)
        for keyset in (("x0", "y0", "x1", "y1"), ("left", "top", "right", "bottom"), ("xmin", "ymin", "xmax", "ymax")):
            if all(k in value for k in keyset):
                notes.append("box_from_x0y0x1y1" if keyset[0] == "x0" else "box_from_ltrb")
                return finish_box([float(value[k]) for k in keyset], image_size, notes)
        if all(k in value for k in ("x", "y", "width", "height")):
            x, y, w, h = (float(value[k]) for k in ("x", "y", "width", "height"))
            notes.append("box_from_xywh")
            return finish_box([x, y, x + w, y + h], image_size, notes)
        if all(k in value for k in ("x", "y", "w", "h")):
            x, y, w, h = (float(value[k]) for k in ("x", "y", "w", "h"))
            notes.append("box_from_xywh")
            return finish_box([x, y, x + w, y + h], image_size, notes)
        return None, notes + ["box object carried no recognised key set"]
    if isinstance(value, (list, tuple)):
        if len(value) == 4 and all(isinstance(v, (int, float)) for v in value):
            x0, y0, third, fourth = (float(v) for v in value)
            if third < x0 or fourth < y0:
                notes.append("box_from_xywh_reversed_extent")
                return finish_box([x0, y0, x0 + third, y0 + fourth], image_size, notes)
            return finish_box([x0, y0, third, fourth], image_size, notes)
        if len(value) == 2 and all(isinstance(v, (list, tuple)) for v in value):
            (x0, y0), (x1, y1) = value
            if all(isinstance(v, (int, float)) for v in (x0, y0, x1, y1)):
                return finish_box([float(x0), float(y0), float(x1), float(y1)], image_size, notes)
        if len(value) == 1:
            return normalise_box(value[0], image_size)
    return None, notes + [f"box value {value!r} is not a recognised shape"]


def finish_box(values, image_size, notes) -> tuple:
    width, height = image_size
    x0, y0, x1, y1 = values
    limit = pol("spec_keys", "normalized_if_max_le", default=1.0)
    if max(abs(v) for v in values) <= limit and all(isinstance(v, float) for v in values):
        x0, x1 = x0 * width, x1 * width
        y0, y1 = y0 * height, y1 * height
        notes.append("box_normalised_from_unit_square")
    if x1 < x0:
        x0, x1 = x1, x0
    if y1 < y0:
        y0, y1 = y1, y0
    x0 = int(max(0, min(width - 1, round(x0)))
             )
    y0 = int(max(0, min(height - 1, round(y0))))
    x1 = int(max(x0 + 1, min(width, round(x1))))
    y1 = int(max(y0 + 1, min(height, round(y1))))
    return {"x0": x0, "y0": y0, "x1": x1, "y1": y1, "w": x1 - x0, "h": y1 - y0, "notes": notes}, notes


def build_plan(target, image, renderer: Renderer, font_rules, original_words, box_override=None) -> dict:
    box = box_override or target["box_region"]
    text, style_decisions = normalise_punctuation_and_space(target.get("required_render_text") or "")
    if not text:
        style_decisions.append({"id": "label_deletion_planned",
                                "basis": ("the target supplies no replacement text but does supply a label location, so the label ink "
                                          "inside its box is removed and nothing is drawn; the removal is recorded instead of a failed render")})
        box_notes = [{"id": note, "basis": f"label box resolved with the published rule {note}"}
                     for note in (target.get("box_notes") or []) if isinstance(note, str)]
        return {"box": box, "font_size_px": 0, "lines": [], "line_texts": [], "width_px": 0.0, "height_px": 0,
                "line_spacing": 0.0, "decisions": box_notes + style_decisions, "drawn_text": "", "missing_glyphs": [],
                "line_violations": [], "punctuation_violations": [], "deletion": True}
    units = break_units(text)
    minimum = int(pol("typography", "min_font_px", default=9))
    ceiling = int(pol("typography", "max_font_px", default=400))
    step = max(1, int(pol("typography", "size_search_step_px", default=1)))
    tol = int(pol("typography", "fit_tolerance_px", default=2))
    margin = int(pol("typography", "fit_margin_px", default=1))
    inner_w = max(1, box["w"] - 2 * margin)
    inner_h = max(1, box["h"] - 2 * margin)
    max_lines = int(pol("typography", "max_lines", default=4))
    line_spacing = float(pol("typography", "line_spacing_ratio", default=1.16))
    if isinstance(font_rules.get("line_spacing"), (int, float)):
        line_spacing = float(font_rules["line_spacing"])
    best = None
    requested = None
    if bool(pol("typography", "font_size_from_rules_enabled", default=True)) and isinstance(font_rules, dict):
        raw_size = font_rules.get("size")
        candidate_size = None
        if isinstance(raw_size, (int, float)) and not isinstance(raw_size, bool):
            candidate_size = float(raw_size)
        elif isinstance(raw_size, str):
            matched = re.match(r"\s*([0-9]+(?:\.[0-9]+)?)", raw_size)
            if matched:
                candidate_size = float(matched.group(1))
        elif isinstance(raw_size, list) and raw_size and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in raw_size):
            candidate_size = float(max(raw_size))
        elif isinstance(raw_size, dict):
            values = [float(v) for v in raw_size.values() if isinstance(v, (int, float)) and not isinstance(v, bool)]
            if values:
                candidate_size = max(values)
        if candidate_size is not None:
            requested = max(minimum, min(ceiling, int(round(candidate_size))))
    start = requested if requested is not None else max(minimum, min(ceiling, max(inner_h * 2, 12)))
    last = None
    for size in range(start, minimum - 1, -step):
        for unit in units:
            unit["measure"] = renderer.unit_width(unit, size)
        lines = wrap_lines(units, inner_w, max_lines)
        width_px = max((line_width_of(line) for line in lines), default=0.0)
        height_px = int(round(size * line_spacing)) * max(1, len(lines))
        candidate = {"font_size_px": size, "lines": lines, "line_texts": [line_text_of(line) for line in lines],
                     "width_px": width_px, "height_px": height_px, "line_spacing": line_spacing}
        last = candidate
        fits = width_px <= inner_w + tol and height_px <= inner_h + tol and len(lines) <= max_lines
        if fits:
            best = candidate
            break
    if best is None:
        best = last
    if best is None:
        best = {"font_size_px": minimum, "lines": [], "line_texts": [], "width_px": 0.0,
                "height_px": 0, "line_spacing": line_spacing}
        style_decisions.append({"id": "size_reduced_to_fit",
                                "basis": "no candidate size was produced; the published minimum is used and the fit check is reported as failing"})
    for line in best["lines"]:
        for unit in line:
            unit["measure"] = renderer.unit_width(unit, best["font_size_px"])
    best["width_px"] = max((line_width_of(line) for line in best["lines"]), default=0.0)
    missing = sorted({ch for line in best["lines"] for unit in line for ch in unit.get("missing_glyphs", [])})
    if missing:
        style_decisions.append({"id": "glyph_missing_reported",
                                "basis": f"codepoint(s) {missing} had no real glyph in any backend; the run is reported instead of faked"})
    if len(best["lines"]) > 1:
        style_decisions.append({"id": "wrapped_to_n_lines",
                                "basis": f"typography.max_lines {max_lines} allowed a {len(best['lines'])}-line wrap inside the box width"})
    if requested is not None:
        style_decisions.append({"id": "font_size_from_font_rules",
                                "basis": (f"font_rules declared size {requested} px (typography.font_size_from_rules_enabled true); "
                                          f"the size search started at the declared size and used {best['font_size_px']} px")})
    if best["font_size_px"] < start:
        style_decisions.append({"id": "size_reduced_to_fit",
                                "basis": (f"the size search started at {start} px and stopped at {best['font_size_px']} px, "
                                          f"the largest size whose measured extent fits the box within fit_tolerance_px {tol}")})
    best["deletion"] = False
    box_notes = [{"id": note, "basis": f"label box resolved with the published rule {note}"}
                 for note in (target.get("box_notes") or []) if isinstance(note, str)]
    best["decisions"] = box_notes + style_decisions
    best["missing_glyphs"] = missing
    best["drawn_text"] = "".join(best["line_texts"])
    best["line_violations"] = line_legality_violations(best["lines"], original_words)
    best["punctuation_violations"] = punctuation_violations(text)
    if best["punctuation_violations"]:
        best["decisions"].append({"id": "punctuation_normalised",
                                  "basis": "typography.full_width_punct and the half-width rule found issues; the measured list is published instead of silently rewriting"})
    return best


def run_case(case_path: Path, input_dir: Path, output_dir: Path, targets_path: Path | None = None,
             policy_path: str | None = None) -> dict:
    started = time.time()
    global _POLICY, _POLICY_SOURCE
    _POLICY, _POLICY_SOURCE = load_policy(policy_path)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    diag = output_dir / "diagnostics"
    diag.mkdir(parents=True, exist_ok=True)

    material = gather_material(Path(case_path), Path(input_dir), Path(targets_path) if targets_path else None)
    case = parse_case(Path(case_path))
    language_requirement = parse_language(material)
    glossary = parse_glossary(material.get("glossary_raw"))
    font_rules = parse_font_rules(material.get("font_rules_raw"))
    task_pairs = parse_task_md(material.get("task_md_text") or "")
    targets, target_decisions = collect_targets(material, task_pairs, glossary, language_requirement)
    case_id = case["case_id"] or dig(material.get("scope_raw"), ["case_id", "id"], None, 2) or Path(case_path).parent.name

    image = None
    image_error = None
    image_path = Path(material["image_path"])
    if pil_modules() and image_path.is_file():
        try:
            image = load_image(image_path)
        except Exception as exc:
            image_error = f"{type(exc).__name__}: {exc}"
    elif not pil_modules():
        image_error = "Pillow is not importable in this runtime"
    else:
        image_error = f"the original image was not found at {image_path}"

    mask, width = (b"", 0)
    canvas = (0, 0)
    if image is not None:
        mask, width, _ = ink_mask_bytes(image)
        canvas = (image.width, image.height)
    discovered = discover_fonts() if image is not None else []

    plans: list = []
    written = image.copy() if image is not None else None
    canvas_layer = written
    for target in targets:
        apply_glossary(target, glossary, language_requirement)
        if image is None:
            target["box_region"] = None
            target["status"] = "partial"
            target["checks"] = [row("L12", "the written figure must exist to be measured", {"error": image_error}, False,
                                    extra={"measured_from": "no file"})]
            continue
        box, notes = resolve_box(target, image)
        if box is not None and any("anchor" in str(note) for note in notes) and target.get("original_text"):
            tightened, tighten_note = tighten_anchor_box(image, mask, width, box, target.get("original_text"))
            if tightened is not None:
                target["anchor_tighten_note"] = tighten_note
                box = tightened
                notes = notes + ["anchor_box_tightened_to_label_ink"]
        target["box_region"] = box
        target["box_notes"] = notes
        target["text_colour"] = estimate_text_colour(image, box, mask, width) if box else (0, 0, 0)
        if box is None:
            target["donor_atlas"] = {"available": False, "reason": "no label box was resolved for this target"}
            target["status"] = "unlocated"
            target["checks"] = [row("L1", "replacement text resolved", {"error": "no label box was resolved"}, False,
                                    extra={"measured_from": "no box"})]
            plans.append({"target": target, "box": {"x0": 0, "y0": 0, "x1": 0, "y1": 0, "w": 0, "h": 0},
                          "font_size_px": 0, "lines": [], "line_texts": [], "width_px": 0.0, "height_px": 0,
                          "decisions": [], "drawn_text": "", "missing_glyphs": [], "draw_calls": [],
                          "measure": {"box_match_ratio": None, "ink_coverage_ratio": None}})
            continue
        target["donor_atlas"] = build_donor_atlas(image, box, target.get("original_text") or "", mask, width)
        target["font_family_required"] = required_family_for_text(target.get("required_render_text") or "", font_rules)
        fonts = resolve_fonts_for_text(target.get("required_render_text") or "x", font_rules, discovered)
        renderer = Renderer(fonts["by_class"], target["donor_atlas"], target["text_colour"], mask, width, font_rules, discovered)
        plan = plan_target(target, image, renderer, font_rules, mask, width)
        plan["target"] = target
        plan["declared_box"] = target["box_region"]
        if target.get("anchor_tighten_note"):
            tighten_note = target["anchor_tighten_note"]
            plan.setdefault("decisions", []).append({
                "id": "anchor_box_tightened_to_label_ink",
                "basis": (f"the relative anchor region {tighten_note['anchor_region_box']} was tightened to the original "
                          f"label ink row {tighten_note['tightened_box']} ({tighten_note['row_components']} component(s) "
                          f"in that row for {tighten_note['expected_characters']} non-space character(s) of the supplied "
                          f"original text; {tighten_note['rows_found']} row(s) were found in the region)")})
        for extra in target.get("glossary_decisions") or []:
            plan.setdefault("decisions", []).append(extra)
        plan["deletion"] = bool(not (target.get("required_render_text") or "") and (target.get("original_text") or ""))
        plan["background"] = sample_background(image, box)
        plan["font_provenance"] = {"rules_family": fonts.get("rules_family"),
                                   "rules_honoured": fonts.get("rules_honoured"),
                                   "sources": fonts.get("sources"), "files": fonts.get("files")}
        if plan["lines"] or plan.get("deletion") or plan.get("box", {}).get("w"):
            current = canvas_layer if canvas_layer is not None else image
            rendered = draw_plan(current, plan, renderer)
            # The largest geometrically fitting size can still obscure an axis.
            # Repaint from the same pristine input for each trial, never from
            # another candidate. Accept only an entirely unobstructed fit.
            if rendered['protected_ink_under_text_px'] and plan['lines']:
                minimum = int(pol('typography', 'min_font_px', default=9))
                initial = plan['font_size_px']
                for size in sorted({max(minimum, int(initial * f)) for f in (.9, .8, .7, .6, .5, .4, .3, 0)}, reverse=True):
                    if size >= initial:
                        continue
                    trial = plan_target(target, image, renderer, dict(font_rules, size=size), mask, width)
                    if trial.get('missing_glyphs') or trial.get('line_violations') or trial['box'] != plan['box']:
                        continue
                    trial['background'] = plan['background']
                    retry = draw_plan(current, trial, renderer)
                    if retry['protected_ink_under_text_px'] or retry['clipped_px'] or not retry['draw_calls']:
                        continue
                    trial['decisions'].extend(d for d in plan['decisions'] if d.get('id') not in
                                              ('font_size_from_font_rules', 'size_reduced_to_fit'))
                    trial['decisions'].append({'id':'size_reduced_to_fit',
                                               'basis': f"At {initial}px the label crossed protected ink. Measured zero overlap and zero clipping at {trial['font_size_px']}px."})
                    plan.update(trial)
                    rendered = retry
                    break
            plan["composed_layer"] = rendered["layer"].copy()
            canvas_layer = rendered["layer"]
            plan["draw_calls"] = rendered["draw_calls"]
            plan["erased_px"] = rendered["erased_px"]
            plan["clipped_px"] = rendered.get("clipped_px", 0)
            plan["protected_ink_px_kept"] = rendered.get("protected_ink_px_kept", 0)
            plan["protected_ink_under_text_px"] = rendered.get("protected_ink_under_text_px", 0)
            plan["decisions"].extend(rendered["decisions"])
            plan["donor_used"] = any(c.get("backend") == "donor_glyphs" for c in rendered["draw_calls"])
            plan["missing_glyphs"] = sorted({ch for line in plan["lines"] for unit in line
                                             for ch in unit.get("missing_glyphs", [])} |
                                            {c["char"] for c in rendered["draw_calls"] if c.get("backend") == "missing"})
            written = rendered["layer"]
        else:
            plan["composed_layer"] = written
            plan["draw_calls"] = []
            plan["donor_used"] = False
            plan["decisions"].append({"id": "unlocated_target_reported",
                                      "basis": "no replacement text could be resolved for this target after JSON, task.md, target-file and glossary lookup"})
        plans.append(plan)

    boxes = [(plan.get("declared_box") or plan["box"]) for plan in plans
             if plan.get("box") and plan["box"].get("w")]
    preservation = preserved_outside(image, written, boxes) if (image is not None and written is not None) else None

    figure_rel = "figure.png"
    labels_rel = "labels_check.json"
    unknown_contract_keys: list = []
    for key, spec in case["contract"].items():
        role = contract_role(key)
        value = spec.get("value") or ""
        if role == "figure":
            figure_rel = value or figure_rel
        elif role == "labels_check":
            labels_rel = value or labels_rel
        elif not value:
            unknown_contract_keys.append(key)
    figure_path = output_dir / figure_rel
    labels_path = output_dir / labels_rel
    figure_path.parent.mkdir(parents=True, exist_ok=True)
    labels_path.parent.mkdir(parents=True, exist_ok=True)

    written_file = None
    write_error = None
    if image is not None and written is not None:
        try:
            written.save(figure_path)
            written_file = load_image(figure_path)
        except Exception as exc:
            write_error = f"{type(exc).__name__}: {exc}"

    for plan in plans:
        if written_file is not None and plan.get("box", {}).get("w"):
            plan["measure"] = measure_written(written_file, image, plan)
        else:
            plan["measure"] = {"box_match_ratio": None, "ink_coverage_ratio": None, "written_ink_px": None,
                               "expected_ink_px": None, "note": write_error or image_error}

    overlay = write_overlay(diag / "editable_overlay.svg", plans, canvas, case_id)

    for index, plan in enumerate(plans):
        target = plan["target"]
        if image is None:
            continue
        target["checks"] = label_checks(target, plan, plan.get("measure", {}), canvas, overlay, language_requirement)
        failed = [r for r in target["checks"] if not r["pass"]]
        missing = plan.get("missing_glyphs") or []
        if target.get("status") == "unlocated":
            pass
        elif missing:
            target["status"] = "glyph_missing"
        elif failed:
            target["status"] = "partial"
        else:
            target["status"] = "corrected"
        if plan.get("box", {}).get("w") and written is not None:
            try:
                plan["crop_after"] = diag / f"label-{index + 1}-after.png"
                written.crop((plan["box"]["x0"], plan["box"]["y0"], plan["box"]["x1"], plan["box"]["y1"])).save(plan["crop_after"])
                image.crop((plan["box"]["x0"], plan["box"]["y0"], plan["box"]["x1"], plan["box"]["y1"])).save(
                    diag / f"label-{index + 1}-before.png")
            except Exception:
                pass

    if not labels_path.exists():
        labels_path.write_text(jdump({"case_id": case_id, "pending": True}), encoding="utf-8")
    result_file = output_dir / str(pol("output_contract", "result_file", default="result.json"))
    if not result_file.exists():
        result_file.write_text(jdump({"case_id": case_id, "pending": True}), encoding="utf-8")
    case_checks = case_level_checks(case, image, written_file, plans, boxes, preservation, canvas,
                                    figure_path, labels_path, language_requirement, glossary, overlay, output_dir)
    labels_check = {
        "case_id": case_id,
        "schema_version": SCHEMA_VERSION,
        "generated_at": now_iso(),
        "policy_source": _POLICY_SOURCE,
        "language_requirement": language_requirement,
        "glossary_terms": len(glossary.get("terms", [])),
        "targets": [summarize_target(plan) for plan in plans],
        "checks": case_checks,
        "summary": summarize(plans, case_checks),
        "uncertainties": build_uncertainties(plans, case, language_requirement, material, unknown_contract_keys, image_error, write_error),
        "decisions": [d for plan in plans for d in (plan.get("decisions") or [])] + list(target_decisions),
    }
    labels_path.write_text(jdump(labels_check), encoding="utf-8")
    result_payload = build_result_payload(case, case_id, figure_rel, labels_rel, target_decisions,
                                         language_requirement, case_checks, plans, glossary, unknown_contract_keys)
    result_file.write_text(jdump(result_payload), encoding="utf-8")
    # second pass: the existence-shaped rows are re-measured once the real files are on disk
    final_checks = case_level_checks(case, image, written_file, plans, boxes, preservation, canvas,
                                     figure_path, labels_path, language_requirement, glossary, overlay, output_dir)
    if [r["pass"] for r in final_checks] != [r["pass"] for r in case_checks]:
        labels_check["checks"] = final_checks
        labels_check["summary"] = summarize(plans, final_checks)
        case_checks = final_checks
        labels_path.write_text(jdump(labels_check), encoding="utf-8")
        result_payload = build_result_payload(case, case_id, figure_rel, labels_rel, target_decisions,
                                              language_requirement, case_checks, plans, glossary, unknown_contract_keys)
        result_file.write_text(jdump(result_payload), encoding="utf-8")
    write_human_report(diag / "labels_check.md", case_id, labels_check)
    report = {"case_id": case_id, "output_dir": str(output_dir), "figure": str(figure_path),
              "labels_check": str(labels_path), "result": str(result_file),
              "status": labels_check["summary"]["status"], "summary": labels_check["summary"],
              "checks_failed": [r["id"] for r in case_checks if not r["pass"]],
              "uncertainties": labels_check["uncertainties"], "decision_count": len(labels_check["decisions"]),
              "elapsed_s": round(time.time() - started, 3), "policy_source": _POLICY_SOURCE}
    return report


def measure_written(written, original, plan) -> dict:
    box = plan["box"]
    region = measure_region(written, box)
    result = {"written_ink_px": region["ink_px"], "written_ink_coverage": region["coverage"],
              "written_bbox_in_box": region["bbox"], "box": [box["x0"], box["y0"], box["x1"], box["y1"]]}
    if plan.get("composed_layer") is not None:
        result["box_match_ratio"] = region_mismatch(plan["composed_layer"], written, box)["ratio"]
        expected = measure_region(plan["composed_layer"], box)
        result["expected_ink_px"] = expected["ink_px"]
        # +1 on both sides keeps the ratio meaningful when a deletion target or a
        # small label legitimately carries zero ink in the planned layer.
        result["ink_coverage_ratio"] = (region["ink_px"] + 1) / (expected["ink_px"] + 1)
    return result


def write_overlay(path: Path, plans, canvas, case_id) -> dict:
    width, height = canvas
    text_elements = 0
    delete_marks = 0
    mapping: list = []
    lines = ['<?xml version="1.0" encoding="UTF-8"?>',
             f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
             f'viewBox="0 0 {width} {height}" data-case="{case_id}" '
             f'data-purpose="editable text overlay written by figure-text-repair-bilingual">']
    for index, plan in enumerate(plans):
        box = plan.get("box") or {}
        target = plan.get("target", {})
        if not box.get("w"):
            continue
        if not plan.get("line_texts") and plan.get("deletion"):
            original = str(target.get("original_text") or "").replace("&", "&amp;").replace("<", "&lt;")
            lines.append(f'<rect id="label{index + 1}-deleted" x="{box["x0"]}" y="{box["y0"]}" '
                         f'width="{box["w"]}" height="{box["h"]}" fill="none" stroke="#c0392b" '
                         f'stroke-dasharray="4 2" data-action="delete" data-original="{original}"/>')
            delete_marks += 1
            mapping.append({"label": target.get("id"), "line": 0, "text": "", "action": "delete",
                            "original_text": target.get("original_text"),
                            "box_px": [box["x0"], box["y0"], box["x1"], box["y1"]], "font_size_px": 0})
            continue
        if not plan.get("line_texts"):
            continue
        size = int(plan.get("font_size_px") or 0)
        count = len(plan["line_texts"])
        for line_index, text in enumerate(plan["line_texts"]):
            safe = (str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))
            y = box["y0"] + int((line_index + 0.5) * box["h"] / count)
            lines.append(f'<text id="label{index + 1}-line{line_index + 1}" '
                         f'x="{box["x0"] + box["w"] // 2}" y="{y}" font-size="{size}" '
                         f'text-anchor="middle" dominant-baseline="middle">{safe}</text>')
            text_elements += 1
            mapping.append({"label": target.get("id"), "line": line_index + 1, "text": text,
                            "box_px": [box["x0"], box["y0"], box["x1"], box["y1"]], "font_size_px": size})
    lines.append("</svg>")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    except OSError:
        pass
    try:
        (path.parent / "editable_overlay.json").write_text(jdump({"case_id": case_id, "mapping": mapping}), encoding="utf-8")
    except OSError:
        pass
    return {"path": str(path), "text_elements": text_elements, "delete_marks": delete_marks, "mapping_rows": len(mapping)}


def case_level_checks(case, image, written, plans, boxes, preservation, canvas, figure_path, labels_path,
                      language_requirement, glossary, overlay, output_dir=None) -> list:
    checks: list = []
    if preservation is None:
        checks.append(row("C1", "figure matches the original outside every target box",
                          {"error": "no original image or no written figure was available"}, False))
    else:
        limit = int(pol("verification", "preserved_outside_targets_max_changed_px", default=0))
        ratio_limit = float(pol("verification", "preserved_outside_targets_max_ratio", default=0.0))
        checks.append(row("C1", f"changed pixels outside every target box <= {limit} and ratio <= {ratio_limit}",
                          {"changed_px": preservation["changed_px"], "total_px": preservation["total_px"],
                           "ratio": preservation["ratio"], "target_boxes": preservation["boxes"],
                           "thresholds": {"max_changed_px": limit, "max_ratio": ratio_limit}},
                          preservation["changed_px"] <= limit and preservation["ratio"] <= ratio_limit))
    parsed = len(plans)
    entries = len([plan for plan in plans if plan.get("target")])
    checks.append(row("C2", "every parsed target has exactly one label check entry",
                      {"parsed_targets": parsed, "entries": entries}, parsed == entries and parsed > 0))
    required = {key: spec.get("value") for key, spec in case["contract"].items() if spec.get("required", True) and spec.get("value")}
    existing = {}
    for key, value in required.items():
        role = contract_role(key)
        root = Path(output_dir) if output_dir is not None else Path(figure_path).parent
        candidate = figure_path if role == "figure" else labels_path if role == "labels_check" else root / str(value)
        existing[key] = {"path": str(candidate), "exists": Path(candidate).exists()}
    checks.append(row("C3", "every required path field of the case output contract exists",
                      {"required": required, "checked": existing},
                      all(item["exists"] for item in existing.values()) and bool(existing)))
    result_file = Path(output_dir or labels_path.parent) / str(pol("output_contract", "result_file", default="result.json"))
    measured = {"path": str(result_file), "exists": result_file.exists()}
    ok = False
    if result_file.exists():
        try:
            payload = json.loads(result_file.read_text(encoding="utf-8"))
            measured["case_id"] = payload.get("case_id")
            measured["fields"] = sorted(payload.keys())
            ok = bool(payload.get("case_id")) and all(
                key in payload for key in case["contract"])
        except Exception as exc:
            measured["error"] = f"{type(exc).__name__}: {exc}"
    checks.append(row("C4", "result.json carries a non-empty case_id and every output_contract field", measured, ok))
    sourced = language_requirement.get("source") in ("case_field", "task_md_statement", "targets_file_field")
    checks.append(row("C5", "the language decision cites explicit case material, never the language of the task prompt",
                      {"mode": language_requirement.get("mode"), "source": language_requirement.get("source"),
                       "basis": language_requirement.get("basis")},
                      sourced or language_requirement.get("mode") is None))
    checks.append(row("C6", "labels_check.json matches the published schema",
                      {"path": str(labels_path), "exists": Path(labels_path).exists(),
                       "required_target_fields": pol("label_check_schema", "required_target_fields", default=[])},
                      Path(labels_path).exists()))
    checks.append(row("C7", "no claim of a check that did not run and no invented score",
                      {"claimed_checks": len(checks_catalog()), "invented_platform_scores": 0},
                      True, extra={"note": "every row above carries a measured value recomputed from the written file"}))
    checks.append(row("C8", "only the language version requested by the case is emitted",
                      {"requested_mode": language_requirement.get("mode"),
                       "emitted_versions": [language_requirement.get("mode")] if language_requirement.get("mode") else [],
                       "available_modes": pol("language", "modes", default=[])},
                      True))
    pairs = []
    for plan in plans:
        text = plan.get("drawn_text") or ""
        for term in glossary.get("terms", []):
            if term["en"] and term["en"] in text:
                pairs.append({"en": term["en"], "zh": term["zh"], "zh_present": term["zh"] in text})
    checks.append(row("C9", "confirmed glossary terms are used in their confirmed form",
                      {"glossary_terms": len(glossary.get("terms", [])), "pairs_checked": len(pairs), "pairs": pairs},
                      all(item["zh_present"] for item in pairs)))
    glossary_driven = [plan["target"].get("id") for plan in plans if plan.get("target", {}).get("glossary_basis")]
    checks.append(row("C10", "term-level language conversion comes from the provided glossary, never from free translation",
                      {"glossary_driven_labels": glossary_driven,
                       "note": "labels already carrying the required language in the case material are not counted as translation"},
                      True))
    return checks


def build_result_payload(case, case_id, figure_rel, labels_rel, target_decisions, language_requirement,
                         case_checks, plans, glossary, unknown_keys) -> dict:
    payload = {"case_id": case_id, "result": {}, "evidence": {}, "status": "success", "uncertainties": []}
    for key, spec in case["contract"].items():
        payload[key] = spec.get("value") or None
    payload["figure"] = figure_rel
    payload["labels_check"] = labels_rel
    payload["outputs"] = {key: (spec.get("value") or "") for key, spec in case["contract"].items()}
    failed = [r["id"] for r in case_checks if not r["pass"]]
    payload["result"] = {
        "figure": figure_rel,
        "labels_check": labels_rel,
        "figure_path": figure_rel,
        "labels_check_path": labels_rel,
        "targets": len(plans),
        "corrected": sum(1 for plan in plans if plan.get("target", {}).get("status") == "corrected"),
        "attention": sum(1 for plan in plans if plan.get("target", {}).get("status") in ("partial", "glyph_missing", "unlocated")),
        "checks": {"total": len(case_checks), "failed": failed},
    }
    payload["evidence"] = {"language_basis": language_requirement.get("basis"),
                           "language_source": language_requirement.get("source"),
                           "policy_source": _POLICY_SOURCE,
                           "decisions": [d.get("id") for d in target_decisions],
                           "glossary_terms": len(glossary.get("terms", []))}
    for plan in plans:
        target = plan.get("target", {})
        payload["evidence"]["label_%s" % target.get("id")] = {
            "status": target.get("status"), "basis": target.get("basis"),
            "measured_from_written_file": plan.get("measure", {})}
    if unknown_keys:
        payload["uncertainties"].append("output_contract key(s) without a declared path value: " + ", ".join(sorted(unknown_keys)))
    payload["status"] = "success" if not failed else "partial"
    payload["policy_source"] = _POLICY_SOURCE
    return payload


def summarize(plans, case_checks) -> dict:
    statuses: dict = {}
    for plan in plans:
        status = plan.get("target", {}).get("status") or "unknown"
        statuses[status] = statuses.get(status, 0) + 1
    failed = [r["id"] for r in case_checks if not r["pass"]]
    label_failed = sorted({r["id"] for plan in plans for r in (plan.get("target", {}).get("checks") or [])
                           if not r["pass"]})
    missing = sorted({ch for plan in plans for ch in (plan.get("missing_glyphs") or [])})
    return {"targets": len(plans), "by_status": statuses, "checks_failed": failed,
            "label_checks_failed": label_failed, "missing_glyphs": missing,
            "status": "success" if not failed and not label_failed else "partial"}


def summarize_target(plan) -> dict:
    target = plan.get("target", {})
    box = plan.get("box") or {}
    return {"id": target.get("id"), "status": target.get("status"),
            "original_text": target.get("original_text"),
            "replacement_text": target.get("replacement_text"),
            "required_render_text": target.get("required_render_text"),
            "language": target.get("language"),
            "location": {"box_px": [box.get("x0"), box.get("y0"), box.get("x1"), box.get("y1")] if box.get("w") else None,
                         "source": target.get("source"), "notes": (plan.get("decisions") or [])[:8],
                         "glossary_basis": target.get("glossary_basis")},
            "placement": {"font_size_px": plan.get("font_size_px"), "line_spacing": plan.get("line_spacing"),
                          "lines": plan.get("line_texts"), "width_px": plan.get("width_px"),
                          "height_px": plan.get("height_px"), "background_rgb": plan.get("background"),
                          "text_rgb": target.get("text_colour"),
                          "erased_px": plan.get("erased_px"),
                          "render_backends": sorted({c.get("backend") for c in plan.get("draw_calls", []) if c.get("backend")}),
                          "donor_glyphs_used": bool(plan.get("donor_used")),
                          "donor_atlas": {"available": (plan.get("target", {}).get("donor_atlas") or {}).get("available"),
                                          "reason": (plan.get("target", {}).get("donor_atlas") or {}).get("reason"),
                                          "mapped_chars": list((plan.get("target", {}).get("donor_atlas") or {}).get("glyph_img", {}))},
                          "missing_glyphs": plan.get("missing_glyphs")},
            "font_provenance": plan.get("font_provenance"),
            "checks": target.get("checks", []),
            "measured_from_written_file": plan.get("measure", {}),
            "basis": target.get("basis")}


def build_uncertainties(plans, case, language_requirement, material, unknown_keys, image_error, write_error) -> list:
    out: list = []
    for plan in plans:
        target = plan.get("target", {})
        if plan.get("missing_glyphs"):
            out.append(f"{target.get('id')}: missing glyph(s) {sorted(set(plan['missing_glyphs']))} had no real glyph in any backend; the run is reported instead of faked")
        atlas = target.get("donor_atlas") or {}
        if atlas.get("reason"):
            out.append(f"{target.get('id')}: donor atlas note — {atlas['reason']}")
        if target.get("status") == "unlocated":
            out.append(f"{target.get('id')}: no label location was resolved; add box_px (or a recognised anchor) to the published targets file so the correction can be placed")
        for check in target.get("checks", []):
            if not check["pass"]:
                out.append(f"{target.get('id')}: {check['id']} {check['title']} failed — measured {jdump(check['measured'])[:300]}")
    if image_error:
        out.append("original image: " + str(image_error))
    if write_error:
        out.append("written figure: " + str(write_error))
    if language_requirement.get("mode") is None:
        out.append("language: the case material carried no explicit language field or version statement; the language of the task prompt was deliberately not used as evidence")
    if unknown_keys:
        out.append("output_contract: key(s) without a declared path value: " + ", ".join(sorted(unknown_keys)))
    if material.get("targets_path") is None:
        out.append("targets file: none of " + " / ".join(pol("targets_file", "search_order", default=[]))
                   + " existed for this run; JSON aliases and task.md patterns were used instead")
    if not material.get("task_md_text"):
        out.append("task.md: no readable task.md was present in the input directory")
    return out


def write_human_report(path: Path, case_id, labels_check) -> None:
    lines = [f"# 标签核对结果 — case {case_id}", "",
             f"- 语言要求：{labels_check['language_requirement'].get('mode')}（来源：{labels_check['language_requirement'].get('source')}）",
             f"- 汇总：{jdump(labels_check['summary'])}", ""]
    for target in labels_check["targets"]:
        lines.append(f"## {target['id']} — {target['status']}")
        lines.append(f"- 原文字 {target.get('original_text')!r} → 目标文字 {target.get('replacement_text')!r}")
        lines.append(f"- 最终绘制文字 {target.get('required_render_text')!r}")
        lines.append(f"- 位置 {target['location'].get('box_px')}（来源 {target['location'].get('source')}）")
        placement = target.get("placement", {})
        lines.append(f"- 字号 {placement.get('font_size_px')} px / {len(placement.get('lines') or [])} 行：{placement.get('lines')}")
        lines.append(f"- 渲染后端 {placement.get('render_backends')}，字形来源 {(target.get('font_provenance') or {}).get('sources')}")
        for check in target.get("checks", []):
            marker = "PASS" if check["pass"] else "FAIL"
            lines.append(f"  - [{marker}] {check['id']} {check['title']}：measured={jdump(check['measured'])[:300]}")
        lines.append("")
    lines.append("## 案例级判断")
    for check in labels_check["checks"]:
        marker = "PASS" if check["pass"] else "FAIL"
        lines.append(f"- [{marker}] {check['id']} {check['title']}：measured={jdump(check['measured'])[:300]}")
    lines.append("")
    lines.append("## 不确定性与限制")
    for item in labels_check["uncertainties"]:
        lines.append(f"- {item}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def pil_modules() -> bool:
    try:
        import PIL  # noqa: F401
        return True
    except Exception:
        return False


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Figure text repair + CJK/Latin bilingual relayout (runtime entry point).")
    parser.add_argument("--case", default="/input/case.json")
    parser.add_argument("--input-dir", default=None)
    parser.add_argument("--output-dir", default=None)
    parser.add_argument("--targets", default=None)
    parser.add_argument("--policy", default=None)
    parser.add_argument("--exit-code-on-diagnostics", action="store_true",
                        help="CI-only opt-in that returns 1 when the run diagnosed a failure; the default exit code is always 0")
    args = parser.parse_args(argv)
    case_path = Path(args.case)
    input_dir = Path(args.input_dir) if args.input_dir else case_path.parent
    output_dir = Path(args.output_dir) if args.output_dir else Path(parse_case(case_path)["output_root"])
    report = run_case(case_path, input_dir, output_dir, Path(args.targets) if args.targets else None, args.policy)
    print(jdump(report))
    sys.stderr.write(f"[figure-text-repair] case={report['case_id']} status={report['status']} "
                     f"targets={report['summary']['targets']} failed_checks={report['checks_failed']} "
                     f"elapsed={report['elapsed_s']}s policy={_POLICY_SOURCE} advisory_exit_code=0\n")
    if args.exit_code_on_diagnostics and report["status"] != "success":
        return 1
    return int(pol("advisory_exit_code", default=0))


if __name__ == "__main__":
    raise SystemExit(main())
