# Visualization guide

Every matrix run writes these figures to `<run>/plots/` (PNG and SVG) and embeds
the PNGs in `validation_report.html`. `python scripts/run_demo_pipeline.py --plots-dir plots`
regenerates the synthetic examples in `plots/`. Figures from synthetic data carry a
red **SYNTHETIC DEMO** watermark drawn on the image itself.

| Folder | Figure | Question it answers | How to read it |
| --- | --- | --- | --- |
| `01_coverage_performance_frontier` | mAP vs coverage and nDCG@10 vs graded coverage, one point per mode, split, seed | Is a method winning only because the test is easy? | Points to the upper right are better; honest tests move points left |
| `02_text_morphology_similarity` | Gene-by-gene similarity in text space and morphology space, plus pair scatter and Mantel test | Do genes that read alike also look alike? | High Mantel r means a text-to-morphology bridge is possible in principle |
| `03_target_rank_distribution` | Cumulative share of queries whose correct treatment lands within rank k | Where does the right answer land? | Curves higher and further left are better; AP = 1/rank here |
| `04_forest_paired_differences` | Paired differences vs the treatment centroid and vs TF-IDF, Rubin-combined intervals | Which differences are real after uncertainty and multiplicity? | Intervals crossing zero are not established; diamonds are Holm-significant in most seeds |
| `05_per_gene_waterfall` | Per-gene AP of the best bridge minus TF-IDF | Which biology is recoverable? | Bars above zero are genes the bridge handles better |
| `06_plate_map_heatmaps` | Per-query AP on the 384-well layout | Are there spatial artefacts (edges, rows, columns)? | Look for stripes or edges; gray wells have no evaluable query |
| `07_leakage_breakdown` | Top-1 treatment: correct, same-gene sibling, same plate, unrelated | Are errors near-misses or noise? | "Same plate" must be zero under the strict filter |
| `08_model_selection` | Bayesian evidence curve; inner-CV tuning results per bridge | Was model selection sensible? | Selected values should not sit on the edge of a grid |
| `09_query_explorer` | Screenshot of the Streamlit explorer | What does a user see? | Run it yourself: `streamlit run prototype/query_explorer.py` |

Design rules: a fixed colorblind-validated categorical order for bridges, gray shades for
references, one axis per chart, sequential blue for magnitudes, diverging blue-red for
similarities, recessive grid, and titles/subtitles that state the question.
