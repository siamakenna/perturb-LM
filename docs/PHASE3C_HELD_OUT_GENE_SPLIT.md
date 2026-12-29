# Exploratory Phase 3C held-out gene split

This independent split builder addresses the held-out-gene proposal in
[PR #109](https://github.com/siamakenna/perturb-LM/pull/109).
Package 2 starts with assignment and validation only. It does not change the
frozen Benchmark V2 files, historical Phase 3C runner, relevance definition,
query policies, model fitting, public results, or existing splits. The target
question is generalization to canonical genes absent from **alignment training**,
not absence from an encoder's pretraining corpus or biological understanding.

## Inputs and provenance

The function accepts a caller-provided, single Phase 3C profile population and
a separately prepared, versioned, treatment-level target annotation table.
It performs no downloads, external annotation lookups, encoding, retrieval,
model fitting, filesystem writes, or publication.

Profile columns (text identifiers): `profile_id`, `treatment`, `batch`, `plate`,
`well`. Profile IDs must be unique and nonmissing; treatment labels use the
existing Phase 3C inclusion rule and exact stripped identities. The caller
must provide canonical treatment and physical plate/batch IDs. Raw
`Metadata_gene` and morphology values are not used to choose the split. If
present, the `dataset` column must identify a single dataset. The intended
population is the existing approved single Phase 3C dataset, not a
cross-dataset transfer evaluation.

Annotation columns:

| Column | Meaning |
| --- | --- |
| `treatment` | Exact stripped treatment identity matching the profile table |
| `status` | `resolved`, `unresolved`, `multi_target`, or `non_targeting_control` |
| `species_taxid` | Canonical positive taxon ID as text, required for a resolved row |
| `gene_id` | One canonical gene identifier token, required for a resolved row |

A resolved row asserts one independently verified target. The caller must
resolve aliases and versions to stable identifiers in a **single** declared
gene namespace before calling the builder. IDs are conservatively case-folded
within that namespace and paired with the taxon ID; orthologs across species
are not treated as the same gene. Non-resolved status rows must leave both
target fields empty. Multiple identical resolved records for a treatment may
be present; multiple distinct canonical targets cause exclusion of the entire
treatment. No parsing or inference of multi-gene strings is performed.

Both `annotation_release` and `gene_namespace` are required, nonempty provenance
identifiers. The annotation digest binds the normalized supplied records,
including duplicate and unused records, the release, and the namespace.
It does not prove the annotation is accurate or bind the original source file
bytes. Before any approved real run, validate treatment identity, canonical
mapping completeness, alias reconciliation, source/version, and real input
checksums independently. Use a namespace with identifiers whose case-folded
form can safely be used as a conservative grouping key. Do not infer missing
annotations from treatment names or treat missing metadata as proof of a control.

## Split and exclusion policy

- Apply the historical nonmissing-treatment-label inclusion rule first.
- Exclude the entire treatment from **both** train and test when its mapping is
  absent, unresolved, conflicting, explicitly multi-target, has more than one
  canonical target, or represents a known non-targeting control. Missing
  treatment labels are excluded separately. These exclusions define a new
  exploratory cohort; do not compare its results as if they used the original
  frozen evaluation population. Control retention and multi-target connected
  grouping are separate scientific policy decisions.
- For eligible profiles, require complete physical layout metadata. Normalize
  batch and plate casing/whitespace and use the existing canonical well
  function. Reject conflicting canonical genes at one physical well before
  selecting a seed-conditioned split. No physical well may straddle partitions.
- Sort distinct (taxon, canonical gene ID) keys and deterministically shuffle
  with the supplied nonnegative integer seed. Hold out approximately 25% of
  eligible gene groups (rounded and bounded to at least one gene on each side).
  This is not 25% of profiles or necessarily 25% of treatments. Use the existing
  split validator for disjoint canonical genes, treatment groups, profile IDs
  and physical wells. Fewer than two eligible genes yields an explicit
  unavailable split, not a fabricated test result. Exclusions remain visible.

The returned assignment frame contains only normalized metadata and split
dispositions, one row per input profile, sorted by profile ID. Excluded
profiles carry machine-readable reasons; eligible profiles in an unavailable
split retain their identities and are counted separately. The summary reports
annotation and membership SHA-256 digests, seed, policy, requested holdout
fraction, original and eligible population counts, per-partition profile/gene/
treatment counts, exclusions by reason, and unused annotation treatments.

The membership digest binds sorted profile identities, layout, treatments,
canonical genes, and dispositions, not morphology values. It complements
rather than replaces a full input manifest, code hash, environment fingerprint,
and query inventory checksum. Keep assignments private.

## Synthetic use

```python
from perturb_lm.modeling.held_out_gene import build_held_out_gene_split

# profiles and annotations are caller-provided, authorized local DataFrames.
result = build_held_out_gene_split(
    profiles,
    annotations,
    annotation_release="synthetic-release-v1",
    gene_namespace="SYNTHETIC",
    seed=0,
)
# Inspect result.status and result.summary; keep result.assignments private.
```

```bash
python -m pytest tests/test_phase3c_held_out_gene.py -q
python -m ruff check src/perturb_lm/modeling/held_out_gene.py tests/test_phase3c_held_out_gene.py
python -m pytest tests/test_benchmark_v2.py::test_frozen_reference_is_read_only_and_queries_remain_gene_aware tests/test_benchmark_v2_review.py::test_frozen_files_still_match -q
```

The code also supports standard-library unittest. The synthetic acceptance
cases cover alias grouping with verified identities, multi-target and missing
mappings, complete exclusion accounting, deterministic repeated seeds,
membership/provenance hashes, malformed rows and physical-well overlap.
No real annotations or data are included. An approved real cohort and
a separately reviewed strict-runner integration are needed to evaluate
retrieval, enforce train-only fitting, audit text leakage, and report same-
protocol metrics and denominators. This split alone establishes none of those
scientific outcomes.
