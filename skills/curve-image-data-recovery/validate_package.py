#!/usr/bin/env python3
"""Validate this text-only Skill package before submission.

Usage:
    python3 validate_package.py

The validator is dependency-free and checks structure, text-only content,
SKILL.md frontmatter, required SUBMISSION.md sections, schema correctness,
example metadata, and obvious credential/path leaks.
"""

import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
REQUIRED = (
    "SKILL.md", "SUBMISSION.md", "README.md", "digitize.py", "runtime_probe.py",
    "validate_outputs.py", "validate_package.py",
    "schemas/meta.schema.json", "schemas/result.schema.json",
    "examples/meta_linear_lines.json", "examples/meta_log_lines.json",
    "examples/meta_normalized_bars.json",
    "tests/test_digitize.py", "tests/test_runtime.py", "requirements.txt",
)
TEXT_EXTENSIONS = {".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".csv", ".tex",
                   ".py", ".sh", ".js", ".html", ".css", ".svg", ""}
BINARY_MAGIC = (b"\x89PNG", b"\xff\xd8\xff", b"%PDF", b"GIF8", b"PK\x03\x04", b"RIFF")
FORBIDDEN_IMPORTS = ("numpy", "scipy", "cv2", "pandas", "matplotlib", "requests")
MAX_FILES = 50
MAX_FILE_BYTES = 500 * 1024
MAX_TOTAL_BYTES = 2 * 1024 * 1024


def read_text(path):
    with open(path, "r", encoding="utf-8") as handle:
        return handle.read()


def schema_errors(instance, schema, path="$"):
    """Small JSON-Schema subset validator sufficient for the bundled schemas."""
    errors = []
    if not isinstance(schema, dict):
        return errors
    expected_type = schema.get("type")
    if expected_type:
        types = expected_type if isinstance(expected_type, list) else [expected_type]
        matches = {
            "object": isinstance(instance, dict),
            "array": isinstance(instance, list),
            "string": isinstance(instance, str),
            "number": isinstance(instance, (int, float)) and not isinstance(instance, bool),
            "integer": isinstance(instance, int) and not isinstance(instance, bool),
            "boolean": isinstance(instance, bool),
            "null": instance is None,
        }
        if not any(matches.get(item, False) for item in types):
            return ["%s: expected %s" % (path, expected_type)]
    if "enum" in schema and instance not in schema["enum"]:
        errors.append("%s: value is not in enum" % path)
    if isinstance(instance, dict):
        for key in schema.get("required", []):
            if key not in instance:
                errors.append("%s: missing required property %r" % (path, key))
        properties = schema.get("properties", {})
        for key, value in instance.items():
            if key in properties:
                errors.extend(schema_errors(value, properties[key], path + "." + key))
            elif schema.get("additionalProperties") is False:
                errors.append("%s: unexpected property %r" % (path, key))
    if isinstance(instance, list):
        item_schema = schema.get("items")
        if isinstance(item_schema, dict):
            for index, value in enumerate(instance):
                errors.extend(schema_errors(value, item_schema, "%s[%d]" % (path, index)))
    if isinstance(instance, (int, float)) and not isinstance(instance, bool):
        if "minimum" in schema and instance < schema["minimum"]:
            errors.append("%s: below minimum" % path)
        if "maximum" in schema and instance > schema["maximum"]:
            errors.append("%s: above maximum" % path)
    return errors


def check_frontmatter(text, errors):
    if not text.startswith("---\n"):
        errors.append("SKILL.md must start with YAML frontmatter")
        return
    end = text.find("\n---", 4)
    if end < 0:
        errors.append("SKILL.md frontmatter is not closed")
        return
    block = text[4:end]
    fields = {}
    for line in block.splitlines():
        if ":" in line:
            key, value = line.split(":", 1)
            fields[key.strip()] = value.strip().strip("\"'")
    for key in ("name", "description"):
        if not fields.get(key):
            errors.append("SKILL.md frontmatter is missing %r" % key)
    if fields.get("name") and not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,63}", fields["name"]):
        errors.append("SKILL.md name should be a short lowercase identifier")


