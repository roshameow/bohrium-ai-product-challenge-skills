# Causal discovery in single-cell data: a benchmark

## Abstract

We benchmark causal discovery methods on single-cell perturbation data and
release evaluation protocols for directed graph recovery.

## Method

Six causal discovery algorithms are compared on simulated and real screens.

## Data

The benchmark contains 400,000 cells from three screens with CRISPR
interventions and matched controls.

## Evaluation

Directed graph recovery is measured with structural intervention distance and
precision-recall over edges.

## Conclusion

Current causal discovery methods recover fewer than 30% of true edges at
realistic sample sizes. Benchmarks that report only prediction error can hide
this failure.
