# Retrieval sensitivity checks

This is an offline follow-up to the five-fold description pilot. All computations use fixed query and gallery membership. These checks are exploratory. They reuse the pilot data and do not establish independent acquisition, statistical significance or biological causation.

## Run locally

Use the replay environment and complete [the language pilot](../rx/pilot.py) first. The input root must contain the pinned metadata file at `rx/rx.csv`. Supply the fresh private language output, including its `summary.json` and file digests. Also supply the [HGNC complete set](https://www.genenames.org/download/archive/) from 18 December 2026. The original [public object](https://storage.googleapis.com/public-download-files/hgnc/tsv/tsv/hgnc_complete_set.txt?generation=1797603829964486) may expire. The command verifies the exact SHA-256 below and stops if the snapshot differs.

```text
fc4222387a3a348f28f535ceb61155ac4924812ce980af51b7a36c9db09a2165
```

Set `DATA`, `PRIVATE` and `HGNC` to the authorized local data root, private work directory and HGNC file. Run from the repository root with Python 3.12. Choose a fresh output directory outside the checkout and separate from the inputs.

```sh
python research/perturblm_replay/sensitivity/run.py \
  --data-root "$DATA" --language "$PRIVATE/language" \
  --hgnc "$HGNC" --out "$PRIVATE/sensitivity"
python -m pytest -q research/perturblm_replay/sensitivity/test_sensitivity.py
```

Add `--matching-only` to omit the training exclusions. The matching check uses the private pilot score matrices and annotation worklist. The full check also requires the private pilot file `profile_cache.npz`. Do not commit, transfer or publish the inputs, pilot intermediates or generated directories. The tests use invented fixtures only.

## Reading the output

- `designs.tsv` contains all combinations of five matching factors within each fold. Each score row is compared against every candidate target's actual positive guides, with precision evaluated at the end of tied score groups. The assignment expectation averages each target's AP across allowed source rows including its own, then averages equally over the indicated targets. The column `gap` gives observed minus expected mAP.
- `draws.tsv` contains five sets of 999 descriptive reassignments for the function model. The seed starts at 20261224 and increases by one for masks 0, 1, 7, 15 and 31. Each simulation uses a bijection within each matching block. Replaying the unrestricted sequence must match the pilot draws within absolute 1e-12. Draw comparisons include numerical ties and omit singletons from the displayed means.
- `deletions.tsv` reports full-data fits, direct group removals, wording removals and three training-count controls for each removal. The whole-panel removal count sums fold-specific counts. A training gene can contribute to several folds. The `affected` and `unaffected` subsets always refer to original wording overlap. The function, length and constant columns are query-weighted mAP. A full refit must agree with local pilot scores within absolute 1e-12 before exclusions run. Each refit AP is checked against scikit-learn.
- `completed.json` records which calculations ran. Treat a directory without this file as incomplete. The comparison is against the supplied local pilot. Reproducing historical score matrices on other hardware requires a separate check.

## Matching definitions

The mask bits are 1 for positive guide count, 2 for cleaned word count above the fold median, 4 for held-out well count above the fold median, 8 for direct training-group overlap status and 16 for the exact set of held-out experiments. Median ties stay in the lower band. Missing HGNC group annotations form a separate status. Group membership uses approved primary symbols and direct group IDs only.

The `strict` population fixes target columns at those with another allowed assignment under mask 31. Its complement comprises the remaining scored targets. Each design retains all of its own allowed source rows, even when they come from outside the displayed target subset. The `design_movable` population instead changes with each design. Compare mask 15 with 31 on the same targets to isolate the arithmetic change when adding experiment matching. The small blocks do not guarantee exchangeability.

## Training exclusions

The group condition removes all training genes sharing a direct HGNC group with any supported target in that fold. The wording screen compares sets of consecutive five-word spans on unchanged cleaned descriptions. It flags a pair with Jaccard similarity of at least 0.50, or with at least five spans shared and at least 80% containment of the smaller set. Only directly flagged train–test pairs trigger removal. Repeated language may reflect genuine relatedness or shared templates. No manual eligibility decision follows from a flag.

Both analyses refit the training vocabulary, function ridge, length ridge and mean-profile control. The training-control normalization, gallery profiles, target set and scoring rules stay fixed. Comparison arms delete the same number of genes in each fold using ascending SHA-256 order of `plm-purge-v1|SEED|FOLD|GENE` with seeds 20261231, 20261232 and 20261233. Chance removal of a flagged gene is allowed. These controls match only training counts.

Use the [figure and aggregate report](REPORT.md) to inspect the fixed populations after the full refits complete.
