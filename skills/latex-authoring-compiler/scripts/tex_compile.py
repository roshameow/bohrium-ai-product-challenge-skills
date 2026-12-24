#!/usr/bin/env python3
"""tex_compile.py - honest LaTeX compilation: discover, run, parse, classify.

No fabricated software state:
  * if no TeX engine is present, the report says toolchain_unavailable and
    verified_by = static_structural_only, compiled = false;
  * if an engine exists, it is run with bounded timeout and the real return
    code, log and PDF magic bytes are recorded; errors are classified with the
    first error marked primary and subsequent errors marked as cascades.

Standard library only. Advisory: callers always exit 0.
"""
from __future__ import annotations

import hashlib
import os
import pathlib
import re
import shutil
import subprocess
import sys
import time

import texcore as C


def _probe_version(path, timeout_s):
    try:
        proc = subprocess.run([str(path), "--version"], stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, timeout=timeout_s)
        text = proc.stdout.decode("utf-8", errors="replace")
        first = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
        first = re.sub(r"/[^\s]*/([^/\s]+)", r"\1", first)
        return first[:120]
    except Exception:  # noqa: BLE001
        return ""


def detect_toolchain(policy, bin_dir=None, env=None):
    limits = policy.get("limits") or {}
    probe_timeout = int(limits.get("version_probe_timeout_s", 5))
    env = env or os.environ
    search_path = env.get("PATH", "")
    if bin_dir:
        search_path = str(bin_dir) + os.pathsep + search_path
    engines = {}
    searched = []
    for name in policy.get("engine_preference") or []:
        searched.append(name)
        path = shutil.which(name, path=search_path)
        if path:
            engines[name] = {"path": path, "found": True,
                             "version": _probe_version(path, probe_timeout)}
    bib_tools = {}
    for name in policy.get("bibliography_tools") or []:
        path = shutil.which(name, path=search_path)
        if path:
            bib_tools[name] = {"path": path, "found": True,
                               "version": _probe_version(path, probe_timeout)}
        else:
            bib_tools[name] = {"found": False}
    return {
        "searched": searched,
        "engines": engines,
        "bibliography_tools": bib_tools,
        "available": bool(engines),
        "search_path_entries": len(search_path.split(os.pathsep)) if search_path else 0,
    }


def choose_engine(analysis, toolchain, policy):
    engines = toolchain.get("engines") or {}
    if not engines:
        return None, "no engine found"
    hint_pref = policy.get("engine_by_package_hint") or {}
    hints = []
    for pkg in analysis.get("packages") or []:
        n = pkg.get("name")
        if n in hint_pref:
            hints.append(hint_pref[n])
    body = (analysis.get("main_text") or "") + (analysis.get("title") or "") + (analysis.get("abstract") or "")
    if C.is_cjk(body):
        hints += ["xelatex", "lualatex"]
    for h in hints:
        if h in engines:
            return h, "package/CJK hint -> %s" % h
    for name in policy.get("engine_preference") or []:
        if name in engines:
            return name, "preference order"
    return sorted(engines.keys())[0], "fallback"


def _read_limited(path, max_bytes):
    try:
        data = pathlib.Path(path).read_bytes()[:max_bytes]
        return data.decode("utf-8", errors="replace")
    except OSError:
        return ""


