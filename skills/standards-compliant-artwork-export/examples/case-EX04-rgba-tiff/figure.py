"""EX04 figure: alpha geometry exported into a transparent RGBA TIFF."""
import matplotlib.pyplot as plt
import numpy as np


def make_figure():
    theta = np.linspace(0, 2 * np.pi, 200)
    fig, ax = plt.subplots()
    ax.fill(theta, 1 + 0.25 * np.sin(3 * theta), alpha=0.55, color="#3d7fb3", label="envelope")
    ax.plot(theta, 1 + 0.25 * np.sin(3 * theta), color="#17344d", linewidth=0.35)
    ax.set(xlabel="angle (rad)", ylabel="radius (a.u.)", title="Transparent RGBA export")
    ax.legend(frameon=False, loc="upper right")
    return fig
