# RxRx3-core CPU replay

These commands recompute the frozen language pilot and the numerical precision comparisons from user-supplied files. They do not download inputs, train a pretrained model or require an archive of previous predictions. Run each stage as a separate Python 3.12 process using the pinned replay environment. The scripts expect the neighboring `manifests/` directory in the checkout or extracted source tree.

## Data and outputs

Check the [RxRx3-core terms](https://huggingface.co/datasets/recursionpharma/rxrx3-core/blob/89aedc798bf33e6f51cc8c6363009d9ffed69e31/LICENSE) and the [source notices](../SOURCES.md) before acquiring or using the data on another device. This workflow uses the RxRx3-core dataset, available from Recursion Pharmaceuticals at [www.rxrx.ai](https://www.rxrx.ai/rxrx3-core), pursuant to the Recursion Pharmaceuticals terms. Follow the [UniProt license and attribution guidance](https://www.uniprot.org/help/license) and [CPJUMP1 source terms](https://github.com/jump-cellpainting/2024_Chandrasekaran_NatureMethods_CPJUMP1/tree/56845c7d4dc322652952783d91dae0ffef47829f). The UniProt Consortium supplies the reviewed human UniProtKB 2026_04 annotations used by the pilot.

Prepare a private input directory outside the checkout. All paths below are relative to that directory.

- `rx/rx.csv`, `rx/CellProfiler_features_rxrx3_core.parquet` and `rx/OpenPhenom_rxrx3_core_embeddings.parquet` must match [rx.tsv](../manifests/rx.tsv). The pilot uses the first two files.
- `cp/profiles/...` must match the 12 compressed plates in [cp.json](../manifests/cp.json). Only their metadata is read for the pilot.
- `human.tsv` must be the exact uncompressed five-column reviewed human snapshot, in the order accession, primary gene symbol, gene synonyms, protein names and function comments. Its SHA-256 must equal `4857dda889a5ad2d5d2cf39ada13e14e02413e0b0cd5f1713e59537a32438aed`. A live export may differ. If the snapshot is unavailable, the pilot remains blocked. The precision runs and synthetic tests can run independently.

Keep outputs private on the executing device. They contain derived profiles, identifiers, intermediate scores and the annotation queue. Do not commit, publish or transfer the run directory. Choose a fresh directory for each attempt. The scripts reject existing outputs and output paths in the source tree. A partially written directory without a final report is incomplete.

## Run

Run the [environment setup](../README.md) first. Keep the private data directory and run directories under the selected owner-only root. Keep the checkout separate.

```bash
set -eu
umask 077
: "${DATA:?Set DATA to the absolute input directory}"
R=research/perturblm_replay/rx
RUN=$(mktemp -d "$BASE/run.XXXXXXXX")
printf '%s\n' "$RUN"
python -B "$R/pilot.py" --data-root "$DATA" --out "$RUN/language"
python -B "$R/precision.py" --data-root "$DATA" --out "$RUN/t1" --dtype float32 --threads 1
python -B "$R/precision.py" --data-root "$DATA" --out "$RUN/t2" --dtype float32 --threads 2
python -B "$R/precision.py" --data-root "$DATA" --out "$RUN/double" --dtype float64 --threads 2
python -B "$R/compare.py" --root "$RUN" --out "$RUN/summary"
```

The scripts set BLAS limits before importing numerical libraries. The reports distinguish requested thread counts from the pools visible to threadpoolctl. On systems where the backend does not expose its thread count, the requested limits cannot establish the effective count. Preserve the environment information alongside comparisons.

## Validation and interpretation

### Description pilot

The pilot assigns genes and experiments to five folds by deterministic hashing. For fold `i`, training excludes every gene and experiment assigned to `i`. Testing requires **both** assignments to equal `i`. Only training-experiment intron controls supply the centering and standardization statistics. Training proceeds from well means per guide to equal-weight guide means per gene. Each query needs at least two held-out guides. All three models use the same gallery.

The annotation screen precedes the split. A held-out gene's alias can remove a word from a training description. Duplicate exclusion also considers the complete roster. The resulting evaluation is conditional on that roster. It cannot demonstrate performance on prospectively supplied descriptions. The provisional text scrubber leaves [human review](REVIEW.md) pending.

Within each fold, only training descriptions determine the [TF-IDF vocabulary and inverse document frequencies](https://scikit-learn.org/1.7/modules/generated/sklearn.feature_extraction.text.TfidfVectorizer.html). The default tokenizer drops single characters. The eight-word eligibility threshold and the length control count whitespace-separated words, including single characters. The function predictor uses [ridge regression](https://scikit-learn.org/1.7/modules/generated/sklearn.linear_model.Ridge.html) with an intercept, `alpha=1`, `solver="lsqr"` and `tol=1e-8`. The length control uses ridge on `log(1 + word count)`. The constant control predicts the mean training profile.

The pilot checks 584 eligible descriptions, 212 supported queries and 636 method-by-query APs. The other 372 descriptions do not have the required matched-fold coverage. It saves private `ap.csv`, `folds.csv`, `scores.npz`, `audit_queue.tsv` and `profile_cache.npz`. The cache provides the training order, training centroids and held-out guide profiles for the separate sensitivity analysis. The final `summary.json` binds each file by SHA-256.

### Precision comparison

CellProfiler and the supplied OpenPhenom vectors use the same eligible wells. Each feature set is standardized separately with intron controls pooled across **all** experiments, including the query experiment. Experiment exclusion applies to candidates after standardization. This comparison cannot establish transfer to an experiment with unseen normalization statistics.

The initial feature buffer is float32 for every run. The double setting retains float64 from the standardization step onward. The scorer chooses one stable well per experiment and guide by hash, excludes equal experiments and equal well addresses, then max-pools by guide in 64-query blocks. The cross-guide endpoint removes the query guide before identifying other guides for that gene. Each AP uses all ties at a positive threshold, consistent with [non-interpolated average precision](https://scikit-learn.org/1.7/modules/generated/sklearn.metrics.average_precision_score.html). Missing positives produce undefined AP and remain excluded. Each stage writes private `anchors.csv`, `rx_check.csv` and `rx_report.json`.

### Verification

`compare.py` checks the ordered wells, anchors and support, then checks all 35,072 supported APs per precision setting against candidate-count bounds. Exact-guide AP must be the reciprocal of an attainable integer rank. Signed differences use the local two-thread float32 run as the baseline. The change count uses an absolute threshold of 1e-12 before rounding.

The pilot check binds the annotation roster, cleaned descriptions, eligibility, split masks, ordered training and gallery labels, queries and fold counts to one frozen digest. It checks cached profile shapes and finiteness, recomputes all 636 APs from saved scores using a separate tie-aware calculation and reconstructs 999 seeded reassignment means. This checks the saved design and scoring arithmetic. It does not refit the model or reconstruct the profiles from raw wells.

Cross-platform agreement requires a separate [reference comparison](../README.md). The `pilot_ranks` fingerprint represents the [stable descending sort order](https://numpy.org/doc/2.5/reference/generated/numpy.argsort.html). A tie can retain that order while changing AP. Inspect the AP and score fingerprints separately. Repeated folds and permutations do not establish independent biological replication.

## Synthetic tests

No data staging or network access is needed for the following tests once the replay dependencies and pytest are installed.

```bash
python -B -m pytest -p no:cacheprovider -q research/perturblm_replay/rx
```

The tests cover deterministic selection, mask order, repeated guide weighting, missing positives, tied scores, annotation exclusions, vocabulary support, permutation reconstruction, keyed Parquet alignment, and input and output guards.
