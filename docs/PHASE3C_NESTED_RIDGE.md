# Phase 3C package 03: exploratory grouped ridge tuning

**Status: synthetic engineering validation only; real evaluation and method approval pending.**
This package follows John and Shamarah's grouped tuning proposal in PR #109,
with independent implementation to prevent inner-validation preprocessing leakage.
It does not modify the frozen Phase 3C runner, scorer, split definitions, baseline
results, public claims, Slurm launch files, or data.

## Why isolate tuning?

The original proposal standardized each inner fold, but its input morphology was
already selected and imputed using all outer-training rows. That makes inner
validation influence feature retention and training medians. Re-standardization
cannot undo those effects.

The new module receives raw outer-training morphology. For every inner fold it
fits the existing morphology feature selector, median imputer and scaler on
the inner-training rows **before** transforming the inner-validation rows.
For each explicitly listed ridge penalty it fits a new Ridge estimator on the
same train-only morphology and frozen text embeddings. Retrieval scoring uses
the unchanged Phase 3C scorer and strict same-plate-and-well exclusion.

## Scope and caller obligations

- Supply an explicitly marked outer-training-only DataFrame with unique text
  profile IDs, treatment, batch, plate, well and split columns.
- Supply a frozen text-embedding DataFrame indexed by exactly those profile IDs.
  Embeddings must already have passed the approved query-policy and provenance
  checks; this module cannot attest to how they were generated.
- Provide a predeclared, explicitly named morphology-feature schema. Do not
  select a feature schema using outer validation/test information. The existing
  morphology preprocessing then removes invalid/constant features per inner fit.
- Choose the grouping matching the predeclared outer split: held-out plate,
  held-out treatment, or held-out gene. Gene grouping requires the canonical
  species and gene columns from the separately validated Package 02 assignment,
  joined by profile ID. Raw gene names or inferred mappings are not sufficient.
- Missing or ambiguous metadata, conflicting group membership of a physical
  well, insufficient groups and invalid parameters fail closed. Canonicalization
  is used to detect aliases rather than silently change the frozen scorer.
- This API is intentionally not connected to real-data runs. It trusts the
  operator's outer training labels and cannot detect deliberately mislabelled
  outer-test rows or upstream embedding leakage.

## Fold procedure and selection

1. Sort by unique profile ID and deterministically permute sorted independent
   groups with the supplied seed. Assign complete groups round-robin to folds.
   Balancing is by group count, not row count.
2. Fit morphology preprocessing independently on each inner training partition.
   Fit every ridge candidate on that fold only.
3. For validation, project the frozen text embeddings into the fitted morphology
   space, compare against validation morphology with cosine similarity, then
   call the existing treatment-aggregated scorer with strict same-plate-and-well
   filtering. No untreated self-match from an unfiltered retrieval is permitted.
4. Record per-fold total, evaluable and nonevaluable query counts, feature
   counts, AP sum and mAP for every penalty. Pool AP over the evaluable queries,
   not an unweighted average of fold means. Zero-positive queries are excluded
   and counted, not treated as AP=0. All candidates must have equal support.
5. Select highest pooled inner-validation mAP. Exact ties keep the earliest
   penalty in the ordered input grid. The default exploratory grid is
   (0.01, 0.1, 1, 10, 100); it is not an approved scientific protocol.
6. If no query is evaluable, return unavailable with no selected penalty or
   fitted model. Otherwise fit a fresh preprocessor and selected Ridge estimator
   on all outer training. Outer-test evaluation remains a separate future step.

A held-out plate fold containing only one plate may have no eligible positives.
That is an honest unavailable result, not permission to relax the strict filter,
change seeds after inspecting outcomes, or report an apparent zero mAP.

## Use and verification

The helper is `perturb_lm.modeling.nested_ridge.tune_ridge`. Its result provides
private fold assignments, per-fold evidence, grid summary, selected alpha and
fitted objects when available. None are written to disk by this package. Keep
private identifiers, embeddings, fitted objects and row-level output outside Git.

Synthetic test command:

```bash
python -m pytest -q tests/test_phase3c_nested_ridge.py
```

Tests compare against independent median-imputation, scaling, ridge and
tie-aware AP calculations; check invariance of fold training state and model
coefficients under validation-only mutations; reject outer-test contamination,
unsafe identities and invalid matrices; verify reproducibility, grouping,
no-support handling and tie-breaking.

No real model, data download, biological claim, or historical benchmark update
is performed. Before integrating into an experimental runner, agree on the
outer population, grid, grouping, retrieval filter, metrics and comparison
protocol, and re-run frozen-contract tests. PLS, CCA, contrastive, Bayesian and
gradient boosting are separate later candidates.
