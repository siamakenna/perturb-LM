# Perturb-LM strict-path extensions and production layer: how to apply

Branch: `strict-path-extensions-2026-12` (3 commits)
Base commit: `f1e5bf0` (`main` of github.com/siamakenna/perturb-LM, 2026-12-13)

## What is in this package

| Item | What it is |
| --- | --- |
| `perturb-LM-strict-path-extensions.bundle` | The branch as a single git file (recommended way to apply) |
| `perturb-LM-strict-path-extensions.patch` | The same 3 commits as a patch series |
| `files/` | Every added or changed file, laid out like the repository |
| `strict_path_extensions.pdf` | Full write-up: methods, math, uncertainty, Biowulf runbook, production direction, operations, search product, figure catalog |
| `plots/` | The figure catalog generated from the SYNTHETIC demo (9 subfolders) |
| `sample_validation_report_SYNTHETIC.html` | What every run's validation report looks like (synthetic data; open in a browser) |

## Option A: pull the branch from the bundle (recommended)

```bash
cd perturb-LM
git checkout main && git pull                       # main must include f1e5bf0
git fetch /path/to/perturb-LM-strict-path-extensions.bundle \
    strict-path-extensions-2026-12:strict-path-extensions-2026-12
git checkout strict-path-extensions-2026-12
git push -u origin strict-path-extensions-2026-12   # then open a pull request; CI runs
```

## Option B: apply the patch series

```bash
git checkout main && git pull
git checkout -b strict-path-extensions-2026-12
git am /path/to/perturb-LM-strict-path-extensions.patch
```

## Option C: copy files by hand

Copy the contents of `files/` over the repository root, keeping folders. Hidden files:
`files/.gitignore`, `files/.dockerignore`, `files/.github/workflows/extensions.yml`.

```
perturb-LM/
├── .github/workflows/extensions.yml      CI: tests x backends, sanitizers, locks, golden, containers
├── .gitignore, .dockerignore             ignore compiled library and generated figures
├── CHANGELOG.md, pyproject.toml          changelog; new extras viz / serve / tracking
├── configs/extensions/                   real run, smoke, synthetic demo, and CI configs
├── cpp/perturb_fast.cpp                  C++ scoring, graded, bootstrap kernels
├── docker/                               Dockerfile (3 targets), Apptainer def, compose file
├── docs/
│   ├── PRODUCTION_DIRECTION.md           agreed direction, decision gate, roadmap
│   ├── OPERATIONS.md                     how the pipeline is productionalized
│   ├── VISUALIZATION_GUIDE.md            what each figure answers
│   ├── STRICT_PATH_EXTENSIONS_2026-12.md, FOLLOW_UP_PROPOSALS_2026-12.md
│   └── tex/strict_path_extensions.tex    the PDF source
├── plots/                                READMEs; figures are regenerated, not committed
├── prototype/query_explorer.py           Streamlit query explorer
├── requirements/lock/                    hashed lock files (core, dev, pipeline-cpu/gpu, serve)
├── scripts/                              matrix runner + preflight, demo pipeline, serving,
│                                         golden check, lock update, kernel build, single-cell runner
├── slurm/extensions/                     Biowulf job script
├── src/perturb_lm/
│   ├── demo.py                           synthetic CPJUMP1-shaped data
│   ├── fastpath/                         C++/NumPy kernel wrappers
│   ├── modeling/                         extensions runner, tuning, matrix, Bayesian projection
│   ├── ops/                              tracking, versioning, drift, validation report
│   ├── search/                           index, audited engine, HTTP API
│   └── viz/                              figure library
└── tests/                                new tests + golden regression file
```

No existing source file's behavior changes. The checksum-frozen Benchmark V2 files
(`src/perturb_lm/modeling/phase3c.py`, `scripts/run_phase3c_alignment.py`) are untouched.

## Try it in five minutes (no data, no GPU)

```bash
pip install -e ".[dev,viz,prototype,serve]"
python scripts/build_fast_kernels.py            # optional C++ speed-up
python scripts/run_demo_pipeline.py --plots-dir plots
open outputs/demo_pipeline/validation_report.html
streamlit run prototype/query_explorer.py        # interactive explorer
python scripts/serve_search.py                    # HTTP API on 127.0.0.1:8000
```

## The real run

Follow "Step-by-step: a real run on Biowulf" in the PDF: stage the 12 CPJUMP1 files and
model snapshots, run preflight, run the smoke config, submit
`slurm/extensions/run_extensions_matrix.sbatch`, then complete the report's checklist
and sign-off.

## Tests

```bash
python -m pytest tests/test_phase3c_extensions.py tests/test_phase3c_matrix.py \
  tests/test_fastpath.py tests/test_bayesian_projection.py tests/test_ops.py \
  tests/test_search.py tests/test_viz_report.py tests/test_benchmark_v2.py \
  tests/test_benchmark_v2_review.py
```

The commit author is a placeholder; to make it yours:
`git rebase main --exec "git commit --amend --reset-author --no-edit"`.
