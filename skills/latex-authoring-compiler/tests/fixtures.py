#!/usr/bin/env python3
"""fixtures.py - synthetic, deterministic test inputs for the LaTeX skill.

All content here is synthetic and explicitly illustrative: it is NOT an official
case and does not reproduce any real paper. Fixtures are generated on disk under
a temporary directory by the self-test suites.
"""
from __future__ import annotations

import json
import os
import pathlib

DEFAULT_CONTRACT = {
    "case_id": "original case identifier",
    "manuscript": "editable .tex manuscript path",
    "provenance": "unit to source locator bindings",
    "compile": "measured compile status and reproducibility record",
    "changes": "change records",
    "uncertainties": "explicit uncertainties",
    "status": "honest status",
    "reviewer_notes": "free-form reviewer notes",
}


def _write(path, text):
    p = pathlib.Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


def _json(path, obj):
    _write(path, json.dumps(obj, ensure_ascii=False, indent=2) + "\n")


def write_valid_case(root):
    root = pathlib.Path(root)
    _json(root / "case.json", {
        "case_id": "T-VALID",
        "task": "Validate the synthetic LaTeX manuscript; every numeric value must remain traceable to material.json.",
        "required_fields": ["title", "author", "abstract", "keywords"],
        "required_sections": ["Introduction", "Methods", "Conclusion"],
        "output_contract": DEFAULT_CONTRACT,
    })
    _write(root / "task.md", "# Task\n\nValidate the manuscript and report honestly.\n")
    _json(root / "material.json", {
        "title": "Synthetic Valid Manuscript",
        "authors": ["Test Author"],
        "abstract": "This synthetic abstract reports a measured value of 12.5 units for the valid fixture.",
        "keywords": ["synthetic", "test"],
        "sections": [
            {"heading": "Introduction", "paragraphs": [
                "The synthetic sample produced a measured value of 12.5 units in the valid fixture.",
                "The background paragraph supports the deterministic structural check."]},
            {"heading": "Methods", "paragraphs": [
                "We applied a deterministic checker to validate labels and citations.",
                "Equation records the measured value of 12.5 units.",
                "Figure shows the synthetic fixture overview."]},
            {"heading": "Conclusion", "paragraphs": [
                "The deterministic checker completed on the synthetic fixture."]},
        ],
    })
    _write(root / "references.bib", "@article{ref2024,\n"
           "  author = {Doe, J.},\n"
           "  title = {Synthetic Validation Study},\n"
           "  year = {2024},\n"
           "  journal = {Journal of Synthetic Tests}\n"
           "}\n")
    _write(root / "figures" / "fig.eps",
           "%!PS-Adobe-3.0 EPSF-3.0\n%%BoundingBox: 0 0 80 30\n"
           "newpath 2 2 moveto 78 2 lineto 78 28 lineto 2 28 lineto closepath stroke\nshowpage\n")
    _write(root / "manuscript.tex", r"""\documentclass{article}
\usepackage{amsmath}
\usepackage{graphicx}
\title{Synthetic Valid Manuscript}
\author{Test Author}
\keywords{synthetic, test}
\begin{document}
\maketitle
\begin{abstract}
This synthetic abstract reports a measured value of 12.5 units for the valid fixture.
\end{abstract}
\section{Introduction}
\label{sec:intro}
The synthetic sample produced a measured value of 12.5 units in the valid fixture.
\subsection{Background}
The background paragraph supports the deterministic structural check.
\section{Methods}
\label{sec:methods}
We applied a deterministic checker to validate labels and citations~\cite{ref2024}.
\begin{equation}
\label{eq:val}
v = 12.5
\end{equation}
Equation~\ref{eq:val} records the measured value of 12.5 units.
\begin{figure}[htbp]
\centering
\includegraphics{figures/fig.eps}
\caption{Figure shows the synthetic fixture overview.}
\label{fig:one}
\end{figure}
Figure~\ref{fig:one} shows the synthetic fixture overview.
\section{Conclusion}
\label{sec:conclusion}
The deterministic checker completed on the synthetic fixture.
\bibliographystyle{plain}
\bibliography{references}
\end{document}
""")
    return root


