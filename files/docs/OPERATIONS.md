# Operations guide: how the pipeline is productionalized

This explains each production component, why it exists, and how to use it. The
full mathematical write-up is `docs/tex/strict_path_extensions.tex`.

## Glossary in one paragraph each

- **Slurm**: the job scheduler on Biowulf. You describe the resources a job needs
  (GPUs, CPUs, memory, time) in an `.sbatch` script and submit it with `sbatch`;
  Slurm queues it and runs it on a free machine. `squeue` lists jobs, `scancel` stops one.
- **Dependency locking**: `pyproject.toml` says "numpy >= 1.26"; a lock file says
  exactly which version of every package (including indirect ones) to install, with a
  cryptographic hash of each download. Installing from a lock rebuilds the identical
  environment anywhere, any time.
- **Container**: a packaged operating system + Python + locked packages + code. Docker
  builds it; Apptainer (formerly Singularity) runs it on HPC clusters such as Biowulf.
- **Experiment tracking**: every run records its parameters, metrics, artifacts, and
  code/data versions in one searchable place, so results can be compared and traced.
- **Data/model versioning**: identifying a dataset or model snapshot by the hash of its
  contents, so "the data" means one exact set of bytes.
- **CI (continuous integration)**: GitHub runs the tests and checks on every push and
  pull request, and nightly, and blocks changes that break them.

## Components

| Component | Files | How to use |
| --- | --- | --- |
| Dependency locks | `requirements/lock/*.txt`, `scripts/update_locks.sh` | `uv pip install --require-hashes -r requirements/lock/pipeline-cpu.txt`; regenerate after changing `pyproject.toml` |
| Containers | `docker/Dockerfile` (targets `pipeline-cpu`, `pipeline-gpu`, `search`), `docker/perturb-lm.def`, `docker/compose.search.yml` | Build in CI, push to a registry, `apptainer pull` on Biowulf, run with `--nv` for GPUs |
| Experiment tracking | `src/perturb_lm/ops/tracking.py` | Config key `"tracking": {"backend": "local" or "mlflow", ...}`; each matrix cell is one run; `load_runs()` compares local runs; MLflow needs a database URI such as `sqlite:///mlflow.db` or a tracking server |
| Data and model versioning | `src/perturb_lm/ops/versioning.py` | Matrix runs write `data_manifest.json`, `model_manifests.json`, `environment.json`; `verify_manifest()` re-checks files; DVC or an S3 bucket with these manifests is the archive |
| Validation report stage | `src/perturb_lm/ops/report.py`, `src/perturb_lm/viz/plots.py` | Runs automatically at the end of every matrix (`"report": true`); produces `validation_report.html` and `plots/` |
| Drift monitoring | `src/perturb_lm/ops/drift.py` | `plate_drift_report(reference, new_plates, features)` flags plates whose features moved (SMD > 0.5 or PSI > 0.25 on > 10% of features) |
| Search product | `src/perturb_lm/search/`, `scripts/serve_search.py`, `prototype/query_explorer.py` | Build an index, serve it with FastAPI, explore it with Streamlit |
| CI | `.github/workflows/extensions.yml` | Runs on push, pull request, and nightly |

## What CI checks

1. Lint of every new module.
2. Lock files still match `pyproject.toml`.
3. Tests on Python 3.10, 3.11, 3.12, each with the NumPy and the C++ backend.
4. Frozen Benchmark V2 files unchanged.
5. C++ kernels under AddressSanitizer and UndefinedBehaviorSanitizer.
6. Native library builds and passes tests on Linux and macOS (uploaded as artifacts).
7. Synthetic end-to-end pipeline (matrix, tracking, report, plots, search index) and a
   numeric regression check against `tests/golden/demo_ci_headline.csv`.
8. Container images build (not pushed).

The workflow has been written and syntax-checked but runs for the first time when the
branch is pushed to GitHub. Expect to fix small environment details on that first run.

## The search product

```
index build (offline)                    query time
profiles ─► preprocessing ─► centroids   "description" ─► audit ─► encoder ─► Bayesian bridge
          └► encoder + Bayesian bridge                         │                    │
          └► identifier universe (private)                refuse if leaky     predicted morphology
                                                                                     │
                                             ranked treatments ◄─ cosine vs centroids┘
```

- Index files are NumPy arrays, CSV and JSON only (no pickles, so loading never runs code).
- The index contains the identifier universe used for auditing; treat it as private.
- The engine refuses to load with an encoder whose identity differs from the index's.
- Queries are logged as hashes by default (raw text only if `log_raw_queries=True`).
- API: `GET /health`, `POST /search`, `GET /treatments/{id}/neighbors`,
  `GET /treatments/{id}/fingerprint`; set `PERTURB_LM_API_KEY` to require `X-API-Key`.
- Run locally: `python scripts/run_demo_pipeline.py` then
  `python scripts/serve_search.py` or `streamlit run prototype/query_explorer.py`, or
  `docker compose -f docker/compose.search.yml up --build`.

Still needed for a hosted product: identity-provider authentication, per-tenant
indexes, approximate nearest-neighbour search (FAISS or pgvector) beyond about a
million treatments, rate limiting, deployment, monitoring dashboards, and on-call.

## Where PySpark fits (and does not)

The current data is about 30 MB; Spark would only add overhead. Keep tables in
Parquet. If the project moves to single-cell JUMP data (terabytes), try DuckDB or
Polars first, then Dask, and use Spark only when a cluster is truly required.
