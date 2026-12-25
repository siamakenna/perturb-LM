# Research workflows

[Project overview](../README.md) · [Documentation](../docs/README.md) · [Evaluation protocol](../docs/EVALUATION_PROTOCOL.md)

Choose a workflow by its inputs and endpoint. The analyses below use different galleries and eligibility rules. Compare scores only within the protocol that produced them.

## Local CPU replay

Start with the [complete replay commands](perturblm_replay/README.md). Use Python 3.12 and the [pinned dependencies](perturblm_replay/requirements.txt). Keep replay data and run directories outside the checkout. The [input checker](perturblm_replay/inputs.py) validates file sizes and SHA-256 digests offline by default. Fetching missing files requires an explicit request and authorization under the applicable data terms.

| Workflow | Required inputs | What it checks |
| --- | --- | --- |
| [RxRx3-core precision comparison](perturblm_replay/rx/README.md) | Three pinned RxRx3-core files | Agreement across numerical precision and thread settings |
| [Description pilot](perturblm_replay/rx/README.md) | RxRx3-core metadata and CellProfiler features, CPJUMP1 metadata and the frozen UniProt snapshot | Retrieval of measured profiles from function descriptions against length and constant-profile controls |
| [Sensitivity analyses](perturblm_replay/sensitivity/README.md) | Private pilot output, RxRx3-core metadata and the pinned HGNC snapshot | Effects of matching, gene-group overlap and shared wording |
| [Grouped CPJUMP1 validation](perturblm_replay/cp/README.md) | Nine development plates and CPU PyTorch | Prediction of measured morphology on held-out development plates |

The precision runs and grouped validation can proceed independently of the description pilot. Run the pilot before the sensitivity analyses. Keep run directories, row-level scores, profiles and logs private.

## Metadata support audit

The [CPJUMP1 support and lexical sensitivity audit](strict_support_audit/README.md) counts eligible positives across three-plate galleries and evaluates TF-IDF on metadata. Its gallery contains metadata descriptions. The grouped validation above uses measured profiles.

## Exploratory cross-guide studies

- [U2OS](phase5_3_exploratory/README.md) examines agreement between distinct recorded guides with the same source gene label, query ambiguity and position sensitivity.
- [A549](phase5_3_a549/README.md) examines a second cell context on separate plates.
- [Cross-context agreement](phase5_3_context_agreement/README.md) compares completed result tables after verifying their digests. It requires both studies and does no profile rescoring.

These studies use source annotations. Their descriptive comparisons do not establish editing efficacy or a biological mechanism.
