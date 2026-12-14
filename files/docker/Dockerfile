# Perturb-LM container images (multi-stage). Build from the repository root:
#   docker build -f docker/Dockerfile --target pipeline-cpu -t perturb-lm:pipeline-cpu .
#   docker build -f docker/Dockerfile --target pipeline-gpu -t perturb-lm:pipeline-gpu .
#   docker build -f docker/Dockerfile --target search       -t perturb-lm:search .
# Every image installs from a hashed lock file (requirements/lock/*.txt), so the
# same tag always contains the same package versions.

ARG PYTHON_IMAGE=python:3.11-slim-bookworm

FROM ${PYTHON_IMAGE} AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
RUN apt-get update && apt-get install -y --no-install-recommends g++ git \
    && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir uv==0.11.32
WORKDIR /opt/perturb-lm
COPY requirements/lock/ requirements/lock/

FROM base AS pipeline-cpu
RUN uv pip install --system --require-hashes -r requirements/lock/pipeline-cpu.txt
COPY . .
RUN uv pip install --system --no-deps -e . && python scripts/build_fast_kernels.py
# Fail the build if the frozen Benchmark V2 files were altered.
RUN python -m pytest -q tests/test_benchmark_v2_review.py::test_frozen_files_still_match
ENTRYPOINT ["python", "scripts/run_phase3c_extensions_matrix.py"]

FROM base AS pipeline-gpu
# The lock pins the PyPI torch wheel, which bundles its CUDA runtime; the host
# needs only an NVIDIA driver (Apptainer: --nv; Docker: --gpus all).
RUN uv pip install --system --require-hashes -r requirements/lock/pipeline-gpu.txt
COPY . .
RUN uv pip install --system --no-deps -e . && python scripts/build_fast_kernels.py
ENTRYPOINT ["python", "scripts/run_phase3c_extensions_matrix.py"]

FROM base AS search
RUN uv pip install --system --require-hashes -r requirements/lock/serve.txt
COPY . .
RUN uv pip install --system --no-deps -e . && python scripts/build_fast_kernels.py
RUN useradd --create-home --uid 10001 searcher
USER searcher
EXPOSE 8000
# Mount a built index at /index (read-only). Set PERTURB_LM_API_KEY to require a key.
ENV PERTURB_LM_INDEX=/index
ENTRYPOINT ["python", "scripts/serve_search.py", "--host", "0.0.0.0", "--port", "8000"]
