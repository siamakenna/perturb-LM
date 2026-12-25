# CPJUMP1 support and lexical sensitivity

[CPU replay guide](../perturblm_replay/README.md) · [Source manifest](inputs.json) · [Synthetic tests](test_census.py)

This exploratory audit accompanies issues [#30](https://github.com/siamakenna/perturb-LM/issues/30) and [#52](https://github.com/siamakenna/perturb-LM/issues/52). It checks whether any same-treatment match survives the two spatial exclusions and evaluates lexical controls on that supported population. It leaves the frozen benchmark code unchanged.

## Run

Prepare the [replay environment](../perturblm_replay/README.md) and its `DATA` and `PRIVATE` directories. The input checker retrieves missing public profiles when given `--fetch`. Omit `--fetch` to verify existing files offline. Use a fresh output path and leave Python assertion checks enabled.

```bash
D=research/strict_support_audit
python "$D/test_census.py"
python research/perturblm_replay/inputs.py --data-root "$DATA" --parts cp --fetch
python "$D/census.py" "$DATA/cp" "$PRIVATE/support"
```

A CP-only environment with the same private root and `export PYTHONPATH="$PWD/src"` can use Python 3.12, `python -m pip install -r "$D/requirements.txt"` and `python "$D/fetch.py" "$DATA/cp"` with curl. This alternative checks 12 public Git LFS pointers at their pinned revision. Both routes check hashes before scoring.

## What is scored

Each assignment holds out three plates and uses those plates as the gallery. A DuckDB join finds exact-label matches on a different plate and at a different well address. An independent count checks eligibility for **every** well, including those the join omits. Within each label, subtract the number of wells on the query plate and the number at the query address from the total, then add one because both counts included the query. A positive count makes the query evaluable.

The gallery represents **metadata**. Each exact label has a single verified metadata tuple. After both exclusions, a label is admissible if at least one of its wells remains. All its wells have identical lexical scores, so scoring one vector per admissible label gives the same maximum as pooling its wells. The control and treatment strata use this same full gallery.

The one positive label contributes [average precision](https://scikit-learn.org/1.7/modules/generated/sklearn.metrics.average_precision_score.html) equal to 1 divided by the number of labels at or above its score, including ties. The runner checks M0 against scikit-learn for every supported query. For *n* admissible labels, a uniform random ordering has expected AP equal to the harmonic number *Hₙ* divided by *n*. An all-tied gallery gives 1/*n*.

## Reading the sensitivity checks

- M0 fits word unigrams and bigrams on both copies of the held-out roster, one for queries and one for candidates. This exposes the test vocabulary and document frequencies. The [default tokenizer](https://scikit-learn.org/1.7/modules/generated/sklearn.feature_extraction.text.TfidfVectorizer.html) drops single-character words. The training-only variant fits on the other nine plates. A zero vector receives zero similarity to every candidate.
- The opaque code consistently renames each observed gene on both sides of retrieval. It preserves identity matches. The runner requires identical M0 and coded AP for every supported query. Removing the gene field tests a different question. The gene-only control uses the standard fallback text when no usable gene remains.
- `fixed_set_label_mAP` averages over supported **query wells**, with one candidate score per label. Labels represented by more supported queries carry more weight. A stratum without a positive has undefined mAP. The assignment counts include repeated appearances of the same physical wells, so treating them as independent observations would overstate precision.

Read `summary.json` for aggregate support and the fixed historical comparison. Keep `assignments.csv` and `local_checks.npz` private. The [grouped analysis](../perturblm_replay/cp/README.md) uses measured morphology, a different population and a label-weighted treatment mean.
