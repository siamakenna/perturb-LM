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
python -B -m pytest -p no:cacheprovider -q research/perturblm_replay/sensitivity/test_sensitivity.py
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

## Source support and fold influence

After a full run, use this optional audit to check the matching comparison and
the stability of the training exclusions. It reuses the fixed scores and refits.
It writes a separate aggregate `summary.json` without changing earlier results.

```sh
python research/perturblm_replay/sensitivity/robustness.py \
  --data-root "$DATA" --language "$PRIVATE/language" \
  --hgnc "$DATA/hgnc_complete_set.txt" --root "$PRIVATE/sensitivity" \
  --out "$PRIVATE/robustness"
python -B -m pytest -p no:cacheprovider -q research/perturblm_replay/sensitivity
```

### Three comparisons on the same targets

All three designs report function mAP on the targets movable under mask 31.
The first and last reproduce the original assignment expectations. The middle
one separates the change in available source rows from the change in matching
within those rows.

| Output | Allowed score rows | Matching within fold |
| --- | --- | --- |
| `four_factors` | All rows in a contributing block | Mask 15 |
| `four_factors_strict_sources` | Only rows from the displayed targets | Mask 15 |
| `five_factors` | Only rows from the displayed targets | Mask 31 |

The expected outside and self fractions are probabilities for a uniformly
selected displayed target under independent uniform bijections within blocks.
The main comparison includes self-assignments. As a separate diagnostic,
`mean_without_self_assignments` averages each target over the other rows in
its block. This is the mean under uniform permutations with no fixed points
within each contributing block. Small blocks can leave very few alternatives.

`assignment_sd` measures the spread of reassigned mAP conditional on the
observed score matrices. To calculate it, zero columns outside the displayed
subset, then subtract row and column means and add the grand mean within each
square block. For a block of size *m*, its assignment sum has variance equal
to the sum of squared centered entries divided by *m − 1*.
Sum independent block variances, take the square root and divide by the
displayed target count. This uses the deterministic-array case of
[Chen and Fang, equation 1.2](https://arxiv.org/pdf/1111.3159#page=2).
The dispersion excludes sampling, refitting and acquisition uncertainty.
Matching on measured factors alone cannot establish the exchangeability
needed for permutation inference, as discussed by
[Winkler et al.](https://pubmed.ncbi.nlm.nih.gov/26074200/).

### Influence of individual folds and controls

For each contrast, `pooled` weights targets equally. The two `omit_one`
fields give the extrema when each held-out fold's contribution is excluded
in turn, reweighting by remaining target count. Fits, redactions, galleries
and matching blocks stay fixed. These ranges describe influence only.
Overlapping training sets make naive independent-fold confidence intervals
unreliable. See [Bengio and Grandvalet](https://jmlr.org/papers/v5/grandvalet04a.html).

For each removal, the audit subtracts the full fit, the mean size control
and each individual size control in ascending seed order. All contrasts use
function mAP. The two wording subsets partition the scored targets before
any deletion. Wording and group overlap can coincide. Count matching leaves
training composition uncontrolled, and three seeds provide limited coverage.
Avoid attributing any change to a unique cause or generalizing beyond the
scored targets.

The audit also writes `robustness.svg`. All three rows share a linear mAP
scale centered at zero. Dots give pooled gaps and capped lines span the
estimates obtained by omitting each evaluation fold once. The target set
is common to the three designs. Source counts refer to contributing blocks.
The ranges describe fixed-fit sensitivity and carry no confidence level.
