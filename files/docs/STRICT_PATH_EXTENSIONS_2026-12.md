# Strict-path extensions (proposed, December 2026)

Status: **code and synthetic tests only.** No result in this document comes from
CPJUMP1. Every new mode must be rerun on the frozen 1,079/180 strict contract
before any number is reported. The full mathematics, notation, and rationale are
in `docs/tex/strict_path_extensions.tex`.

## Frozen files are untouched

`src/perturb_lm/modeling/phase3c.py` and `scripts/run_phase3c_alignment.py` are
checksum-frozen in `tests/fixtures/benchmark_v2/frozen_reference.json`. All
changes live in new files. The new runner imports the frozen building blocks in
the same order, and `tests/test_phase3c_extensions.py` checks that the five
historical modes give identical per-query results.

## New modes

| Mode | What it uses | Why |
| --- | --- | --- |
| `train_treatment_centroid_morphology` | Mean training morphology of the query's treatment | Morphology-only reference, no language model. Measures cross-plate reproducibility. |
| `train_query_text_centroid_morphology` | Mean training morphology of profiles with the same permitted query text | The morphology analogue of TF-IDF. Under held-out plates it is the ceiling for any linear text bridge. |
| `frozen_text_embeddings_bayesian_niw_projection` | Conjugate Normal-Inverse-Wishart prior, Minnesota-style scaling, tightness chosen by marginal likelihood | Replaces a hand-fixed penalty with an evidence-selected one (Giannone, Lenza and Primiceri, 2015). |
| `frozen_text_embeddings_pls_projection` | Existing `AlignmentEstimator(method="pls")` | Previously implemented, never run under the strict rules. |
| `frozen_text_embeddings_cca_projection` | Existing `AlignmentEstimator(method="cca")` | Same. |
| `frozen_text_embeddings_contrastive_projection` | Existing NumPy MLP with multi-positive contrastive loss | Same. |
| `frozen_text_embeddings_gradient_boosting_projection` | Histogram gradient boosting on the top 32 principal components of training morphology | Nonlinear challenger. Early stopping is off to avoid replicate leakage. |

New split: `held_out_gene`. Whole genes (case-folded `Metadata_gene`) go to test.
Profiles without a gene stay in training and are counted in a warning. The
centroid modes are skipped under this split, which is expected.

## Reporting and computation

- `n_scored_queries` per summary row; per-mode availability in the manifest.
- Paired differences against `identifier_stripped_tfidf` and against
  `train_treatment_centroid_morphology`.
- Bootstrap draws default to 200,000 (1,000 times the frozen 200). This cuts
  Monte Carlo error in the interval endpoints by about 30 times; it does not
  narrow the intervals.
- Optional `--bootstrap-unit treatment_cluster` resamples whole treatments.
- Optional C++ kernels (`cpp/perturb_fast.cpp`) for scoring and bootstrap, with
  NumPy twins in `src/perturb_lm/fastpath/reference.py`. Tests require the fast
  scorer to equal the frozen scorer exactly, ties included. Without a compiled
  library everything falls back to NumPy.

## Tuning, graded relevance, uncertainty

- `--tune` (on in the run-matrix config): nested grouped K-fold tuning inside the
  training partition, grouped like the outer split, optimizing inner retrieval mAP.
  Test rows are never used; a test checks this.
- Graded relevance: target treatment 1, other treatments of the same gene 0.5
  (`--gene-gain`). Reports nDCG@10, nDCG, and gene-hit@k next to the exact metrics,
  with its own coverage.
- Paired comparisons carry bootstrap p-values and Holm-adjusted p-values per
  (reference, metric) family. The run matrix combines seeds with Rubin's rules.

## Operations, product, and figures

See `docs/OPERATIONS.md`, `docs/PRODUCTION_DIRECTION.md`, and
`docs/VISUALIZATION_GUIDE.md`.

## Real run on Biowulf

See section "Step-by-step: a real run on Biowulf" in
`docs/tex/strict_path_extensions.tex` (compiled PDF in the hand-off package).
In short: stage data and model snapshots, run
`scripts/run_phase3c_extensions_matrix.py preflight`, run the fake-encoder smoke
config, then submit `slurm/extensions/run_extensions_matrix.sbatch`.

## Running single cells

```bash
# Optional: compile the C++ kernels (needs g++ or clang++ with C++17)
python scripts/build_fast_kernels.py

python scripts/run_phase3c_extended_alignment.py --encoder biomedbert \
  --split held_out_plate --retrieval-filter exclude_same_plate_and_well \
  --out outputs/phase3c/extensions_plate
python scripts/run_phase3c_extended_alignment.py --encoder biomedbert \
  --split held_out_gene --retrieval-filter exclude_same_plate_and_well \
  --out outputs/phase3c/extensions_gene
```

Useful flags: `--methods`, `--bootstrap-samples`, `--bootstrap-unit`,
`--scoring-backend {auto,cpp,numpy,frozen}`, `--bootstrap-backend`, `--threads`,
`--niw-hyperprior {flat,gamma}`, `--pls-components`, `--cca-components`,
`--contrastive-*`, `--gbm-*`.

## Known limitations

- CCA uses scikit-learn's iterative solver on a rank-deficient text matrix; a
  convergence warning marks the mode as provisional.
- Contrastive and boosting defaults are untuned.
- The Bayesian prior uses one tightness for all morphology features (Kronecker
  structure). Replicate profiles are treated as independent observations of a
  shared text vector.
