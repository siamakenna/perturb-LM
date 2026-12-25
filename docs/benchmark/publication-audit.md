# Publication audit

**Decision on 24 December 2026 · Major revision required**

The current evidence supports a benchmark of retrieval under restricted gallery coverage and a set of reproducibility diagnostics. It does not establish biological understanding, generalization to unseen targets, or superiority on an independent acquisition. A passing build cannot resolve those questions.

## What changes the scientific interpretation

| Priority | Risk | Evidence and required action |
| --- | --- | --- |
| 1 | The primary denominator is selective | Only 180 of 1,079 queries retain a positive in the frozen comparison. Show this count wherever the estimate appears. Report treatment and control support separately. Undefined AP belongs in the exclusion count. |
| 2 | The comparator sees identifying information | Gene-aware TF-IDF compares metadata on both sides. A gene code can preserve matching information. The [support census](../../research/strict_support_audit/README.md) checks this directly. Avoid describing its value as retrieval from measured pixels. |
| 3 | Grouped estimates reuse training identities | Separate plates can share identities. The [grouped checks](../../research/perturblm_replay/cp/README.md) also distinguish vocabulary-column initialization from changes in meaning. Removing a gene token leaves group information in some training procedures. |
| 4 | The description comparison depends on the allowed assignments | Fix the target population, then fix source rows too. Compare assignment blocks with and without experiment matching. Report self-assignment, strata with no alternatives, and sensitivity to removing each evaluation fold. The [diagnostic](../../research/perturblm_replay/sensitivity/README.md) performs these checks. |
| 5 | Description selection sees the annotation roster | Alias checks and deduplication use the available roster. Vocabulary fitting is a separate step. Complete the [blinded review](../../research/perturblm_replay/rx/REVIEW.md) and freeze eligibility before any revised scoring. A wording deletion can remove related examples and change training composition simultaneously. |
| 6 | Numerical portability remains open | Raw pilot scores and some single-precision endpoints exceed the historical tolerance. Retain the original failures. Compare the full arrays on a second authorized platform before claiming numerical equivalence. |

