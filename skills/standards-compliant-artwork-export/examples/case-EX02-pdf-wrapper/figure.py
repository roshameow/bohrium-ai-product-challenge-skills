"""EX02 figure: sibling import plus a relative data read.

The exporter executes the supplied script from its own directory, so
``from style_helper import Accent`` and ``open("label.txt")`` both resolve
exactly as they would under a plain ``python figure.py`` run.
"""
import matplotlib.pyplot as plt
import numpy as np

from style_helper import Accent


def make_figure():
    with open("label.txt", encoding="utf-8") as handle:
        label = handle.read().strip()
    x = np.linspace(-3, 3, 160)
    fig, ax = plt.subplots()
    ax.plot(x, np.exp(-x ** 2), linewidth=0.4, color=Accent.CURVE, label="profile")
    ax.set(xlabel=label, ylabel="density", title="Relative read + sibling import")
    ax.legend(frameon=False, loc="upper right")
    return fig
