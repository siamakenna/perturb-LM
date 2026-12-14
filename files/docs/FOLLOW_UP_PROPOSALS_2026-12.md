# Follow-up proposals (not implemented)

These ideas came out of the December 2026 strict-path review. None changes the
benchmark definition yet; each would need its own issue before implementation.

## 1. Real biological descriptions for `M1_BIOLOGICAL_CONTEXT`

`sklearn_api/queries.py` already reserves the `M1_BIOLOGICAL_CONTEXT` policy. It
requires a `biological_context` field and an `annotation_provenance` field, and
no code fills them yet.

Proposal:

- Build gene-level descriptions from public, versioned sources: Gene Ontology
  biological-process terms, UniProt "Function" summaries, Reactome pathway names.
- Record source, release, and retrieval date in `annotation_provenance`.
- Strip the gene symbol, aliases, and any identifier in the existing audit
  universe from the description, so the text carries function, not identity.
- Run M1 under `held_out_gene`. In that condition TF-IDF on gene names cannot
  match, and a text model has to use what the description says.

Risk to check: descriptions of closely related genes can be near-identical, which
would make retrieval easy for lexical reasons again. Report TF-IDF on the M1 text
as the lexical control.

## 2. Split design that raises coverage

Under `held_out_plate`, a query counts only if the same treatment appears on
another held-out plate. Plates are currently chosen at random, which leaves
16.7% coverage (180 of 1,079).

Proposal:

- Choose test plates so that each test treatment lands on at least two test
  plates (a covering-design or greedy assignment over the plate-by-treatment
  incidence matrix), subject to the existing 25% test fraction.
- Add leave-one-plate-out evaluation where the gallery is all other plates.
- Report mAP together with coverage, and plot mAP against coverage across
  several seeds, so a method cannot look better simply because fewer queries
  were scorable.

## 3. Clustered confidence intervals

`sklearn_api/evaluation.py` already supports
`QueryBootstrap(resampling_unit="treatment_cluster")`, and the extended runner
now offers `--bootstrap-unit treatment_cluster`. The published intervals,
however, still resample individual queries. Queries from the same treatment are
correlated, so query-level intervals are too narrow.

Proposal:

- Re-report the strict intervals with treatment-cluster resampling.
- Add a two-way (gene x plate) cluster bootstrap as a sensitivity check.
- Add a permutation null for mAP given each query's number of positives, so
  readers see what chance looks like.

## 4. Further C++ work

Done in this proposal: the scoring loop and the bootstrap (`cpp/perturb_fast.cpp`,
with NumPy twins). Remaining candidates:

- Two-way cluster bootstrap and permutation nulls (same kernel pattern).
- Optimal-transport (Wasserstein) comparisons on single-cell data, if the
  benchmark moves beyond well-level profiles.

Matrix factorizations (ridge, the Bayesian projection, PCA, PLS, CCA) already
run in compiled BLAS/LAPACK through NumPy and would gain little.
