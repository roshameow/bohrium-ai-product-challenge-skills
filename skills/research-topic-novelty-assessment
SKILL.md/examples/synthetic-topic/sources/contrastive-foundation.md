# Contrastive pretraining for single-cell foundation models

## Abstract

A transformer foundation model is pretrained with a contrastive objective on 20
million single-cell transcriptomes. The objective aligns augmented views of the
same cell.

## Method

Contrastive pretraining followed by fine-tuning on perturbation prediction. No
causal graph is used; the model relies on attention over gene tokens.

## Evaluation

Fine-tuned models improve correlation with measured perturbation effects on two
public screens, but the gains disappear when the perturbation is unseen.

## Conclusion

Contrastive objectives help representation quality; they do not by themselves
provide causal structure or generalisation to unseen perturbations.
