# Production direction (agreed December 2026)

Status: direction agreed; scientific results still pending the first real Biowulf run.

## Decision

Lead with two products that the current evidence already supports, and keep a third
ready behind a decision gate.

| Track | What it is | Why now | Users |
| --- | --- | --- | --- |
| **A. Validation toolkit** (lead) | Leakage audits, champion/challenger runs, uncertainty, and auto-generated validation reports for biology ML retrieval models | The strict benchmark already works and its value does not depend on any model winning; it applies model-risk-management practice to biology ML | Pharma/biotech data science and ML platform teams |
| **B. Public benchmark and leaderboard** (lead) | Teams submit encoders or bridges; the strict, leakage-audited protocol scores them | Builds credibility and a user base for A; the protocol and reports exist | Academic and industry model developers |
| **C. Natural-language search** (gated) | Search a company's own Cell Painting screens with descriptions | Largest market, but only worth launching if models retrieve unseen genes | Screening biologists |

**Decision gate for C:** under `held_out_gene` with real biological descriptions (M1),
at least one bridge must (i) beat the random, shuffled-label, and unaligned-encoder
references with Rubin-combined 95% intervals above zero, and (ii) beat TF-IDF computed
on the same M1 description text (a lexical control on descriptions, not gene names),
with Holm-adjusted p < 0.05 in a majority of seeds.
If not, C stays a prototype and its components serve A and B (the search engine
doubles as the leaderboard's inference harness).

## What exists for each track

- **A:** strict runner, run matrix, tuning, graded relevance, uncertainty, data/model
  manifests, environment fingerprints, experiment tracking, validation report stage,
  CI with numeric regression guards, containers.
- **B:** same pipeline; a submission would be an encoder snapshot plus config. Still
  needed: submission format, hosted evaluation, leaderboard page (the repo's Next.js
  app is the natural home).
- **C:** search index, audited search engine, query logging, HTTP API with API keys,
  drift monitoring, Streamlit explorer, search container. Still needed: authentication
  beyond API keys, approximate nearest-neighbour index at scale, multi-tenant data
  isolation, deployment and on-call.

## Prerequisites before anything is sold or hosted

1. Written agreement between the repository owner and contributors on ownership,
   licensing, and contribution terms (the repository currently has no license).
2. First real CPJUMP1 run completed and checked (see the Biowulf runbook).
3. Data-use terms for any non-public screen data (track C, customer pilots).

## Roadmap

| Phase | Scope | Exit criterion |
| --- | --- | --- |
| 0 | First real Biowulf run; publish methods note | Checklist in the validation report signed off |
| 1 | Harden: containers in CI registry, MLflow server, DVC remote for data | One-command reproducible rerun from a clean machine |
| 2 | Track B: submission format, hosted scoring, leaderboard page | External team scores a model without our help |
| 3 | Track A: packaged toolkit + report templates for customer data | One pilot validation delivered |
| 4 | Track C, if the gate passes: hosted search pilot | Pilot users find relevant treatments in their own screen |
