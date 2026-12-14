# Changelog

## 0.2.0a1 — candidate, not published

- Installable pixel analysis and reference image search, masks, measurements and reports.
- Bundled API policy resources and one package-version source.
- Explicit estimator state, input-order and retrieval-scoring contracts.
- Wheel/sdist build provenance and independent base/pixel artifact-install checks.
- Alpha scope, compatibility, limitations and publication instructions:
  [Phase 4 release readiness](docs/PHASE4_RELEASE_READINESS.md).



## 2026-12 (production round) — proposed, synthetic tests only

- Production direction agreed: validation toolkit and public benchmark lead; search is gated
  ([production direction](docs/PRODUCTION_DIRECTION.md)).
- Experiment tracking (local JSON or MLflow), data/model content-hash manifests, environment
  fingerprints, plate drift monitoring (`src/perturb_lm/ops/`).
- Validation report stage at the end of every matrix run (HTML with provenance, results,
  comparisons, checklist, sign-off) and a nine-figure catalog (`src/perturb_lm/viz/`, `plots/`).
- Search product prototype: index builder, audited search engine, FastAPI service, Streamlit
  query explorer (`src/perturb_lm/search/`, `scripts/serve_search.py`, `prototype/query_explorer.py`).
- Hashed dependency locks (`requirements/lock/`), Docker/Apptainer images (`docker/`).
- CI workflow `extensions.yml`: Python 3.10-3.12 x NumPy/C++ backends, sanitizers, native builds,
  lock freshness, nightly synthetic pipeline with golden regression, container builds.
- Synthetic CPJUMP1-shaped demo world (`src/perturb_lm/demo.py`, `scripts/run_demo_pipeline.py`).
- See [operations guide](docs/OPERATIONS.md) and [visualization guide](docs/VISUALIZATION_GUIDE.md).

## 2026-12 — proposed, synthetic tests only

- New extended strict runner (`modeling/phase3c_extensions.py`,
  `scripts/run_phase3c_extended_alignment.py`). Frozen Benchmark V2 files are unchanged,
  and the historical modes are tested to give identical per-query results.
- Morphology-only reference modes: treatment centroid and permitted-text centroid.
- Bayesian Normal-Inverse-Wishart projection with marginal-likelihood tightness
  (`modeling/bayesian_projection.py`); the fixed `alpha=1.0` ridge mode is unchanged.
- PLS, CCA, contrastive, and reduced-rank gradient-boosted projections under the strict rules.
- `held_out_gene` split.
- 200,000-draw bootstrap by default, optional treatment-cluster resampling.
- Optional C++ scoring, graded-relevance, and bootstrap kernels with NumPy twins (`cpp/`, `fastpath/`).
- Nested grouped hyperparameter tuning (`modeling/phase3c_tuning.py`).
- Graded relevance (same gene = 0.5) with nDCG and gene-hit@k, reported next to exact metrics.
- Bootstrap p-values with Holm adjustment; multi-seed aggregation with Rubin's rules.
- Biowulf-ready run matrix: config, preflight, embedding cache, resumable cells, Slurm script
  (`modeling/phase3c_matrix.py`, `scripts/run_phase3c_extensions_matrix.py`,
  `configs/extensions/`, `slurm/extensions/`).
- No CPJUMP1 results yet. See [strict-path extensions](docs/STRICT_PATH_EXTENSIONS_2026-12.md),
  [follow-up proposals](docs/FOLLOW_UP_PROPOSALS_2026-12.md), and
  `docs/tex/strict_path_extensions.tex`.

## 2026-09-12

- Completed strict M0 MedCPT, BioLORD-2023, and CellCLIP comparator runs.
- Added a comparator-specific metadata and information-boundary framework.
- Distinguished source-author metadata terminology from Perturb-LM causal-role classifications.
- Recorded CellCLIP M0 WELL_MEAN and WELL_ATTENTION results under the frozen 1,079/180 strict contract.
- Added public-safe aggregate comparator data and figure.
- Kept the metadata-rich CellCLIP `PUBLISHED` prompt as a separate pending secondary ablation.

## 2026-09-11

- Reproduced the strict held-out-plate benchmark with same-plate and same-well retrieval candidates excluded: 1,079 total queries and 180 evaluable queries.
- Recorded identifier-stripped TF-IDF mAP 0.1574, unaligned BiomedBERT mAP 0.0092, and projected BiomedBERT mAP 0.0332.
- Added public-safe aggregate benchmark summaries and figures.
- Recorded immutable MedCPT and BioLORD-2023 revisions and successful offline model validation; comparator performance remains pending.
- Added the metadata and preprocessing audit framework.

All notable public changes to Perturb-LM will be recorded here.

## Unreleased

### Added

- Two-person contribution and governance guidance.
- Security reporting policy and citation metadata.
- Pull-request and structured issue templates.
- Dependency update configuration and agent guardrails.
- Collaborator handoff documentation.

## 0.1.0 — Public Prototype Foundation

- Added the public synthetic research prototype.
- Added passing Python and web continuous integration.
- Documented the validated identifier-stripped TF-IDF baseline.
- Added the bounded Phase 3C frozen biomedical retrieval plan.

Learned biomedical model results remain pending.