def write_defect_case(root):
    """All required fields/sections present, but many review-level defects."""
    root = pathlib.Path(root)
    _json(root / "case.json", {
        "case_id": "T-DEFECT",
        "task": "Repair the defective synthetic LaTeX draft.",
        "required_fields": ["title", "author", "abstract"],
        "required_sections": ["Introduction", "Methods", "Conclusion"],
        "output_contract": DEFAULT_CONTRACT,
    })
    _write(root / "task.md", "# Task\n\nRepair the synthetic draft.\n")
    _json(root / "material.json", {
        "title": "Synthetic Defect Source",
        "sections": [
            {"heading": "Introduction", "paragraphs": [
                "The synthetic sample was prepared at 25 C and measured three times."]},
            {"heading": "Methods", "paragraphs": [
                "We applied a deterministic checker to validate labels and citations."]},
            {"heading": "Conclusion", "paragraphs": [
                "The synthetic checker completed the repair."]},
        ],
    })
    _write(root / "references.bib", "@article{li2023,\n"
           "  author = {Li, Y.},\n"
           "  title = {Provenance in Scientific Manuscripts}\n"
           "}\n")
    _write(root / "manuscript.tex", r"""\documentclass{article}
\usepackage{graphicx}
\title{Synthetic Defect Manuscript}
\author{Test Author}
\begin{document}
\maketitle
\begin{abstract}
Synthetic abstract for the defect fixture.
\end{abstract}
\section{Introduction}
\label{sec:intro}
The synthetic sample was prepared at 25 C and measured three times.
An unsupported value 77.7 appears here~\ref{sec:missing}.
\begin{itemize}
\item First item
\section{Methods}
\label{sec:methods}
We applied a deterministic checker to validate labels and citations~\cite{li2023}.
Another claim cites a missing key~\cite{ghost2020}.
\label{eq:dup}
\begin{equation}
a = b + c
\label{eq:dup}
\end{equation}
We see TODO here and an unmatched math delimiter $x + 1.
\subsubsection{Deep subsection}
This heading skips a level.
\begin{figure}[htbp]
\centering
\includegraphics{figures/missing.png}
\end{figure}
\begin{table}[htbp]
\centering
\begin{tabular}{lc}
A & 42 \\
\end{tabular}
\end{table}
\section{Conclusion}
\label{sec:conclusion}
The synthetic checker completed the repair.
\bibliographystyle{plain}
\bibliography{references}
\end{document}
""")
    return root


def write_missing_case(root):
    """Missing required abstract and required section -> critical abstentions."""
    root = pathlib.Path(root)
    _json(root / "case.json", {
        "case_id": "T-MISSING",
        "task": "Complete the synthetic draft; must include an abstract and the required sections.",
        "required_fields": ["title", "author", "abstract"],
        "required_sections": ["Introduction", "Conclusion"],
        "output_contract": DEFAULT_CONTRACT,
    })
    _write(root / "task.md", "# Task\n\nThe final manuscript must include an abstract and the required sections.\n")
    _json(root / "material.json", {
        "title": "Synthetic Missing Element Draft",
        "sections": [
            {"heading": "Introduction", "paragraphs": [
                "The synthetic draft contains an introduction paragraph with a value of 7."]},
        ],
    })
    _write(root / "manuscript.tex", r"""\documentclass{article}
\title{Synthetic Missing Element Draft}
\author{Test Author}
\begin{document}
\maketitle
\section{Introduction}
\label{sec:intro}
The synthetic draft contains an introduction paragraph with a value of 7.
\end{document}
""")
    return root


def write_materials_case(root, n_sections=3, paragraphs_per_section=2):
    """Input with no .tex; material.json must be assembled into an editable manuscript."""
    root = pathlib.Path(root)
    sections = []
    for s in range(n_sections):
        paras = []
        for p in range(paragraphs_per_section):
            paras.append("Synthetic material paragraph %d.%d reports value %d for the assembly fixture."
                         % (s + 1, p + 1, 10 + s * paragraphs_per_section + p))
        sections.append({"heading": "Section %d" % (s + 1), "paragraphs": paras})
    _json(root / "case.json", {
        "case_id": "T-MATERIAL",
        "task": "Assemble an editable LaTeX manuscript from material.json and keep provenance.",
        "required_fields": ["title", "author", "abstract"],
        "required_sections": ["Section 1", "Section %d" % n_sections],
        "output_contract": DEFAULT_CONTRACT,
    })
    _write(root / "task.md", "# Task\n\nAssemble the manuscript from the supplied material.\n")
    _json(root / "material.json", {
        "title": "Synthetic Assembled Manuscript",
        "authors": ["Assembly Author"],
        "abstract": "This synthetic abstract summarises the assembly fixture with value 10.",
        "keywords": ["assembly", "fixture"],
        "sections": sections,
    })
    return root


