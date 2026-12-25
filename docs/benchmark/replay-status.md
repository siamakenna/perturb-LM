# What has been reproduced

[Benchmark table](README.md) · [Publication audit](publication-audit.md) · [Replay commands](../../research/perturblm_replay/README.md) · [Research workflows](../../research/README.md)

**Local CPU review · 24 December 2026**

This record separates software checks, agreement with archived outputs and unresolved scientific questions. The frozen comparator table remains the public numerical reference. The local replays used existing data and cannot establish independent replication.

## Completed

| Workflow | Verification performed | What remains uncertain |
| --- | --- | --- |
| [Strict metadata support](../../research/strict_support_audit/README.md) | Recalculated every three-plate assignment and checked AP with an independent implementation. The fixed split recovers the public TF-IDF value and denominator. | Positive support depends on the gallery and exclusions. |
| [Grouped validation](../../research/perturblm_replay/cp/README.md) | Replayed the development splits, model controls and vocabulary-order comparison. The reserved plates stayed out of fitting. | Labels can recur between training and validation. Released features share upstream selection. |
| [Description pilot](../../research/perturblm_replay/rx/README.md) | Recomputed held-out AP, score ordering and the seeded reassignment means. They match the archived pilot. | Some raw scores still exceed the historical tolerance. Descriptions require review. |
| [Numerical precision](../../research/perturblm_replay/rx/precision.py) | Compared query eligibility and all four endpoints across local precisions and requested thread settings. The double-precision endpoint arrays match the reference. | Single-precision AP differs from the historical reference. Exact cross-platform acceptance remains open. |
| [Sensitivity](../../research/perturblm_replay/sensitivity/README.md) | Repeated the fixed-target comparisons and training exclusions. Rechecked the comparison with fixed source rows and omitted one evaluation fold at a time. | Wording, family membership and training composition can overlap. Matching leaves fewer possible assignments. |

The public software is designed to regenerate outputs from independently staged inputs. No generated pilot scores, annotation records, feature arrays, prediction files, model weights or private run logs accompany it. Whole-panel fingerprints can test exact equality against an available reference. When a digest differs, it cannot quantify the discrepancy.

## Priorities for review

1. Complete the [two-pass description review](../../research/perturblm_replay/rx/REVIEW.md) before inspecting identified outcomes. Freeze the decisions and version any resulting eligibility changes.
2. Recheck numerical agreement on a separate Linux x86-64 environment. Record the CPU, BLAS backend, requested and observed thread counts, dtype and input digests. Preserve the existing tolerances.
3. Assess support for an independently acquired gallery before selecting a new model. Define relevance, eligible queries, exclusions and controls first. Keep the historical split frozen.
4. Retain aggregate-only status wherever the original prediction vectors are unavailable. The [historical display](README.md) redraws released values. It does not recreate unavailable models or confidence intervals.
