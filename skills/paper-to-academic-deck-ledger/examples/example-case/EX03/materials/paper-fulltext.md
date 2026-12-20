# A Graph-Neural Surrogate for Fluid Flow Prediction

## Abstract
Simulating turbulent flow is expensive. We develop a graph-neural surrogate trained on 1,200 finite-element cases. Compared with a baseline solver on a held-out set the surrogate reduces the mean relative error from 12% to 3.1% while using 1/40 of the runtime.

## 1 Introduction
High-fidelity simulation dominates the design loop, and surrogates promise faster exploration.

## 2 Methods
We use a graph-neural network with 6 message-passing layers; training used 1,200 cases and evaluation 240 held-out cases.

## 3 Results
Figure 1 is a schematic of the surrogate architecture, not measured data. Figure 2 compares the surrogate with the baseline solver on the held-out set. Across the 240 held-out cases the mean relative error fell from 12% to 3.1%.

## 4 Discussion
The surrogate generalises across the tested geometries, though the training distribution was narrow.

## 5 Conclusion
A graph-neural surrogate can cut simulation cost substantially, but broader distributions remain untested.
