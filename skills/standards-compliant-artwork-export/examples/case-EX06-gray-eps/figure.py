"""EX06 figure: a colour-bearing panel requested as a grayscale EPS."""
import matplotlib.pyplot as plt
import numpy as np


def make_figure():
    x = np.linspace(0, 10, 180)
    fig, ax = plt.subplots()
    ax.plot(x, np.sin(x), color="#1f4f7a", linewidth=0.45, label="curve")
    ax.fill_between(x, np.sin(x), alpha=0.4, color="#c2571f", label="band")
    ax.set(xlabel="position (mm)", ylabel="signal (a.u.)", title="GRAY-requested panel")
    ax.legend(frameon=False, loc="lower left")
    return fig
