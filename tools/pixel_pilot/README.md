# Image search pilot

Start with one field of interest. Rank other fields by visual resemblance without supplying a sample name, gene or treatment. A reviewer can inspect masks and decide whether the shortlist is useful. This exploratory tool cannot assign mechanisms or identify treatments.

## Run locally

Open site/pilot.html directly in a browser. Select a shape, dim the query, then turn on intensity. The browser uses a lightweight connected-component approximation. Its local-file mode allows identical fields to demonstrate invariance. Do not use that mode to estimate accuracy. Python uses the package transformer and rejects identical pixel arrays.

From the repository root with Python 3.12, run

```bash
python3.12 -m venv .pixel-env
source .pixel-env/bin/activate
python -m pip install -e '.[pixel]' pytest
python -m pytest -q tools/pixel_pilot tests/test_static_site.py tests/test_claims_language.py
python tools/pixel_pilot/search.py
python tools/pixel_pilot/search.py query.png ref1.png ref2.png ref3.png
```

Replace the four example paths with your images. Use opaque, bright-on-dark single-channel 8-bit PNGs, matched in scale and dimensions. Use at least two references. Output numbers are one-based in gallery argument order. Ties keep input order. Small galleries can produce unstable scaling. For multichannel TIFFs see the [pixel workflow](../../docs/PIXEL_ONLY_MVP.md).

## Evidence boundary

The distance function takes two batches of numeric pixels and a feature switch. No path, treatment or acquisition label enters that function. It fits the existing transformer on the reference gallery only. Geometry retains object count, foreground fraction, mean and standard deviation of object area, mean eccentricity, solidity and perimeter. Intensity still influences segmentation. Both modes use Euclidean distance.

The diagnostic generates 24 reference fields and 36 different queries across three shape classes (seeds 43 and 71). It also divides one [public quantitative phase image](https://scikit-image.org/docs/stable/api/skimage.data.html#skimage.data.cell) from Müller et al., 2018, [doi:10.1364/OE.26.010729](https://doi.org/10.1364/OE.26.010729), into twelve non-overlapping 160-pixel squares from the upper left. Each dimmed tile is deliberately matched to its own source. Some tiles contain only background. This checks invariance to one transform. It cannot measure biological generalization.

| Diagnostic | All features, top 1 | Geometry, top 1 | All mAP | Geometry mAP |
| --- | ---: | ---: | ---: | ---: |
| Generated queries | 34/36 | 36/36 | 0.7303 | 0.8484 |
| Same queries after 0.45x + 18 | 12/36 | 36/36 | 0.4043 | 0.8484 |
| Transformed tiles | 4/12 | 12/12 | 0.5083 | 1.0000 |

Observed with Python 3.12.16, NumPy 2.5.0, SciPy 1.18.1, scikit-image 0.26.0 and scikit-learn 1.7.2. The script checks reversed batch order and independently recomputes grouped-tie average precision within 1e-12. All queries had a positive by construction. The two synthetic rows reuse the same fields. Keep these diagnostics separate from frozen CPJUMP1 results.

## Partner study

We seek one partner with two independent acquisitions, approved compute, blinded review time and six weeks of analyst support.

1. Weeks 1–2. Verify permissions. Deduplicate wells and related crops, audit acquisition overlap, match pixel scale and hold out a complete acquisition. Define hits, minimum support, time savings and quality thresholds before scoring.
2. Weeks 3–4. Lock the gallery, software, settings and query eligibility. Compare geometry, full features, intensity alone and random ranking. Check for plate, border and illumination effects. Blind reviewers to methods and identities. Keep the evaluation key separate.
3. Weeks 5–6. Deliver a local review queue, mask failures and paired time and precision-at-five differences with uncertainty clustered by experimental unit. Count unsupported queries, report controls separately and avoid generalizing from one held-out acquisition. Stop if support is inadequate or the agreed thresholds fail.
