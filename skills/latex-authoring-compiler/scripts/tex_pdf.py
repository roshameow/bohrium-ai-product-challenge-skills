#!/usr/bin/env python3
"""tex_pdf.py - best-effort text extraction from supplied PDF source material.

Standard library only. Used so that a research paper / notes supplied as PDF can
be read as material (provenance locators and assembly), not silently skipped as
an opaque binary.

Strategy (honest, recorded):
  1. if `pdftotext` (poppler) is on PATH, use it (`-layout -enc UTF-8`);
  2. otherwise a small pure-Python reader: parse indirect objects, inflate
     FlateDecode content streams, decode literal/hex strings shown by Tj/TJ with
     basic positioning newlines.
Limits (never guessed):
  * no OCR: a page without a text layer yields nothing -> ok=False;
  * fonts without ToUnicode are decoded with WinAnsi/Latin-1; unmapped glyphs
    stay U+FFFD and are counted, so the caller can report low confidence;
  * page numbers are line markers in the extracted text (=== page N ===), not
    the original PDF layout; locators are line ranges of the extracted text.
"""
from __future__ import annotations

import os
import pathlib
import re
import shutil
import subprocess
import zlib

try:
    _WINANSI = [bytes([c]).decode("cp1252") for c in range(256)]
except Exception:  # pragma: no cover - very old Python
    _WINANSI = [chr(c) for c in range(256)]
_WINANSI[0x80] = "\u20ac"
_WINANSI[0x81] = "\ufffd"

_WS = b" \t\r\n\x0c\x00"
_REF_RE = re.compile(rb"(\d+)\s+(\d+)\s+obj\b(.*?)\bendobj\b", re.S)
_STREAM_RE = re.compile(rb"stream\r?\n(.*?)\r?\nendstream", re.S)
_CONTENTS_RE = re.compile(rb"/Contents\s*(?:(\d+)\s+\d+\s+R|\[([^\]]*)\])")
_REF_NUM_RE = re.compile(rb"(\d+)\s+\d+\s+R")
_PAGE_RE = re.compile(rb"/Type\s*/Page\b(?!s)")
_INLINE_IMAGE_RE = re.compile(rb"BI\b.*?\bID\b.*?\bEI\b", re.S)


def _decode_pdf_string(raw: bytes) -> str:
    """Decode a PDF literal string body (without the outer parentheses)."""
    out = bytearray()
    i = 0
    n = len(raw)
    while i < n:
        c = raw[i]
        if c == 0x5C and i + 1 < n:  # backslash
            nxt = raw[i + 1]
            if nxt in b"nrtbf":
                out.append({0x6E: 10, 0x72: 13, 0x74: 9, 0x62: 8, 0x66: 12}[nxt])
                i += 2
                continue
            if nxt in b"()\\":
                out.append(nxt)
                i += 2
                continue
            if nxt in b"\r\n":
                i += 2
                if nxt == 0x0D and i < n and raw[i] == 0x0A:
                    i += 1
                continue
            if 0x30 <= nxt <= 0x37:
                j = i + 1
                oct_digits = b""
                while j < n and len(oct_digits) < 3 and 0x30 <= raw[j] <= 0x37:
                    oct_digits += bytes([raw[j]])
                    j += 1
                try:
                    out.append(int(oct_digits, 8) & 0xFF)
                except ValueError:
                    pass
                i = j
                continue
            out.append(nxt)
            i += 2
            continue
        out.append(c)
        i += 1
    data = bytes(out)
    if data.startswith(b"\xfe\xff"):
        try:
            return data[2:].decode("utf-16-be", errors="replace")
        except Exception:  # noqa: BLE001
            return ""
    chars = []
    for b in data:
        ch = _WINANSI[b] if b < 256 else "\ufffd"
        chars.append(ch)
    return "".join(chars)


def _decode_hex_string(raw: bytes) -> str:
    h = re.sub(rb"[^0-9A-Fa-f]", b"", raw)
    if len(h) % 2:
        h += b"0"
    try:
        data = bytes.fromhex(h.decode("ascii"))
    except ValueError:
        return ""
    if data.startswith(b"\xfe\xff"):
        try:
            return data[2:].decode("utf-16-be", errors="replace")
        except Exception:  # noqa: BLE001
            return ""
    return "".join(_WINANSI[b] if b < 256 else "\ufffd" for b in data)


def _iter_literal_strings(data: bytes):
    """Yield (start, end, body) for balanced PDF literal strings."""
    i = 0
    n = len(data)
    while i < n:
        if data[i] != 0x28:  # (
            i += 1
            continue
        depth = 1
        j = i + 1
        while j < n and depth > 0:
            c = data[j]
            if c == 0x5C:
                j += 2
                continue
            if c == 0x28:
                depth += 1
            elif c == 0x29:
                depth -= 1
                if depth == 0:
                    break
            j += 1
        if depth == 0:
            yield i, j + 1, data[i + 1:j]
            i = j + 1
        else:
            break


