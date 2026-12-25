# Retrieval sensitivity figure

Run the [full sensitivity analysis](README.md) first. From the checkout root, set
`PRIVATE` to the external work directory used for that run. Choose a fresh
destination outside the checkout and the input directory.

```sh
python research/perturblm_replay/sensitivity/report.py \
  --root "$PRIVATE/sensitivity" --out "$PRIVATE/diagnostics"
python -B -m pytest -p no:cacheprovider -q research/perturblm_replay/sensitivity/test_report.py
```

The standard-library renderer requires a full-run marker in `completed.json`
and reads pooled rows from `deletions.tsv` and `designs.tsv`. It produces
`sensitivity.svg` and `summary.json` with full-precision aggregate metrics.
Only reviewed aggregates should leave private storage.

- **A and B** use a shared zero-based scale for function mAP. B includes only
  targets with a training wording match before exclusions. Each size control
  averages three refits matched on deletion count per fold. JSON lists those
  runs in ascending seed order. Removal totals count a gene once per fold.
- **C** holds the displayed targets fixed at those with another assignment
  under all five restrictions. The exact mean includes self-assignments and
  uses all source rows allowed by each design. Adding experiment matching can
  change this mean even with identical observed retrieval. The comparison
  cannot establish exchangeability or an effect on the excluded targets.
