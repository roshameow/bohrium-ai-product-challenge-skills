"""EX03 figure: a translucent band plus a thin curve.

Alpha is real in the source figure, which is exactly what makes this case a
honest-failure probe for EPS: PostScript has no live alpha channel, so the
exporter must flatten it and report the requirement as failed.
"""
import matplotlib.pyplot as plt
import numpy as np


def make_figure():
    x = np.linspace(0, 10, 200)
    fig, ax = plt.subplots()
    ax.fill_between(x, np.sin(x), alpha=0.35, color="#4363b5", label="band (alpha 0.35)")
    ax.plot(x, np.sin(x), color="#1a1a1a", linewidth=0.3, label="curve")
    ax.set(xlabel="position (mm)", ylabel="signal (a.u.)", title="Translucent band")
    ax.legend(frameon=False, loc="lower left")
    return fig