_TJ_TOKEN_RE = re.compile(rb"""
    (?:\((?:\\.|[^\\()])*\))        # literal string
  | (?:<[0-9A-Fa-f\s]*>)            # hex string
  | (?:-?\d+(?:\.\d+)?)             # number (kerning)
""", re.X | re.S)


def _decode_tj_array(body: bytes) -> str:
    parts = []
    for m in _TJ_TOKEN_RE.finditer(body):
        tok = m.group(0)
        if tok.startswith(b"(") and tok.endswith(b")"):
            parts.append(_decode_pdf_string(tok[1:-1]))
        elif tok.startswith(b"<"):
            parts.append(_decode_hex_string(tok[1:-1]))
        else:
            try:
                if float(tok) < -180:
                    parts.append(" ")
            except ValueError:
                pass
    return "".join(parts)


def _content_text(data: bytes) -> str:
    data = _INLINE_IMAGE_RE.sub(b" ", data)
    out = []
    i = 0
    n = len(data)
    op_re = re.compile(rb"(Tj|TJ|Td|TD|T\*|Tm|ET|BT|'|\")")
    string_iter = list(_iter_literal_strings(data))
    str_idx = 0
    while i < n:
        # next literal string or operator
        m = op_re.search(data, i)
        while str_idx < len(string_iter) and string_iter[str_idx][0] < i:
            str_idx += 1
        next_str = string_iter[str_idx] if str_idx < len(string_iter) else None
        if next_str is None and m is None:
            break
        if next_str is not None and (m is None or next_str[0] < m.start()):
            start, end, body = next_str
            # look at the operator right after the string
            after = data[end:end + 24].lstrip()
            if after.startswith(b"Tj") or after.startswith(b"'"):
                out.append(_decode_pdf_string(body))
            elif after.startswith(b"TJ"):
                out.append(_decode_pdf_string(body))
            i = end
            str_idx += 1
            continue
        if m is None:
            break
        op = m.group(1)
        i = m.end()
        if op in (b"Td", b"TD", b"T*", b"ET", b"'", b'"', b"Tm"):
            # extract numbers around the operator to decide on a newline
            pre = data[max(0, m.start() - 60):m.start()]
            if op == b"T*":
                out.append("\n")
            elif op in (b"'", b'"'):
                out.append("\n")
            elif op in (b"Td", b"TD"):
                nums = re.findall(rb"-?\d+(?:\.\d+)?", pre)
                ty = nums[-1] if len(nums) >= 2 else b"0"
                try:
                    tyv = float(ty)
                except ValueError:
                    tyv = 0.0
                if abs(tyv) > 0.5:
                    out.append("\n")
            elif op == b"ET":
                out.append("\n")
        elif op == b"TJ":
            # find the [ ... ] before TJ
            pre = data[max(0, m.start() - 4000):m.start()]
            lb = pre.rfind(b"[")
            if lb >= 0:
                out.append(_decode_tj_array(pre[lb + 1:]))
    text = "".join(out)
    text = text.replace("\x00", "")
    lines = []
    for ln in text.splitlines():
        ln = re.sub(r"[ \t]+", " ", ln).strip()
        if ln:
            lines.append(ln)
        elif lines and lines[-1] != "":
            lines.append("")
    return "\n".join(lines).strip()


def _extract_pure(data: bytes, max_pages: int) -> dict:
    warnings = []
    objects = {}
    for m in _REF_RE.finditer(data):
        num = int(m.group(1))
        body = m.group(3)
        sm = _STREAM_RE.search(body)
        stream = None
        header = body
        if sm:
            header = body[:sm.start()]
            stream = sm.group(1)
        objects[num] = {"header": header, "stream": stream}
    if not objects:
        return {"ok": False, "method": "pure_python", "pages": 0, "chars": 0, "text": "",
                "warnings": ["no pdf objects parsed"]}

    def stream_text(num):
        obj = objects.get(num)
        if not obj or obj.get("stream") is None:
            return b""
        raw = obj["stream"]
        head = obj["header"]
        if b"FlateDecode" in head:
            try:
                return zlib.decompress(raw)
            except zlib.error:
                try:
                    return zlib.decompressobj(-15).decompress(raw)
                except zlib.error:
                    warnings.append("stream %d failed to inflate" % num)
                    return b""
        if b"Filter" in head:
            warnings.append("stream %d uses an unsupported filter" % num)
            return b""
        return raw

    page_nums = sorted(num for num, obj in objects.items()
                       if _PAGE_RE.search(obj["header"]))
    if not page_nums:
        # fallback: every text-bearing stream, in object order
        page_nums = sorted(num for num, obj in objects.items()
                           if obj.get("stream") is not None
                           and b"Tj" in (stream_text(num) or b"Tj")
                           or b"TJ" in (stream_text(num) or b"TJ"))
        page_nums = sorted(set(page_nums))
        if page_nums:
            warnings.append("no /Type /Page objects; used text streams in object order")
    pages_text = []
    for num in page_nums[:max_pages]:
        obj = objects[num]
        contents = []
        for cm in _CONTENTS_RE.finditer(obj["header"]):
            if cm.group(1):
                contents.append(int(cm.group(1)))
            else:
                contents.extend(int(x.group(1)) for x in _REF_NUM_RE.finditer(cm.group(2) or b""))
        if not contents and obj.get("stream") is not None:
            contents = [num]
        chunks = []
        for cnum in contents:
            raw = stream_text(cnum)
            if raw:
                chunks.append(_content_text(raw))
        page_text = "\n".join(c for c in chunks if c).strip()
        pages_text.append(page_text)
    text_parts = []
    for idx, pt in enumerate(pages_text, start=1):
        text_parts.append("=== page %d ===" % idx)
        if pt:
            text_parts.append(pt)
    text = "\n".join(text_parts).strip()
    return {"ok": True, "method": "pure_python", "pages": len(pages_text),
            "chars": len(text), "text": text, "warnings": warnings}