def main():
    errors = []
    warnings = []
    for name in REQUIRED:
        path = os.path.join(ROOT, name)
        if not os.path.isfile(path):
            errors.append("missing required file: %s" % name)
    if errors:
        print(json.dumps({"ok": False, "errors": errors, "warnings": warnings}, indent=2))
        return 1

    # Text-only and conservative Harbor package-limit scan.
    package_files = []
    for base, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in ("__pycache__", ".git", ".venv")]
        for name in files:
            path = os.path.join(base, name)
            if os.path.islink(path):
                errors.append("symlink is not allowed: %s" % os.path.relpath(path, ROOT))
                continue
            package_files.append(path)
    total_bytes = sum(os.path.getsize(path) for path in package_files)
    if len(package_files) > MAX_FILES:
        errors.append("package exceeds %d files: %d" % (MAX_FILES, len(package_files)))
    if total_bytes > MAX_TOTAL_BYTES:
        errors.append("package exceeds %d bytes: %d" % (MAX_TOTAL_BYTES, total_bytes))

    for path in package_files:
            name = os.path.basename(path)
            rel = os.path.relpath(path, ROOT)
            if os.path.getsize(path) > MAX_FILE_BYTES:
                errors.append("file exceeds %d bytes: %s" % (MAX_FILE_BYTES, rel))
            extension = os.path.splitext(name)[1].lower()
            with open(path, "rb") as handle:
                head = handle.read(8)
            if any(head.startswith(magic) for magic in BINARY_MAGIC):
                errors.append("binary file is not allowed in the package: %s" % rel)
            if extension not in TEXT_EXTENSIONS:
                errors.append("unexpected non-text extension: %s" % rel)
            try:
                text = read_text(path)
            except UnicodeDecodeError:
                errors.append("file is not valid UTF-8 text: %s" % rel)
                continue
            lowered = text.lower()
            # The validator's own detection list is not package content.
            if rel != "validate_package.py":
                tokens = ("/" + "users/", "/" + "home/", "c:" + "\\\\",
                          "-----" + "begin", "gh" + "p_", "ak" + "ia", "sk" + "-live")
                for token in tokens:
                    if token in lowered:
                        errors.append("possible personal path or credential in %s: %s" % (rel, token))
            if name == "digitize.py":
                for module in FORBIDDEN_IMPORTS:
                    if re.search(r"(?m)^\s*(?:import|from)\s+%s\b" % re.escape(module), text):
                        errors.append("digitize.py must not import %s" % module)
                if "series,x,y" not in text:
                    errors.append("digitize.py does not declare the exact CSV header")

    skill = read_text(os.path.join(ROOT, "SKILL.md"))
    check_frontmatter(skill, errors)
    readme = read_text(os.path.join(ROOT, "README.md"))
    if "runtime_probe.py run" not in skill or "/skills/weekly-skill/digitize.py" not in skill:
        errors.append("SKILL.md must mandate the Harbor runtime launcher and absolute digitize.py path")
    if "standard library" not in readme or "Pillow" not in readme:
        errors.append("README.md must document the install-free PNG path and optional Pillow fallback")

    submission = read_text(os.path.join(ROOT, "SUBMISSION.md"))
    headings = re.findall(r"(?m)^##\s+(.+?)\s*$", submission)
    required_headings = ["好任务", "好作品", "好效果"]
    if headings != required_headings:
        errors.append("SUBMISSION.md must contain exactly these level-2 sections in order: 好任务, 好作品, 好效果")

    for schema_name in ("schemas/meta.schema.json", "schemas/result.schema.json"):
        try:
            json.loads(read_text(os.path.join(ROOT, schema_name)))
        except Exception as exc:  # noqa: BLE001
            errors.append("%s is not valid JSON: %s" % (schema_name, exc))

    meta_schema = json.loads(read_text(os.path.join(ROOT, "schemas/meta.schema.json")))
    for example in ("examples/meta_linear_lines.json", "examples/meta_log_lines.json",
                    "examples/meta_normalized_bars.json"):
        try:
            instance = json.loads(read_text(os.path.join(ROOT, example)))
        except Exception as exc:  # noqa: BLE001
            errors.append("%s is not valid JSON: %s" % (example, exc))
            continue
        found = schema_errors(instance, meta_schema, example)
        errors.extend(found)

    pycache = os.path.join(ROOT, "__pycache__")
    if os.path.isdir(pycache):
        warnings.append("__pycache__ exists; remove it before packaging")
    report = {
        "ok": not errors,
        "errors": errors,
        "warnings": warnings,
        "checked_files": len(package_files),
        "total_bytes": total_bytes,
        "largest_file_bytes": max([os.path.getsize(path) for path in package_files] or [0]),
        "limits": {"max_files": MAX_FILES, "max_file_bytes": MAX_FILE_BYTES,
                   "max_total_bytes": MAX_TOTAL_BYTES},
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if not errors else 1


if __name__ == "__main__":
    sys.exit(main())