def write_scale_case(root, n_sections=6, paragraphs_per_section=5):
    """~3x the shipped example: 30 paragraphs across 6 sections with refs/cites."""
    return write_materials_case(root, n_sections=n_sections,
                                paragraphs_per_section=paragraphs_per_section)


def write_fake_toolchain(root, mode="success"):
    """Create a fake TeX toolchain (test double) in a temp bin directory."""
    root = pathlib.Path(root)
    bindir = root / "bin"
    bindir.mkdir(parents=True, exist_ok=True)
    script = """#!/bin/sh
if [ "$1" = "--version" ]; then
  echo "pdfTeX 3.141592653 (synthetic test double)"
  exit 0
fi
prev=""
outdir="."
main=""
for a in "$@"; do
  if [ "$prev" = "-output-directory" ]; then outdir="$a"; prev=""; continue; fi
  if [ "$a" = "-output-directory" ]; then prev="-output-directory"; continue; fi
  main="$a"
done
base=$(basename "$main" .tex)
mkdir -p "$outdir"
if [ "$MODE" = "fail" ]; then
  printf '! Undefined control sequence.\\nl.3 \\\\badcmd\\n' > "$outdir/$base.log"
  echo "This is synthetic failure output" >&2
  exit 1
fi
printf 'Document Class: article 2020/01/01 v1.4\\nPackage: amsmath 2020/01/01\\nOutput written on %s.pdf (1 page).\\n' "$base" > "$outdir/$base.log"
printf '\\\\relax\\n' > "$outdir/$base.aux"
printf '%%PDF-1.4\\n%% synthetic test double pdf\\n%%%%EOF\\n' > "$outdir/$base.pdf"
exit 0
"""
    for name in ("pdflatex", "xelatex", "lualatex", "bibtex", "biber"):
        p = bindir / name
        p.write_text(script, encoding="utf-8")
        os.chmod(p, 0o755)
    (bindir / "mode").write_text(mode, encoding="utf-8")
    # inject MODE into scripts by wrapping env in each script
    for name in ("pdflatex", "xelatex", "lualatex", "bibtex", "biber"):
        p = bindir / name
        body = p.read_text(encoding="utf-8").replace(
            "#!/bin/sh\n", "#!/bin/sh\nexport MODE=%s\n" % mode, 1)
        p.write_text(body, encoding="utf-8")
        os.chmod(p, 0o755)
    return bindir

def write_minimal_pdf(path, sentences):
    """Write a tiny deterministic one-page PDF with a real text layer."""
    content = ["BT /F1 12 Tf 72 720 Td"]
    first = True
    for sent in sentences:
        esc = str(sent).replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        if first:
            content.append("(%s) Tj" % esc)
            first = False
        else:
            content.append("0 -16 Td (%s) Tj" % esc)
    content.append("ET")
    stream = "\n".join(content).encode("latin-1")
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objs, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
    xref_pos = len(out)
    out += b"xref\n0 %d\n" % (len(objs) + 1)
    out += b"0000000000 65535 f \n"
    for off in offsets:
        out += b"%010d 00000 n \n" % off
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref_pos)
    p = pathlib.Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(bytes(out))
    return p


def write_pdf_case(root):
    """Input whose only material is a supplied PDF paper (no .tex manuscript)."""
    root = pathlib.Path(root)
    _json(root / "case.json", {
        "case_id": "T-PDF",
        "task": "Write a LaTeX manuscript from the supplied paper PDF.",
        "output_contract": DEFAULT_CONTRACT,
    })
    _write(root / "task.md", "# Task\n\nWrite a LaTeX manuscript from the supplied paper PDF.\n")
    write_minimal_pdf(root / "paper.pdf", [
        "Abstract",
        "We report a measured score of 42.7 on 512 synthetic papers.",
        "1 Introduction",
        "Scientific summarisation requires long context models and evaluation on 512 papers.",
        "2 Methods",
        "We train a 12-layer transformer with 8 heads and a window of 64 tokens.",
        "3 Results",
        "Sparse attention reaches 43.1 on the same benchmark of 512 papers.",
        "4 Conclusion",
        "Sparse attention is efficient on long synthetic inputs.",
    ])
    return root