def _parse_log(log_text):
    """Parse a LaTeX .log into errors, warnings, packages."""
    errors = []
    warnings = {"undefined_references": [], "undefined_citations": [],
                "missing_packages": [], "missing_fonts": [], "other": []}
    lines = log_text.splitlines()
    covered = set()
    file_line_re = re.compile(r"^(.+?\.(?:tex|sty|cls|def|ltx|bbl|aux)):(\d+):\s*(.+)$")
    bang_re = re.compile(r"^!\s*(.+)$")
    l_re = re.compile(r"^l\.(\d+)\s*(.*)$")
    for i, line in enumerate(lines):
        m = file_line_re.match(line)
        if m and not line.startswith(("(", "Package:", "LaTeX", "Document")):
            msg = m.group(3).strip()
            if any(k in msg for k in ("Error", "Undefined", "Missing", "Runaway", "Extra",
                                      "Illegal", "Emergency", "File `", "Environment",
                                      "Command", "Paragraph ended", "Not allowed")):
                errors.append({"file": pathlib.PurePosixPath(m.group(1).replace("\\", "/")).name,
                               "line": int(m.group(2)), "message": msg[:300],
                               "raw": line[:300]})
                covered.add(i)
                continue
        b = bang_re.match(line)
        if b:
            msg = b.group(1).strip()
            ln = None
            src = ""
            for j in range(i + 1, min(i + 8, len(lines))):
                lm = l_re.match(lines[j])
                if lm:
                    ln = int(lm.group(1))
                    src = lm.group(2).strip()[:120]
                    break
            errors.append({"file": None, "line": ln, "message": msg[:300],
                           "raw": line[:300], "source_line": src})
            covered.add(i)
    # warnings
    for m in re.finditer(r"LaTeX Warning: Reference `([^']+)' on page \S+ undefined", log_text):
        if m.group(1) not in warnings["undefined_references"]:
            warnings["undefined_references"].append(m.group(1))
    for m in re.finditer(r"LaTeX Warning: Citation `([^']+)' on page \S+ undefined", log_text):
        if m.group(1) not in warnings["undefined_citations"]:
            warnings["undefined_citations"].append(m.group(1))
    for m in re.finditer(r"Package ([A-Za-z0-9_\-]+) Warning: ([^\n]+)", log_text):
        msg = (m.group(1) + ": " + m.group(2)).strip()
        if len(warnings["other"]) < 100:
            warnings["other"].append(msg[:240])
    for m in re.finditer(r"File `([^']+\.sty)' not found", log_text):
        if m.group(1) not in warnings["missing_packages"]:
            warnings["missing_packages"].append(m.group(1))
    for m in re.finditer(r"File `([^']+\.cls)' not found", log_text):
        if m.group(1) not in warnings["missing_packages"]:
            warnings["missing_packages"].append(m.group(1))
    for m in re.finditer(r"File `([^']+\.def)' not found|Font \\?([^ ]+) not loadable|Cannot find font", log_text):
        warnings["missing_fonts"].append(m.group(0)[:120])
    packages = []
    seen = set()
    for m in re.finditer(r"^Package: ([A-Za-z0-9_\-]+) (\S+)", log_text, re.M):
        key = m.group(1)
        if key not in seen:
            seen.add(key)
            packages.append({"name": key, "version": m.group(2)})
    doc_class = None
    m = re.search(r"^Document Class: (\S+) (\S+)", log_text, re.M)
    if m:
        doc_class = {"name": m.group(1), "version": m.group(2)}
    rerun = bool(re.search(r"Rerun to get|There were undefined references|Label\(s\) may have changed", log_text))
    return {"errors": errors, "warnings": warnings, "packages": packages,
            "documentclass": doc_class, "rerun_requested": rerun}


def _classify_errors(errors, policy):
    rules = policy.get("compile_error_rules") or []
    classes = []
    for err in errors:
        msg = (err.get("message") or "") + " " + (err.get("raw") or "")
        cls = "other"
        for name, pattern in rules:
            try:
                if re.search(pattern, msg):
                    cls = name
                    break
            except re.error:
                continue
        err["class"] = cls
        classes.append(cls)
    counts = {}
    for c in classes:
        counts[c] = counts.get(c, 0) + 1
    for i, err in enumerate(errors):
        err["primary"] = (i == 0)
        err["cascade"] = i > 0
        if i > 0:
            err["cascade_of"] = errors[0].get("class", "first_error")
    primary = errors[0] if errors else None
    return {"errors": errors, "error_classes": counts, "primary_error": primary}