Repeated appearances of a physical well and overlapping training folds are dependent. Report fold omissions as influence diagnostics. The exact assignment variance describes the chosen randomization of *fixed* scores. Neither addresses a new acquisition. See [Bengio and Grandvalet on overlapping folds](https://jmlr.org/papers/v5/grandvalet04a.html) and the [matching assumptions and derivation](../../research/perturblm_replay/sensitivity/README.md).

## Software defects corrected

| Component | Failure reproduced | Regression check |
| --- | --- | --- |
| Scoring | A binary integer relevance vector was interpreted as integer indexing. One positive at the top could score 0.5. Historical masks were Boolean. | [Census tests](../../research/strict_support_audit/test_census.py) compare integer and Boolean inputs, ties and closed-form AP. |
| Replay verification | Recomputed file digests could accompany changed training or test membership while scores were unchanged. | [Pilot tests](../../research/perturblm_replay/rx/test_rx_portable.py) exercise masks, rosters and exact-guide rank constraints. |
| Fitted state | Reordered predictors, invalid refits, post-fit parameter edits, and missing gene symbols could produce plausible output. | [Numerical tests](../../tests/test_numeric_contracts.py) check shape, paired indices, feature order, missing values and state after errors. |
| Precision | Constant float32 columns can have a nonzero computed standard deviation. A single regression output could lose its column axis. Neural loss was computed before the last update. | Exact variation checks, float64 reduction, an independent ridge solution and objectives recomputed from returned weights. |
| Eligibility | Unobserved categorical levels could enter a treatment gallery. Fullwidth symbols could bypass a split or exclusion while retaining the same normalized identity. | Observed groups only, case-preserving normalization of biological keys and explicit nullable-value tests. |
| Uncertainty | A query-weighted paired difference could appear beside an equal-treatment interval. An imbalanced synthetic panel gives 0.75 and 0.50 respectively. | The paired point and bootstrap use identical weights and eligible pairs. Contradictory evaluability flags and nonfinite values fail validation. |
| Embeddings | Duplicate IDs, repeated DataFrame indices and numeric parsing of string IDs could silently alter alignment. A stored estimator could disagree with the matrix. | [Embedding](../../tests/test_embedding_contracts.py) and [index](../../tests/test_index_contracts.py) tests check identities, shape, file integrity and neighbor reconstruction. |

These corrections apply to the development interfaces and verification code. The published comparator table, historical scripts under the frozen contract and previous numerical outputs retain their original provenance. Re-run affected development analyses with fresh outputs. Phase 1 shuffled controls now keep keys and IDs paired and draw a separate ranking seed. Their sequences can differ from earlier runs. The frozen Phase 3C scorer is separate.

## Upstream checks and compatibility

- [NumPy's reduction documentation](https://numpy.org/doc/stable/reference/generated/numpy.std.html) describes accumulator precision. The [implementation](https://github.com/numpy/numpy/blob/v2.5.0/numpy/_core/_methods.py) and constant-value tests motivated the variance guard. [Repeated indices](https://numpy.org/doc/stable/reference/generated/numpy.ufunc.at.html) require explicit accumulation or reduction.
- The [scikit-learn AP definition](https://scikit-learn.org/1.7/modules/generated/sklearn.metrics.average_precision_score.html) and [ranking implementation](https://github.com/scikit-learn/scikit-learn/blob/1.7.2/sklearn/metrics/_ranking.py) use score thresholds. Sorting tied examples arbitrarily and averaging precisions at positive ranks can give a different answer.
- The [estimator protocol](https://scikit-learn.org/stable/developers/develop.html) is exercised with the upstream suite on the default morphology and gallery transformers. The [sparse predictor check](https://github.com/scikit-learn/scikit-learn/blob/1.7.2/sklearn/utils/estimator_checks.py#L1323-L1336) expects label-shaped output. The legacy retrieval predictor deliberately returns a query-by-gallery matrix. Test this API directly on dense and sparse inputs. Do not claim universal estimator conformity.
- [pandas changed the observed grouping default](https://pandas.pydata.org/docs/reference/api/pandas.DataFrame.groupby.html). Explicit grouping removes that version dependency. On the tested Mac, PyArrow 27 with NumPy 1.26.4 passed dependency resolution and failed import. The [lower-bound constraints](../../configs/package-sklearn-lower-bound.txt) now select PyArrow 20. The CPU replay keeps its separate NumPy 2 environment.

## Reproduce the checks

Use the [CPU setup](../../research/perturblm_replay/README.md) from a checkout or the portable source directory. Run these additional synthetic checks from that same working directory. They require no research data.

```bash
python -m pip check
python -c 'import numpy, pandas, pyarrow, scipy, sklearn; print(numpy.__version__, pandas.__version__, pyarrow.__version__, scipy.__version__, sklearn.__version__)'
SCIPY_ARRAY_API=1 python -B -m pytest -p no:cacheprovider -q \
  tests/test_numeric_contracts.py tests/test_paired_treatment_bootstrap.py \
  tests/test_embedding_contracts.py tests/test_index_contracts.py
```

Use a **different environment in a full checkout** for lower-bound testing. Never install these constraints into the scientific replay environment.

```bash
python3.12 -m venv .venv-lower
. .venv-lower/bin/activate
unset PYTHONPATH
python -m pip install -c configs/package-sklearn-lower-bound.txt '.[dev,pixel]'
python -m pip check
python -m pytest -q tests/test_release_contract.py tests/test_pixel_analyzer.py \
  tests/test_numeric_contracts.py tests/test_retrieval_modes.py \
  tests/test_embedding_contracts.py tests/test_index_contracts.py
```

Before submitting a scientific comparison, specify its query unit, gallery, exclusion rules, support denominator, weighting, reference distribution, treatment of ties and uncertainty target. Freeze the comparison on an independent acquisition before additional model selection. An unavailable historical prediction vector remains aggregate-only.
