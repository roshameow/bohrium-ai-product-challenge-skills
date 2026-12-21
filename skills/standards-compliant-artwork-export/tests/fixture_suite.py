# -*- coding: utf-8 -*-
"""Text-only fixture definitions for the artwork-export verification suite.

Every fixture is *generated* from source strings below (no binary files live in
the package).  Each case carries the exact preflight outcome the suite asserts.
"""

# ------------------------------------------------------------------ scripts --
S_BANDS = r'''
import numpy as np
import matplotlib.pyplot as plt


def make_figure():
    rng = np.random.default_rng(7)
    x = np.linspace(0, 10, 200)
    fig, ax = plt.subplots(figsize=(6.4, 4.2))
    for i, colour in enumerate(("tab:blue", "tab:red")):
        y = np.sin(x + i) + 0.1 * rng.normal(size=x.size)
        ax.plot(x, y, lw=0.4, color=colour, label="series %d" % i)
        ax.fill_between(x, y - 0.2, y + 0.2, color=colour, alpha=0.18, lw=0)
    ax.grid(True, lw=0.15, ls="--", color="0.6")
    ax.set_xlabel("time (s)")
    ax.set_ylabel("signal (a.u.)")
    ax.legend(loc="lower left", framealpha=0.6)
    fig.tight_layout()
    return fig
'''

S_IMSHOW = r'''
import numpy as np
import matplotlib.pyplot as plt


def make_figure():
    rng = np.random.default_rng(11)
    data = rng.random((300, 300))
    fig, ax = plt.subplots(figsize=(6.4, 4.2))
    im = ax.imshow(data, cmap="viridis", interpolation="nearest")
    fig.colorbar(im, ax=ax, label="intensity")
    ax.set_title("Map")
    ax.set_xlabel("x")
    ax.set_ylabel("y")
    fig.tight_layout()
    return fig
'''

S_RCPARAMS = r'''
import numpy as np
import matplotlib
import matplotlib.pyplot as plt

# A deliberately hostile import-time configuration: tight bbox on save, a tiny
# savefig dpi, and Type 3 fonts. The exporter must override all of these.
matplotlib.rcParams.update({
    "savefig.bbox": "tight",
    "savefig.dpi": 50,
    "figure.dpi": 50,
    "pdf.fonttype": 3,
    "ps.fonttype": 3,
})


def make_figure():
    rng = np.random.default_rng(5)
    x = np.arange(1, 9)
    fig, ax = plt.subplots(figsize=(6.4, 4.2))
    ax.bar(x, rng.random(8), edgecolor="black", linewidth=0.12, width=0.6,
           label="bars")
    ax.errorbar(x, rng.random(8), yerr=0.1, lw=0.2, elinewidth=0.15,
                capsize=2, capthick=0.1, label="err")
    ax.plot(x, rng.random(8), lw=0.1, marker="o", markersize=3,
            markeredgewidth=0.1, label="line")
    ax.fill_between(x, 0, rng.random(8), alpha=0.3, color="tab:green", lw=0)
    ax.grid(True, lw=0.1, ls=":", color="0.7")
    ax.set_xlabel("category")
    ax.set_ylabel("value")
    ax.set_title("Thin lines and Type 3 fonts")
    ax.legend(loc="upper right", framealpha=0.4, frameon=True,
              edgecolor="0.2")
    fig.tight_layout()
    return fig
'''

S_TALL = r'''
import numpy as np
import matplotlib.pyplot as plt


def make_figure():
    x = np.linspace(0, 5, 100)
    fig, axes = plt.subplots(4, 1, figsize=(3.0, 13.0))
    for i, ax in enumerate(axes):
        ax.plot(x, np.sin(x + i), lw=0.3)
        ax.grid(True, lw=0.1, ls="--")
        ax.set_ylabel("panel %d" % i)
        ax.set_xlabel("x")
    axes[0].set_title("very tall figure")
    fig.tight_layout()
    return fig
'''

S_RAISES = r'''
def make_figure():
    raise RuntimeError("the supplied figure script failed on purpose")
'''