def _compile_command(engine, exe, main_rel, compile_dir):
    if engine in ("pdflatex", "xelatex", "lualatex"):
        return [exe, "-interaction=nonstopmode", "-halt-on-error",
                "-file-line-error", "-output-directory", str(compile_dir), main_rel]
    if engine == "latexmk":
        flag = "-pdf"
        return [exe, flag, "-interaction=nonstopmode", "-halt-on-error",
                "-file-line-error", "-cd", main_rel]
    if engine == "tectonic":
        return [exe, "--outdir", str(compile_dir), main_rel]
    return [exe, main_rel]


def _run(cmd, cwd, timeout_s, max_stdout):
    try:
        proc = subprocess.run(cmd, cwd=str(cwd), stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, timeout=timeout_s)
        out = proc.stdout.decode("utf-8", errors="replace")[:max_stdout]
        err = proc.stderr.decode("utf-8", errors="replace")[:max_stdout]
        return {"returncode": proc.returncode, "stdout": out, "stderr": err,
                "timed_out": False}
    except subprocess.TimeoutExpired as exc:
        out = (exc.stdout or b"").decode("utf-8", errors="replace")[:max_stdout] if isinstance(exc.stdout, bytes) else str(exc.stdout or "")[:max_stdout]
        err = (exc.stderr or b"").decode("utf-8", errors="replace")[:max_stdout] if isinstance(exc.stderr, bytes) else str(exc.stderr or "")[:max_stdout]
        return {"returncode": -9, "stdout": out, "stderr": err, "timed_out": True}
    except Exception as exc:  # noqa: BLE001
        return {"returncode": -1, "stdout": "", "stderr": "%s: %s" % (type(exc).__name__, exc),
                "timed_out": False}


