"""Candidate A: explicit fourth-order Runge-Kutta integrator.

Synthetic example material. Not the original authors' code.
"""

import time


def _f(t, y):
    return y * (1.0 - y)


def solve(N=1000, y0=0.1, t_end=5.0):
    """Integrate y' = y(1-y) with RK4; return the final value and step count."""
    start = time.perf_counter()
    n = int(N)
    h = float(t_end) / n
    t = 0.0
    y = float(y0)
    for _ in range(n):
        k1 = _f(t, y)
        k2 = _f(t + h / 2.0, y + h * k1 / 2.0)
        k3 = _f(t + h / 2.0, y + h * k2 / 2.0)
        k4 = _f(t + h, y + h * k3)
        y = y + h * (k1 + 2.0 * k2 + 2.0 * k3 + k4) / 6.0
        t += h
    return {"final": y, "steps": n,
            "runtime_seconds": time.perf_counter() - start}