def _extract_pdftotext(exe: str, path: pathlib.Path, timeout_s: int) -> dict:
    try:
        proc = subprocess.run([exe, "-layout", "-enc", "UTF-8", str(path), "-"],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              timeout=timeout_s)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "method": "pdftotext", "pages": 0, "chars": 0, "text": "",
                "warnings": ["pdftotext failed: %s" % type(exc).__name__]}
    if proc.returncode != 0:
        return {"ok": False, "method": "pdftotext", "pages": 0, "chars": 0, "text": "",
                "warnings": ["pdftotext exit %d" % proc.returncode]}
    raw = proc.stdout.decode("utf-8", errors="replace")
    pages_raw = [p.strip() for p in raw.split("\f")]
    if pages_raw and not pages_raw[-1]:
        pages_raw = pages_raw[:-1]
    parts = []
    for i, p in enumerate(pages_raw, start=1):
        p = re.sub(r"[ \t]+\n", "\n", p).strip()
        parts.append("=== page %d ===" % i)
        if p:
            parts.append(p)
    text = "\n".join(parts).strip()
    return {"ok": True, "method": "pdftotext", "pages": len(pages_raw),
            "chars": len(text), "text": text, "warnings": []}


def extract_text(path, min_chars=200, max_pages=200, max_chars=1500000,
                 timeout_s=20) -> dict:
    """Extract text from a PDF file. Never raises; returns an honest record."""
    path = pathlib.Path(path)
    base = {"ok": False, "method": "none", "pages": 0, "chars": 0, "text": "",
            "warnings": [], "unmapped_ratio": 0.0}
    try:
        size = path.stat().st_size
    except OSError:
        base["warnings"].append("file missing")
        return base
    if size == 0 or size > 64 * 1024 * 1024:
        base["warnings"].append("pdf size %d out of supported range" % size)
        return base
    try:
        data = path.read_bytes()
    except OSError:
        base["warnings"].append("unreadable")
        return base
    if b"%PDF-" not in data[:1024]:
        base["warnings"].append("not a PDF header")
        return base
    result = None
    exe = shutil.which("pdftotext")
    if exe:
        result = _extract_pdftotext(exe, path, timeout_s)
    if not result or not result.get("ok") or result.get("chars", 0) < min_chars:
        pure = _extract_pure(data, max_pages)
        if pure.get("ok") and (not result or not result.get("ok")
                               or pure.get("chars", 0) > result.get("chars", 0)):
            if result and result.get("warnings"):
                pure.setdefault("warnings", []).extend(result["warnings"])
            result = pure
    if not result:
        base["warnings"].append("no extraction method succeeded")
        return base
    text = (result.get("text") or "")[:max_chars]
    chars = len(text)
    unmapped = text.count("\ufffd")
    ratio = round(unmapped / max(1, chars), 4)
    result.update({"text": text, "chars": chars, "unmapped_ratio": ratio})
    if chars < min_chars:
        result["ok"] = False
        result["warnings"] = list(result.get("warnings") or []) + [
            "extracted text below min_pdf_text_chars (%d)" % min_chars]
    elif ratio > 0.15:
        result["ok"] = False
        result["warnings"] = list(result.get("warnings") or []) + [
            "too many unmapped glyphs (%d)" % unmapped]
    result["text"] = result.get("text") or ""
    if not result.get("ok"):
        result["text"] = ""
    return result


def pages_of(text: str) -> int:
    return len(re.findall(r"^=== page \d+ ===$", str(text or ""), re.M))


def normalised_preview(text: str, limit: int = 300) -> str:
    return " ".join(str(text or "").split())[:limit]


if __name__ == "__main__":  # pragma: no cover - manual diagnostic
    import sys
    out = extract_text(sys.argv[1] if len(sys.argv) > 1 else "")
    print({k: v for k, v in out.items() if k != "text"})