def compile_manuscript(manuscript_root, input_root, work_dir, policy, analysis,
                       bin_dir=None, compile_root=None):
    limits = policy.get("limits") or {}
    timeout_s = int(limits.get("compile_timeout_s", 60))
    total_budget = int(limits.get("compile_total_budget_s", 150))
    max_passes = int(limits.get("max_compile_passes", 3))
    max_log = int(limits.get("max_log_bytes", 1000000))
    max_stdout = int(limits.get("max_stdout_chars", 20000))
    manuscript_root = pathlib.Path(manuscript_root)
    work_dir = pathlib.Path(work_dir)
    compile_root = pathlib.Path(compile_root) if compile_root else (work_dir / "compile")
    decisions = []

    tc = detect_toolchain(policy, bin_dir=bin_dir)
    base = {
        "status": "not_attempted",
        "available": tc["available"],
        "engine": None,
        "engine_version": None,
        "toolchain": {
            "searched": tc["searched"],
            "found": {k: v.get("version", "") for k, v in tc["engines"].items()},
            "bibliography_tools": {k: v.get("version", "") if v.get("found") else None
                                   for k, v in tc["bibliography_tools"].items()},
            "available": tc["available"],
        },
        "attempted": False,
        "compiled": False,
        "claims_compiled_pdf": False,
        "verified_by": "static_structural_only",
        "pdf": None,
        "passes": [],
        "bibliography_tool_run": None,
        "errors": [],
        "error_classes": {},
        "primary_error": None,
        "warnings": {"undefined_references": [], "undefined_citations": [],
                     "missing_packages": [], "missing_fonts": [], "other": [], "count": 0},
        "packages_from_log": [],
        "documentclass_from_log": None,
        "log_excerpt": "",
        "stdout_excerpt": "",
        "stderr_excerpt": "",
        "reproducibility": {},
        "decisions": decisions,
        "note": "",
    }

    main_rel = analysis.get("main_file")
    if not main_rel or not (manuscript_root / main_rel).is_file():
        base["note"] = "no readable manuscript main file; compile not attempted"
        base["decisions"].append(C.decision(
            "COMPILE_NOT_ATTEMPTED", "compile.status", "no_manuscript",
            "main .tex present", "no main .tex; compile not attempted", "minor"))
        return base
    if not tc["available"]:
        base["status"] = "toolchain_unavailable"
        base["note"] = ("No TeX engine found on PATH (%s). Structural/static checks only; "
                        "no PDF was produced or claimed." % ", ".join(tc["searched"]))
        base["decisions"].append(C.decision(
            "TOOLCHAIN_UNAVAILABLE", "compile.toolchain", tc["searched"],
            "any engine in %s on PATH" % ",".join(tc["searched"]),
            "toolchain discovery found no TeX engine; static structural verification only",
            "minor"))
        return base

    engine, reason = choose_engine(analysis, tc, policy)
    exe = tc["engines"][engine]["path"]
    engine_version = tc["engines"][engine].get("version", "")
    base["engine"] = engine
    base["engine_version"] = engine_version
    base["attempted"] = True

    # prepare a clean compile copy (manuscript text + template + graphics from input)
    if compile_root.exists():
        shutil.rmtree(compile_root, ignore_errors=True)
    compile_root.mkdir(parents=True, exist_ok=True)
    for p in sorted(manuscript_root.rglob("*")):
        if p.is_file() and p.suffix.lower() in (".tex", ".bib", ".cls", ".sty", ".bst"):
            rel = p.relative_to(manuscript_root)
            dest = compile_root / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(p, dest)
    if input_root is not None and pathlib.Path(input_root).is_dir():
        for p in sorted(pathlib.Path(input_root).rglob("*")):
            if p.is_file() and p.suffix.lower() in (".png", ".jpg", ".jpeg", ".pdf", ".eps", ".svg", ".bib", ".cls", ".sty", ".bst"):
                rel = p.relative_to(input_root)
                dest = compile_root / rel
                if not dest.exists():
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(p, dest)

    start_t = time.monotonic()
    passes = []
    bibli_tool_run = None
    final_rc = 0
    last_log = ""
    last_stdout = ""
    last_stderr = ""
    timed_out = False
    main_stem = pathlib.Path(main_rel).stem
    need_bib = any(c.get("command") not in ("nocite",) for c in analysis.get("citations") or [])
    has_biblatex = any(p.get("name") == "biblatex" for p in analysis.get("packages") or [])

    def _log_path():
        p = compile_root / (main_stem + ".log")
        if p.is_file():
            return p
        logs = sorted(compile_root.rglob("*.log"))
        return logs[0] if logs else p

    def _pdf_path():
        p = compile_root / (main_stem + ".pdf")
        if p.is_file():
            return p
        pdfs = sorted(compile_root.rglob("*.pdf"))
        return pdfs[0] if pdfs else p

    def _remaining():
        return total_budget - (time.monotonic() - start_t)

    if engine in ("latexmk", "tectonic"):
        cmd = _compile_command(engine, exe, main_rel, compile_root)
        res = _run(cmd, compile_root, min(timeout_s, max(1, int(_remaining()))), max_stdout)
        final_rc = res["returncode"]
        timed_out = res["timed_out"]
        last_stdout, last_stderr = res["stdout"], res["stderr"]
        last_log = _read_limited(_log_path(), max_log)
        parsed = _parse_log(last_log)
        passes.append({"pass": 1, "returncode": final_rc,
                       "timed_out": timed_out, "errors": len(parsed["errors"]),
                       "warnings": len(parsed["warnings"]["other"]),
                       "rerun_requested": parsed["rerun_requested"]})
    else:
        rerun_prev = False
        for pass_no in range(1, max_passes + 1):
            remaining = int(_remaining())
            if remaining <= 0:
                timed_out = True
                break
            cmd = _compile_command(engine, exe, main_rel, compile_root)
            res = _run(cmd, compile_root, min(timeout_s, remaining), max_stdout)
            final_rc = res["returncode"]
            timed_out = res["timed_out"]
            last_stdout, last_stderr = res["stdout"], res["stderr"]
            last_log = _read_limited(_log_path(), max_log)
            parsed = _parse_log(last_log)
            passes.append({"pass": pass_no, "returncode": final_rc,
                           "timed_out": timed_out, "errors": len(parsed["errors"]),
                           "warnings": len(parsed["warnings"]["other"]),
                           "rerun_requested": parsed["rerun_requested"]})
            if final_rc != 0 or timed_out:
                break
            # bibliography pass after first successful pass
            if pass_no == 1 and need_bib:
                aux_text = _read_limited(compile_root / (main_stem + ".aux"), 400000)
                if has_biblatex and tc["bibliography_tools"].get("biber", {}).get("found"):
                    bcmd = [tc["bibliography_tools"]["biber"]["path"], main_stem]
                    bres = _run(bcmd, compile_root, min(timeout_s, 60), max_stdout)
                    bibli_tool_run = {"tool": "biber", "returncode": bres["returncode"],
                                      "timed_out": bres["timed_out"],
                                      "stderr_excerpt": bres["stderr"][:500]}
                elif (not has_biblatex) and tc["bibliography_tools"].get("bibtex", {}).get("found") \
                        and ("\\bibdata" in aux_text or "\\citation" in aux_text):
                    bcmd = [tc["bibliography_tools"]["bibtex"]["path"], main_stem]
                    bres = _run(bcmd, compile_root, min(timeout_s, 60), max_stdout)
                    bibli_tool_run = {"tool": "bibtex", "returncode": bres["returncode"],
                                      "timed_out": bres["timed_out"],
                                      "stdout_excerpt": bres["stdout"][:500]}
                elif need_bib:
                    bibli_tool_run = {"tool": "biber" if has_biblatex else "bibtex",
                                      "returncode": None, "missing": True,
                                      "note": "bibliography tool not found on PATH"}
            if pass_no >= max_passes:
                break
            # rerun if requested or first pass always reruns once for refs
            if pass_no == 1 or parsed["rerun_requested"] or rerun_prev:
                rerun_prev = parsed["rerun_requested"]
                continue
            break

    log_info = _parse_log(last_log)
    classified = _classify_errors(log_info["errors"][:100], policy)
    base["errors"] = classified["errors"]
    base["error_classes"] = classified["error_classes"]
    base["primary_error"] = classified["primary_error"]
    warnings = log_info["warnings"]
    warnings["count"] = len(warnings["other"]) + len(warnings["undefined_references"]) + len(warnings["undefined_citations"])
    base["warnings"] = warnings
    base["passes"] = passes
    base["bibliography_tool_run"] = bibli_tool_run
    base["packages_from_log"] = log_info["packages"]
    base["documentclass_from_log"] = log_info["documentclass"]
    base["log_excerpt"] = last_log[-4000:] if last_log else ""
    base["stdout_excerpt"] = last_stdout[-2000:] if last_stdout else ""
    base["stderr_excerpt"] = last_stderr[-1000:] if last_stderr else ""

    pdf_path = _pdf_path()
    magic_ok = False
    pdf_info = None
    if pdf_path.is_file():
        try:
            head = pdf_path.read_bytes()[:5]
            magic_ok = head.startswith(b"%PDF-")
            data = pdf_path.read_bytes()
            pdf_info = {"path": "work/compile/%s" % pdf_path.name if compile_root.name == "compile" else pdf_path.name,
                        "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(),
                        "magic_ok": magic_ok}
        except OSError:
            pdf_info = None
    compiled = (final_rc == 0 and not timed_out and magic_ok and pdf_info is not None
                and not classified["errors"])
    base["compiled"] = bool(compiled)
    base["claims_compiled_pdf"] = bool(compiled)
    base["pdf"] = pdf_info
    if compiled:
        base["status"] = "compiled"
        base["verified_by"] = "real_tex_compilation"
        base["note"] = "TeX engine ran to completion; PDF magic bytes verified in work/compile"
        base["decisions"].append(C.decision(
            "COMPILED", "compile.status", {"engine": engine, "passes": len(passes)},
            "returncode==0 and PDF magic ok",
            "compiled with %s in %d pass(es)" % (engine, len(passes)), "info"))
    else:
        base["status"] = "compile_failed"
        base["verified_by"] = "real_tex_compilation_attempt"
        base["note"] = ("TeX engine ran but compilation did not complete cleanly; "
                        "first error classified as %s" %
                        (classified["primary_error"] or {}).get("class", "unknown"))
        base["decisions"].append(C.decision(
            "COMPILE_FAILED", "compile.status",
            {"returncode": final_rc, "timed_out": timed_out,
             "errors": len(classified["errors"]),
             "primary_class": (classified["primary_error"] or {}).get("class")},
            "returncode==0 and 0 errors and PDF magic ok",
            "compile attempt failed; see errors with primary/cascade classification", "major"))

    base["reproducibility"] = {
        "engine": engine,
        "engine_version": engine_version,
        "command": ([engine, "-interaction=nonstopmode", "-halt-on-error",
                     "-file-line-error", main_rel] if engine in ("pdflatex", "xelatex", "lualatex")
                    else [engine, main_rel]),
        "passes": len(passes),
        "bibliography_tool": (bibli_tool_run or {}).get("tool"),
        "documentclass": (analysis.get("documentclass") or {}).get("name"),
        "packages": [p["name"] for p in log_info["packages"]],
        "platform": sys.platform,
        "log_sha256": hashlib.sha256(last_log.encode("utf-8")).hexdigest() if last_log else None,
        "note": "Re-run the recorded command in /app/work/compile with the same TeX distribution; package versions are listed in packages_from_log.",
    }
    return base


