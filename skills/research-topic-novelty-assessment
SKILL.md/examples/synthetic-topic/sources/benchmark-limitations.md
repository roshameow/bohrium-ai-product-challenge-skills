# Limitations of perturbation prediction benchmarks

## Abstract

We audit five widely used perturbation benchmarks and find that most
train/test splits leak information about the perturbation identity.

## Method

A split audit plus re-evaluation of published models under a stricter split.

## Evaluation

Under the stricter split, reported gains over linear baselines fall to under 2%
and are not significant.

## Conclusion

Claims of generalisation to unseen perturbations are frequently unsupported;
the field needs perturbation-disjoint splits and negative controls.
