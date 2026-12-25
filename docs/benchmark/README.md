# Frozen CPJUMP1 comparison

[Overview](../../README.md) · [Source CSV](../data/strict_comparator_primary_2026-09-12.csv) · [Metadata roles](../data/comparator_metadata_roles_2026-09-16.tsv) · [Research protocols](../../research/README.md)

**Historical reference · 12 September 2026**

The table and figure report the nine previously released M0 estimates. No model was refitted to draw this figure.

![Mean average precision and query-bootstrap intervals for the nine archived comparators](strict-comparison.svg)

## Read the result

A query contributes to the mean only if it has an exact-treatment positive on another plate and at a different well address. The held-out gallery contains **1,079 queries**. Of these, **180 were evaluable** and **899 were excluded**. An excluded query has no defined average precision under this protocol.

| Historical method | Mean AP | 95% query-bootstrap interval |
| --- | ---: | ---: |
| TF-IDF | 0.157407 | 0.137431 – 0.179733 |
| MedCPT, train-only projection | 0.047166 | 0.030828 – 0.065623 |
| BioLORD-2023, train-only projection | 0.039978 | 0.024538 – 0.056171 |
| Projected BiomedBERT | 0.033156 | 0.019586 – 0.048473 |
| BioLORD-2023, unaligned | 0.017703 | 0.008486 – 0.030943 |
| BiomedBERT | 0.009196 | 0.005982 – 0.013334 |
| MedCPT, unaligned | 0.009152 | 0.005136 – 0.015074 |
| CellCLIP M0, WELL MEAN | 0.007622 | 0.005193 – 0.010682 |
| CellCLIP M0, WELL ATTENTION | 0.007000 | 0.004365 – 0.009778 |

## Limits of comparison

- The identifier-stripped M0 condition allows the gene field. The TF-IDF reference scores shared metadata. Projected text and image-based methods use different representations. Read the [information boundary](../EXPERIMENTAL_BACKGROUND_AND_METADATA.md) before comparing values.
- The intervals summarize resampling of eligible queries. They do not quantify uncertainty across independent acquisitions or test a paired difference between methods.
- Keep the earlier, less restrictive lexical evaluation, the [metadata support audit](../../research/strict_support_audit/README.md) and the [grouped profile analysis](../../research/perturblm_replay/cp/README.md) separate. Their denominators or galleries differ.
- Human identity review is outstanding. The historical condition remains gene-aware. An identity-free condition needs a separate version and review.

## Reproduce the display

Run `python scripts/render_strict_comparison.py` from the checkout root. This reads the frozen CSV. Use `python -m pytest -q tests/test_strict_figure.py` to check the figure. The [original plot](../assets/strict_comparator_map_2026-09-12.svg) and [previous overview](../history/benchmark-overview.md) remain available.

The [M0 provenance record](../PHASE3C_M0_PROVENANCE_2026-09-15.md) and [metadata audit](../METADATA_AND_PREPROCESSING_AUDIT.md) describe the original query policy and feature preparation.

## Visual conventions

The masthead reuses the [project mark](../../apps/web/public/favicon.svg) and the web app's [ink, paper, teal and violet palette](../../apps/web/tailwind.config.ts). The [earlier site](../../site/styles.css) supplies dark teal. The blue profile series recalls the original comparator plot. Darker accents keep text legible on paper. Every group has a written label and numerical values, so the comparison survives grayscale printing. The well pattern in the masthead is decorative.
