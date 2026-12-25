# Perturb-LM documentation

[Project overview](../README.md) · [Research workflows](../research/README.md) · [Historical benchmark overview](history/benchmark-overview.md)

## Start here

| Goal | Guide |
| --- | --- |
| Read the frozen results | [Comparator table and figure](benchmark/README.md) and [replay status](benchmark/replay-status.md) |
| Review open scientific and numerical risks | [Publication audit and regression tests](benchmark/publication-audit.md) |
| Understand what the benchmark measures | [Evaluation protocol](EVALUATION_PROTOCOL.md) and [claims ladder](CLAIMS_LADDER.md) |
| Try the package with synthetic data | [Python API](PACKAGE_API.md) and [image retrieval example](PIXEL_PACKAGE_EXAMPLE.md) |
| Check a local installation | [Local verification checklist](KNOWN_GOOD_LOCAL_RUN.md) and [CI smoke tests](CI_AND_REMOTE_SMOKE.md) |
| Reproduce a research analysis | [CPU replay and exploratory studies](../research/README.md) |

Synthetic checks exercise the software. For scientific interpretation, check the query fields, gallery, split and eligible population for the specific analysis.

## Data and reproducibility

- [Dataset scope](DATASETS.md), [data provenance](DATA_PROVENANCE.md) and [metadata and preprocessing audit](METADATA_AND_PREPROCESSING_AUDIT.md)
- [Environment capture](ENVIRONMENT_REPRODUCIBILITY.md) and [local artifact map](ARTIFACT_MAP.md)
- [RxRx setup for the original benchmark](REAL_RXRX_SETUP.md) and [RxRx3-core replay inputs](../research/perturblm_replay/rx/README.md)
- [Collaborator handoff](COLLABORATOR_HANDOFF.md) and [project governance](GOVERNANCE.md)

## Benchmark methods and reviews

- **Benchmark V2** · [Foundation](BENCHMARK_V2_PHASE1.md), [scientific contracts](BENCHMARK_V2_SCIENTIFIC_CONTRACTS.md) and [model registry](BENCHMARK_V2_MODEL_REGISTRY.md)
- **Reproducibility** · [V2 provenance reconciliation](BENCHMARK_V2_PROVENANCE_RECONCILIATION.md) and [final review](BENCHMARK_V2_FINAL_REVIEW.md)
- **Query construction** · [Phase 3C audit of the historical gene-aware M0 queries](PHASE3C_M0_PROVENANCE_2026-09-15.md)
- **Comparators** · [Phase 4 operator tools](PHASE4_COMPARATOR_TOOLS.md) and [offline adapters](PHASE4_OFFLINE_ADAPTERS.md)

## Cohort and guide audits

- [CPJUMP1 cohort audit](PHASE5_CPJUMP1_COHORT_AUDIT.md) and [query identifiability](PHASE5_QUERY_IDENTIFIABILITY_AUDIT.md)
- [Guide support feasibility](PHASE5_GUIDE_SUPPORT_FEASIBILITY.md) and [closeout](PHASE5_GUIDE_SUPPORT_CLOSEOUT.md)
- [Phase 5.2 evidence register](PHASE5_2_EVIDENCE_REGISTER.md) and [cross-guide readiness](PHASE5_2_CROSS_GUIDE_READINESS.md)

The [proposed cross-guide protocol](PHASE5_CROSS_GUIDE_CONCORDANCE_PROTOCOL.md) has its own review requirements. The [Phase 5.3 exploratory analyses](../research/README.md#exploratory-cross-guide-studies) use a separate endpoint.

## Drafts and proposals

These documents describe planned work or manuscript language. Check the evidence for each claim before citing it.

- [Methods draft](METHODS_DRAFT.md), [abstract seed](ABSTRACT_SEED.md) and [roadmap](ROADMAP.md)
- [Phase 3 entry criteria](PHASE3_ENTRY_CRITERIA.md), [proposal template](PHASE3_PROPOSAL_TEMPLATE.md) and [text–profile alignment plan](PHASE3C_TEXT_PROFILE_ALIGNMENT.md)
- [Phase 3C environment plan](PHASE3C_COMPUTE_ENVIRONMENT.md) and [Phase 5.3 multichannel proposal](PHASE5_3_MULTICHANNEL_EXPERIMENT_PROPOSAL.md)

## Earlier project records

The [original benchmark overview](history/benchmark-overview.md) preserves the former project README. Earlier status reports describe the data, software and decisions available at the time.

- [Initial project direction](archive/INITIAL_PROJECT_DIRECTION.md) and [first JUMP baselines](archive/WEEK1_JUMP_BASELINES.md)
- **Phase 2** · [Baseline status](PHASE2_REAL_BASELINE_STATUS.md), [data and model design](PHASE2_REAL_DATA_AND_MODELS.md) and [reproducibility checklist](PHASE2_REPRODUCIBILITY_CHECKLIST.md)
- **Phase 3** · [JUMP readiness](PHASE3A_JUMP_REAL_DATA_READINESS.md), [foundation readiness](PHASE3B_FOUNDATION_READINESS.md), [engineering plan](PHASE3_ENGINEERING_PLAN.md) and [engineering tasks](PHASE3_ENGINEERING_TASKS.md)
