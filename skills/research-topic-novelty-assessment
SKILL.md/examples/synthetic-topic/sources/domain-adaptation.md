# Domain adaptation of gene expression models across tissues

## Abstract

We study whether models trained on one tissue transfer to another. A domain
adversarial objective reduces batch effects.

## Method

Domain adversarial training on top of an expression encoder.

## Data

Two tissues, 60,000 cells.

## Evaluation

Transfer accuracy and batch mixing metrics.

## Conclusion

Transfer works when at least 5,000 target cells are available; otherwise
performance collapses.
