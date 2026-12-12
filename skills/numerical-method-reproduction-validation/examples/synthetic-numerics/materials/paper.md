# A fourth-order Runge-Kutta study of the logistic equation

## Problem and discretisation

We integrate the logistic ordinary differential equation

    y'(t) = y (1 - y),    y(0) = 0.1,    t in [0, 5].

The step count is N = 1000, i.e. the uniform step size h = 0.005. We use the
fourth-order Runge-Kutta scheme throughout.

## Reported result

The fourth-order Runge-Kutta solution gives y(5) = 0.9428256.

The closed-form solution of the logistic equation at t = 5 is
y(5) = 0.9428256185740149; the seven-digit value quoted above is rounded.

The reference runtime is 0.12 s on the authors' workstation for the full
N = 1000 integration.

Lower-order schemes were not considered in this study.

All results were produced with Python 3.9.

The reference dataset reference_dataset.csv accompanies this note; it holds the
per-step series used to draw the reported figure.
