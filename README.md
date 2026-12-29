# Perturb-LM

![Find similar microscopy images from pixels alone. Schematic of a query and two ranked fields.](docs/benchmark/pixel-search.svg)

**Start with a microscope image. Find other fields with similar shapes, even when the samples have no treatment labels.**

[**Try image search →**](https://siamakenna.github.io/perturb-LM/pilot.html) · [Run locally](tools/pixel_pilot/README.md) · [Partner on a pilot](tools/pixel_pilot/README.md#partner-study) · [Explore the language benchmark](docs/benchmark/README.md)

| Starting point | What you can do today |
| --- | --- |
| **An image** | Inspect masks and rank fields by appearance. The scorer uses pixels alone. The prototype still needs blinded testing across experiments. |
| **A description** | Test how well text retrieves measured profiles. The historical benchmark includes a gene-aware comparison and is separate from image search. |

[NumPy and scikit-learn lab](tools/plate_lab/README.md) · [Interactive plate explorer](https://siamakenna.github.io/perturb-LM/) · [Review queue](docs/REVIEW_QUEUE.md) · [Benchmark results](docs/benchmark/README.md) · [Replay status](docs/benchmark/replay-status.md) · [Publication audit](docs/benchmark/publication-audit.md) · [Run a replay](research/perturblm_replay/README.md) · [Documentation](docs/README.md) · [Synthetic demo](apps/web/)

## Reproduce the benchmark

Run `bash research/replay_public.sh support` with Bash, curl and Python 3.12. The [reviewer guide](research/pixel_validation/README.md) separates public CPJUMP1, microscopy and restricted profile analyses. The default replay requires no GPU or account.

## Start here

| I want to… | Start with |
| --- | --- |
| Understand the evidence | [Frozen comparator table](docs/benchmark/README.md) and [limits on interpretation](docs/CLAIMS_LADDER.md) |
| Run the software without research data | [Quick start](#quick-start) and [command guide](scripts/README.md) |
| Reproduce a diagnostic | [Research workflows](research/README.md) and [pinned CPU environment](research/perturblm_replay/README.md) |
| Review the design | [Evaluation protocol](docs/EVALUATION_PROTOCOL.md) and [information available to each model](docs/EXPERIMENTAL_BACKGROUND_AND_METADATA.md) |

## Evidence at a glance

**Can language retrieve a matching Cell Painting profile when the query and candidate come from different plates and wells?**

The frozen CPJUMP1 comparison holds out plates and excludes candidates sharing either the query plate or well address. **180 of 1,079 queries** retained a positive under these rules. Gene-aware TF-IDF achieved **0.157407 mean average precision** on that subset. It compares metadata with metadata, and its input retains the gene field. That distinction matters when interpreting a comparison with methods that score measured profiles.

[![Nine historical comparator estimates and their query-bootstrap intervals. The TF-IDF reference has a mean average precision of 0.157407 on 180 evaluable queries.](docs/benchmark/strict-comparison.svg)](docs/benchmark/README.md)

The [results guide](docs/benchmark/README.md) gives the numbers, uncertainty and original sources. The [research directory](research/README.md) separates the support audit, grouped validation, description pilot, precision checks and exploratory cross-guide studies. Each has its own eligible population. A within-batch result cannot demonstrate generalization across acquisitions.

## Quick start

Use Python 3.12 in a fresh environment. The smoke workflow generates synthetic inputs locally.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
python scripts/run_phase1_smoke.py --out outputs/quickstart
python scripts/check_public_copy_consistency.py
```

For CPU research runs, use the [separate pinned environment](research/perturblm_replay/README.md). The [web prototype](apps/web/) uses illustrative synthetic examples. Its interface does not provide access to research data.

## Repository map

| Area | Contents |
| --- | --- |
| [Python package](src/perturb_lm/) | Data validation, preprocessing, retrieval, evaluation and model interfaces |
| [Commands](scripts/README.md) · [Configuration](configs/) · [Constraints](constraints/) | Entry points, experiment settings and dependency restrictions |
| [Tests](tests/) · [Workflows](.github/workflows/) | Synthetic regression checks and continuous integration |
| [Research](research/README.md) | Versioned analyses with their own protocols and checks |
| [Documentation](docs/README.md) · [History](docs/history/benchmark-overview.md) | Methods, aggregate results, decisions and earlier project records |
| [Web app](apps/web/) · [Prototype](prototype/) · [Notebooks](notebooks/) | Demonstrations and exploratory interfaces |

## Contributing and citation

Use a branch and follow the [review process](docs/GOVERNANCE.md). Keep raw files, annotations, per-query results, model assets, credentials and logs out of Git. Use new private run directories and preserve prior results. Review the [data provenance guide](docs/DATA_PROVENANCE.md) before using external inputs.

Cite the exact revision used with the [repository citation metadata](CITATION.cff). Include the split, gallery, exclusions and number of evaluable queries with any reported metric.
