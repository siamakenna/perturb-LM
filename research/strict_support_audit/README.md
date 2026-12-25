# CPJUMP1 support and lexical sensitivity

[CPU replay guide](../perturblm_replay/README.md) · [Source manifest](inputs.json) · [Synthetic tests](test_census.py)

This exploratory audit accompanies issues [#30](https://github.com/siamakenna/perturb-LM/issues/30) and [#52](https://github.com/siamakenna/perturb-LM/issues/52). It checks whether any same-treatment match survives the two spatial exclusions and evaluates lexical controls on that supported population. It leaves the frozen benchmark code unchanged.

## Run

Prepare the [replay environment](../perturblm_replay/README.md) and its `DATA` and `PRIVATE` directories. The first command below retrieves the public profiles if they are missing. Omit `--fetch` to verify existing files offline. Use a fresh output path and leave Python assertion checks enabled.

```bash
D=research/strict_support_audit
python "$D/test_census.py"
python research/perturblm_replay/inputs.py --data-root "$DATA" --parts cp --fetch
python "$D/census.py" "$DATA/cp" "$PRIVATE/support"
```

A CP-only environment with the same private root and `export PYTHONPATH="$PWD/src"` can use Python 3.12, `python -m pip install -r "$D/requirements.txt"` and `python "$D/fetch.py" "$DATA/cp"` with curl. This alternative checks 12 public Git LFS pointers at their pinned revision. Both routes check hashes before scoring.

## Method

- A DuckDB join finds exact treatment labels on different plates and at different well addresses. Each three-plate test set forms its own gallery. Every treatment has a single verified metadata tuple. Scoring one vector per eligible label is equivalent to max pooling its identical well scores.
- M0 fits unigram and bigram TF-IDF on both copies of the test roster. The training-only variant fits on training wells and assigns zero similarity to zero vectors. The opaque-code control consistently replaces the gene field. Gene-only scoring retains the standard empty-text fallback.
- M0 average precision is checked per supported query against scikit-learn. Ties include all labels at the positive threshold. Random ordering uses the harmonic-number expectation. An all-tied gallery gives the reciprocal candidate count.
- Unsupported groups have no mAP. Control and treatment rows use the full gallery. The same wells can occur in many assignments, so these assignments are dependent.

Read `summary.json` for aggregate support and the fixed historical comparison. Keep `assignments.csv` and `local_checks.npz` private. The [grouped analysis](../perturblm_replay/cp/README.md) uses measured morphology and a different population.