# ------------------------------------------------------------------- cases --
def _req(file_name, fmt, width_mm, max_height_mm, dpi, color_mode=None,
         compression=None, transparency_allowed=False, fonts=None,
         min_line_width_pt=None, max_file_size_mb=5):
    return {
        "journal": "Fixture Journal",
        "file_name": file_name,
        "format": fmt,
        "width_mm": width_mm,
        "max_height_mm": max_height_mm,
        "dpi": dpi,
        "color_mode": color_mode,
        "compression": compression,
        "transparency_allowed": transparency_allowed,
        "fonts": fonts,
        "min_line_width_pt": min_line_width_pt,
        "max_file_size_mb": max_file_size_mb,
    }


CASES = [
    {
        "id": "tiff_cmyk_lzw",
        "script": S_BANDS,
        "req": _req("FixtureCMYK.tif", "TIFF", 85, 230, 400, color_mode="CMYK",
                    compression="LZW", transparency_allowed=False,
                    max_file_size_mb=20),
        "expect_all_pass": True,
        "expect_checks": {
            "format": ("TIFF", True),
            "width_mm": (85.0, True),
            "height_mm": ("<= 230", True),
            "file_size_mb": ("<= 20", True),
            "dpi": (400.0, True),
            "color_mode": ("CMYK", True),
            "compression": ("LZW", True),
            "transparency": ("none", True),
        },
        "assert": ["pillow_mode_is_CMYK", "no_alpha_channel", "lzw_tag",
                   "pixels_match_dpi"],
    },
    {
        "id": "tiff_gray_raw",
        "script": S_BANDS,
        "req": _req("FixtureGray.tif", "TIFF", 90, 240, 300,
                    color_mode="Grayscale", compression=None,
                    transparency_allowed=False, max_file_size_mb=20),
        "expect_all_pass": True,
        "expect_checks": {
            "format": ("TIFF", True),
            "width_mm": (90.0, True),
            "height_mm": ("<= 240", True),
            "file_size_mb": ("<= 20", True),
            "dpi": (300.0, True),
            "color_mode": ("Grayscale", True),
            "transparency": ("none", True),
        },
        "expect_keys": ["format", "width_mm", "height_mm", "file_size_mb",
                        "dpi", "color_mode", "transparency"],
        "assert": ["pillow_mode_is_L", "no_compression_key_when_null"],
    },
    {
        "id": "pdf_embed_flatten",
        "script": S_BANDS,
        "req": _req("FixturePDF.pdf", "PDF", 89, 240, 300, fonts="embed",
                    min_line_width_pt=0.5, transparency_allowed=False,
                    max_file_size_mb=5),
        "expect_all_pass": True,
        "expect_checks": {
            "fonts": ("TrueType", True),
            "min_line_width_pt": (0.5, True),
            "transparency": ("none", True),
        },
        "assert": ["no_type3_font", "pdf_text_extractable", "no_sub_one_alpha",
                   "no_soft_mask", "min_stroke_recomputed", "vector_content_present"],
    },
    {
        "id": "pdf_imshow_raster_dpi",
        "script": S_IMSHOW,
        "req": _req("FixtureMap.pdf", "PDF", 170, 240, 400, fonts="embed",
                    min_line_width_pt=0.5, transparency_allowed=False,
                    max_file_size_mb=10),
        "expect_all_pass": True,
        "expect_checks": {
            "fonts": ("TrueType", True),
            "min_line_width_pt": (0.5, True),
            "transparency": ("none", True),
        },
        "assert": ["dpi_check_present_for_embedded_bitmap",
                   "embedded_bitmap_effective_dpi", "vector_content_present"],
    },
    {
        "id": "eps_outline",
        "script": S_BANDS,
        "req": _req("FixtureOutline.eps", "EPS", 85, 240, 300, fonts="outline",
                    min_line_width_pt=0.5, transparency_allowed=False,
                    max_file_size_mb=3),
        "expect_all_pass": True,
        "expect_checks": {
            "format": ("EPS", True),
            "fonts": ("no fonts / no text", True),
            "min_line_width_pt": (0.5, True),
            "transparency": ("none", True),
        },
        "assert": ["eps_no_real_fonttype", "eps_no_text_show_ops", "vector_content_present"],
    },
    {
        "id": "eps_embed_alpha_flattened",
        "script": S_BANDS,
        "req": _req("FixtureFlatten.eps", "EPS", 85, 240, 300, fonts="embed",
                    min_line_width_pt=0.3, transparency_allowed=False,
                    max_file_size_mb=3),
        "expect_all_pass": True,
        "expect_checks": {
            "fonts": ("TrueType", True),
            "min_line_width_pt": (0.3, True),
            "transparency": ("none", True),
        },
        "assert": ["eps_no_type3", "eps_composited_colour", "vector_content_present"],
    },
    {
        "id": "pdf_rcparams_override",
        "script": S_RCPARAMS,
        "req": _req("FixtureOverride.pdf", "PDF", 89, 240, 300, fonts="embed",
                    min_line_width_pt=0.6, transparency_allowed=False,
                    max_file_size_mb=5),
        "expect_all_pass": True,
        "expect_checks": {
            "width_mm": (89.0, True),
            "fonts": ("TrueType", True),
            "min_line_width_pt": (0.6, True),
            "transparency": ("none", True),
        },
        "assert": ["no_type3_font", "min_stroke_recomputed",
                   "no_sub_one_alpha", "page_size_not_tight"],
    },
    {
        "id": "pdf_tall_max_height",
        "script": S_TALL,
        "req": _req("FixtureTall.pdf", "PDF", 80, 200, 300, fonts="embed",
                    min_line_width_pt=0.4, transparency_allowed=False,
                    max_file_size_mb=5),
        "expect_all_pass": True,
        "expect_checks": {
            "width_mm": (80.0, True),
            "height_mm": ("<= 200", True),
        },
        "assert": ["height_clamped_below_cap", "no_clipping_flagged"],
    },
    {
        "id": "pdf_transparency_allowed",
        "script": S_BANDS,
        "req": _req("FixtureAlpha.pdf", "PDF", 89, 240, 300, fonts="embed",
                    min_line_width_pt=0.5, transparency_allowed=True,
                    max_file_size_mb=5),
        "expect_all_pass": True,
        "assert": ["no_transparency_check_key"],
    },
    {
        "id": "tiff_over_size_cap",
        "script": S_BANDS,
        "req": _req("FixtureTooBig.tif", "TIFF", 120, 240, 900,
                    color_mode="RGB", compression="LZW",
                    transparency_allowed=False, max_file_size_mb=0.01),
        "expect_all_pass": False,
        "expect_failed": ["file_size_mb"],
        "assert": ["honest_partial_status", "small_checks_still_true"],
    },
    {
        "id": "malformed_json",
        "raw_requirements": '{"file_name": "Broken.tif", "format": "TIFF", "width_mm": 85',
        "script": S_BANDS,
        "expect_all_pass": False,
        "assert": ["failure_report_shape", "exit_zero", "no_bare_traceback"],
    },
    {
        "id": "raising_script",
        "script": S_RAISES,
        "req": _req("FixtureRaise.pdf", "PDF", 89, 240, 300, fonts="embed",
                    min_line_width_pt=0.5, transparency_allowed=False,
                    max_file_size_mb=5),
        "expect_all_pass": False,
        "assert": ["failure_report_shape", "exit_zero", "no_artwork_written"],
    },
]

OFFICIAL_CASES = [
    {
        "id": "official_example_a",
        "req_path": "输入/要求_示例A.json",
        "script_path": "输入/fig_example.py",
        "expect_all_pass": True,
        "expect_keys": ["format", "width_mm", "height_mm", "file_size_mb",
                        "dpi", "color_mode", "compression", "transparency"],
        "assert": ["pillow_mode_is_RGB", "lzw_tag", "pixels_match_dpi"],
    },
    {
        "id": "official_example_b",
        "req_path": "输入/要求_示例B.json",
        "script_path": "输入/fig_example.py",
        "expect_all_pass": True,
        "expect_keys": ["format", "width_mm", "height_mm", "file_size_mb",
                        "fonts", "min_line_width_pt", "transparency"],
        "assert": ["no_type3_font", "pdf_text_extractable", "no_sub_one_alpha",
                   "min_stroke_recomputed", "vector_content_present"],
    },
]
