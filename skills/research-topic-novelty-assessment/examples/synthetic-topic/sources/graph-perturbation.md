# Graph neural networks for perturbation response prediction

## Abstract

We present a graph neural network that predicts transcriptional responses to
single-cell perturbations. The model propagates gene expression over a
protein-protein interaction graph and is trained with a mean-squared-error
objective on paired control and perturbed cells.

## Method

The encoder is a two-layer graph convolutional network over a curated
interaction graph. Training uses perturbation-level supervision with a linear
decoder. We do not learn a directed regulatory graph; the graph is fixed and
undirected.

## Data

Three CRISPR screens from a single cell line, 180,000 cells in total.

## Evaluation

We compare with a linear baseline and report mean absolute error on held-out
perturbations. The model improves error by 8% over the linear baseline.

## Conclusion

Graph propagation helps, but generalisation to unseen perturbations remains
limited and the improvement is not significant for perturbations with fewer
than 50 cells.
