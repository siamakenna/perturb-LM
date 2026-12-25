# Grouped CPJUMP1 validation

This optional diagnostic extends the plate and guide checks in issues #30 and #52. It tests prediction of measured morphology from four metadata fields on held-out development plates. It leaves the public benchmark, the reserved final plates and the published scoring code unchanged.

## Run locally

Use the pinned environment and staging instructions in the [replay guide](../README.md). Expose the checkout’s source directory with `export PYTHONPATH="$PWD/src"`. The neural controls require CPU PyTorch. From the repository root, use the `DATA` and `PRIVATE` directories from the replay guide. Both must be inside the dedicated private workspace. The runner reads only the nine development files listed in [the input manifest](../manifests/cp.json). It checks the byte size and SHA-256 of each compressed file before parsing it. It performs no downloads.

```bash
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
export VECLIB_MAXIMUM_THREADS=1 PYTHONHASHSEED=0
DATA_ROOT="$DATA"
RUN_ROOT="$PRIVATE"
CP=research/perturblm_replay/cp
python -B -m pytest -p no:cacheprovider -q "$CP/test_grouped.py"
python "$CP/grouped.py" --data-root "$DATA_ROOT" --output "$RUN_ROOT/cp-smoke" --smoke
python "$CP/grouped.py" --data-root "$DATA_ROOT" --output "$RUN_ROOT/cp-full"
```

Use a new output directory for each attempt. The offline tests use synthetic input. The smoke run evaluates the single historical inner split. The default full run enumerates all 84 choices of three validation plates from the nine development plates. To run two local CPU processes, append `--workers 2` to the full command. Each worker holds its own copy of the nine input tables and uses a single numerical thread under the settings above.

The output files contain aggregate diagnostics only. `summary.json` reports coverage, rank-change counts and equal-fold means. `splits.json` reports split-level summaries in lexicographic order. Neither includes per-query scores, plate or well identifiers, input text, profiles, embeddings or trained weights. Treat all generated files as local until approved for release.

Set `REFERENCE_SUMMARY` to a trusted summary for the same mode. For example, compare a separately transferred full-run summary with a fresh full run.

```bash
python "$CP/compare.py" "$REFERENCE_SUMMARY" "$RUN_ROOT/cp-full/summary.json"
```

The checker validates the manifest pin, mode, panel, support, coordinate control and exact counts. It compares 28 treatment and control means with absolute tolerance 1e-12 and zero relative tolerance. A disagreement exits with code 1. A malformed or incompatible report exits with code 2. Save each report without rounding. Aggregate agreement cannot establish per-query equivalence. Device libraries, CPU kernels and eigenvector conventions can affect raw scores.

## Fixed protocol

- The three final plates are removed from the manifest before opening any profile files. Each inner split fits on six plates. The 904 released features were selected upstream across a shared batch, as documented in the [pinned batch configuration](https://github.com/jump-cellpainting/2024_Chandrasekaran_NatureMethods_CPJUMP1/blob/56845c7d4dc322652952783d91dae0ffef47829f/config_files/config_compounds_crispr_orf_feature_select.yml#L48-L176). Downstream preprocessing uses only the six training plates.
- Model text uses gene, perturbation type, control type and negative-control subtype. A training-only word TF-IDF vocabulary includes one-character tokens. The arbitrary codebook assigns a unique opaque token to each observed gene using a seeded permutation shared across all nine development plates. Text never includes the exact target label, plate, well or target sequence.
- Ridge uses α 1 or 10. Whitened ridge uses α 1 and training covariance regularizer 1. The small dual encoders train from scratch on text vectors and 64 training principal components. The baseline projects to 32 dimensions with seeds 0, 1 and 2. The two other projections use scaled PCs or a 48-unit hidden layer with GELU. Each uses 12 epochs of eight steps, 48 distinct gene groups per step, one exact label per sampled group, two wells per label, symmetric multi-positive contrastive loss at temperature 0.1 and AdamW with learning rate 0.003 and weight decay 0.01.
- Each query excludes candidates on its own plate or at its own well address. A query requires a surviving exact-label positive. Candidates pool by maximum score within each label. With one positive label, AP is the reciprocal number of pooled labels scoring at or above that label. The runner spot-checks the first, middle and last eligible query of each stratum using a separate string-label implementation and scikit-learn. The random reference assumes a uniformly random ordering of admissible labels. Assigning random scores to wells before max pooling would favor labels with more wells.
- The expected treatment support is zero in 34 splits, 52 in 40 and 78 in 10. A missing treatment mean remains null. Treatment AP first averages within label and then across labels in each of the 50 supported splits. Control AP averages across supported wells in all 84. Both final summaries weight supported splits equally. Observations recur across splits. These are descriptive comparisons.
- Gene deletion and arbitrary coding each trigger a fresh fit. Both change the text representation only. The neural sampler still groups training labels by the original gene field, treating missing genes as a single group. It prefers a second well on a different plate and falls back to another well on the same plate when needed. The masked condition therefore retains gene information in batch construction. For the seed-0 neural coordinate check, a second coded fit restores the original vocabulary order before initialization. The runner requires equality of aligned float32 inputs, equality of raw score bytes within the same run and no aligned rank changes. An unaligned code fit places initial weights on different terms even when identity information is preserved.

The scorer uses [NumPy indexed reductions](https://numpy.org/doc/stable/reference/generated/numpy.ufunc.at.html) so repeated candidate labels all contribute to the per-label maximum. Every model must report a finite, positive AP for each supported stratum and a null treatment mean for every unsupported split. The checker rejects a missing supported value before computing the equal-fold means.

All eligible treatment labels and literal genes occur in the training portion of each supported split. This diagnostic cannot establish performance on unseen genes, independent acquisitions or semantic understanding. The separately implemented [metadata support audit](../../strict_support_audit/README.md) uses a different gallery.
