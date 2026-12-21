"""EX05 figure: a colour-bearing vector panel requested as a CMYK PDF.

The figure deliberately mixes an RGB stroke (``RG``), an RGB fill (``rg``) and a
gray axis colour (``g``/``G``) so the CMYK conversion has all three operator
families to rewrite, while text, fonts, paths and the page box must survive.
"""
import matplotlib.pyplot as plt
import numpy as np


def make_figure():
    x = np.linspace(0, 2 * np.pi, 160)
    fig, ax = plt.subplots()
    ax.plot(x, np.sin(x), color="#1f4f7a", linewidth=0.45, label="curve")
    ax.fill_between(x, np.sin(x), alpha=0.4, color="#c2571f", label="band")
    ax.set(xlabel="time (s)", ylabel="signal (a.u.)", title="CMYK-requested panel")
    ax.legend(frameon=False, loc="upper right")
    return fig
