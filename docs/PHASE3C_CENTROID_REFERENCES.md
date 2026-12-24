# Exploratory Phase 3C centroid references

This independent extension implements two reference methods proposed in
[PR #109](https://github.com/siamakenna/perturb-LM/pull/109). It does not modify
Benchmark V2, the five historical Phase 3C modes, their published results, or the
existing Phase 3C scripts. The first package is limited to held-out plate
evaluation; held-out gene, learned mappings, tuning, inferential statistics,
and experiment orchestration are separate proposals.

## Purpose and method

- `train_treatment_centroid_morphology`: given the known treatment label,
  average its preprocessed training profiles. This is an oracle reference that
  receives the answer identity as its lookup key, not a text-only model.
- `train_query_text_centroid_morphology`: average training profiles sharing
  the exact M0 permitted query text. This is a lookup/memorization reference,
  not a predictor for unseen text. Multiple treatments can share a key;
  each training profile has equal weight, not each treatment.
- `identifier_stripped_tfidf`: reuse the unchanged historical lexical scorer
  on the same query inventory and test candidate pool as a comparison.

Apply the historical labeled-profile inclusion rule and deterministic held-out
plate split. Select morphology columns and fit median imputation, variance
filtering, and scaling on training profiles only. Fit centroid vectors from
those transformed training profiles only. For both references, cosine-score
against transformed held-out candidates and reuse the historical
treatment-level aggregation and exact retrieval metrics. The default filter
excludes candidates from the query's plate or well. Reference scores are not a
mathematical upper bound on retrieval performance.

The exact text key comes from the existing identifier-stripped query builder
(M0_GENE_AWARE_V1, which still permits gene names). Fit the lookup using training
metadata independently of test metadata; use test metadata only to form test
queries and enforce the historical query text policy. The extension deliberately
rejects conflicting normalized permitted-field values within a treatment, rather
than silently selecting a first row or allowing test rows to determine training
keys. Review real annotation consistency before considering a run; do not change
the frozen text builder to accommodate an extension.

## Availability and coverage

- If the lookup key has no training profiles, mark the prediction unavailable
  (`missing_training_key`). A centroid with Euclidean norm at most
  1e-12 is also unavailable (`zero_norm_training_centroid`).
- Unavailable queries retain their historical eligible-positive count and have
  missing ranking metrics. Never rank a placeholder zero vector. A zero-norm
  candidate follows the cosine-zero convention; candidate eligibility itself
  is unchanged. For nonzero vectors, scale-safe normalization avoids false
  zero similarities caused by overflow or underflow in squared norms.
- `evaluable` means at least one eligible positive in the candidate gallery;
  `available` means a prediction is available; `scored` requires both.
  The summary records total, evaluable, available, scored and common scored
  queries with the lexical control. Metric means use the scored cohort.
- Paired mAP differences and lexical mAP on the common cohort are explicitly
  paired by query ID. Missing or entirely unscored modes remain visible with
  NaN point estimates. Do not compare unmatched cohort means as paired effects.

The summary contains exploratory point estimates only; it does not implement the
separately proposed bootstrap, multiplicity correction or multi-seed inference.
The historical split checksum is retained for compatibility (it hashes split
counts, not membership); the query-inventory checksum binds the query inventory.
Neither is a complete input/provenance manifest.

## Usage and validation

With the project's existing installed dependencies:

```python
from perturb_lm.modeling.centroid_references import run_phase3c_centroid_references

# profiles is an already-loaded, authorized local profile DataFrame.
# For a real Phase 3C evaluation, first validate the original QC population
# and exact inputs using the existing Phase 3C loader and validator.
result = run_phase3c_centroid_references(profiles, seed=0)
if result["status"] == "completed":
    summary = result["summary"]
    per_query = result["per_query"]  # Keep private.
```

The function is in-memory only, does not load data or models, write artifacts, or
publish results. Supply data only under the repository's existing rules.
A future operator should record data classification, commit, seed, full input
checksums and effective configuration. No real-data run is part of this package.

Synthetic acceptance tests (no data/model downloads):

```bash
python -m pytest tests/test_phase3c_centroid_references.py -q
python -m pytest tests/test_phase3c_alignment.py tests/test_benchmark_v2.py tests/test_benchmark_v2_review.py -q
ruff check src/perturb_lm/modeling/centroid_references.py tests/test_phase3c_centroid_references.py
```

Tests also run with standard-library unittest if pytest is not installed:
`PYTHONPATH=src python -m unittest discover -s tests -p test_phase3c_centroid_references.py -v`.

Synthetic results are tests of code behavior, not evidence of biological
retrieval success. Keep generated outputs private and in ignored directories.
