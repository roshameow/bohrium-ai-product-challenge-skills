"""EX01 figure: a deterministic line-and-scatter panel with a thin line.

The sub-0.5 pt curve exercises the minimum-line-width rule from the
requirements; nothing here depends on the clock or on random state.
"""
import matplotlib.pyplot as plt
import numpy as np


def make_figure():
    x = np.linspace(0, 2 * np.pi, 240)
    fig, ax = plt.subplots()
    ax.plot(x, np.sin(x), label="signal \u03b1", linewidth=0.3, color="#14507a")
    ax.scatter(x[::20], np.sin(x[::20]), s=12, label="samples", color="#b3402a")
    ax.set(xlabel="Time (s)", ylabel="Amplitude (\u00b5V)", title="Measured response")
    ax.legend(frameon=False, loc="upper right")
    return fig