def compile_honesty_check(compile_report, policy):
    """Build the K01 check record from the compile report (always attributed)."""
    catalog = {c["check_id"]: c for c in (policy.get("check_catalog") or [])}
    status = compile_report.get("status")
    issues = []
    obs = {
        "status": status,
        "available": compile_report.get("available"),
        "engine": compile_report.get("engine"),
        "compiled": compile_report.get("compiled"),
        "claims_compiled_pdf": compile_report.get("claims_compiled_pdf"),
        "verified_by": compile_report.get("verified_by"),
    }
    if status == "compiled":
        if not compile_report.get("pdf") or not compile_report["pdf"].get("magic_ok"):
            issues.append({
                "message": "status compiled but PDF magic bytes were not verified",
                "severity": "major", "locations": [],
                "basis": C.basis("compile.pdf_magic", False, "PDF starts with %PDF-"),
            })
    elif status == "toolchain_unavailable":
        if compile_report.get("claims_compiled_pdf") or compile_report.get("compiled"):
            issues.append({
                "message": "toolchain_unavailable but result claims a compiled PDF",
                "severity": "critical", "locations": [],
                "basis": C.basis("compile.claims_compiled_pdf", True, False),
            })
    elif status == "compile_failed":
        primary = compile_report.get("primary_error") or {}
        issues.append({
            "message": "compilation failed: %s at %s:%s"
                       % (primary.get("message", "unknown error"),
                          primary.get("file"), primary.get("line")),
            "severity": "major",
            "locations": ([{"file": primary.get("file"), "line": primary.get("line")}]
                          if primary.get("file") or primary.get("line") else []),
            "basis": C.basis("compile.status", status, "compiled or toolchain_unavailable"),
            "suggestion": "fix the primary error first; cascade errors are listed in compile-report.json",
        })
    elif status == "not_attempted":
        issues.append({
            "message": "compile not attempted because no manuscript main file was available",
            "severity": "minor", "locations": [],
            "basis": C.basis("compile.status", status, "manuscript main file"),
        })
    check_status = "pass"
    if any(i["severity"] == "critical" for i in issues):
        check_status = "review"
    elif status == "compile_failed":
        check_status = "review"
    elif status == "not_attempted":
        check_status = "abstain"
    return {
        "check_id": "K01",
        "name": "compile_honesty",
        "requirement": catalog.get("K01", {}).get("requirement", ""),
        "severity": "major",
        "status": check_status,
        "observed": obs,
        "expected": "measured compile status (compiled / compile_failed / toolchain_unavailable / not_attempted) with no fabricated PDF claim",
        "limit": "compiled iff engine returncode==0 and PDF magic ok",
        "basis": C.basis("compile.status", status, "compiled or toolchain_unavailable"),
        "issues": issues,
    }
