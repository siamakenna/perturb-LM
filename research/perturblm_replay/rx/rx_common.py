"""Local-only input validation and helpers shared by the two replay programs."""

from __future__ import annotations

import csv
import hashlib
import json
import os
import platform
import sys
from pathlib import Path

MANIFESTS = Path(__file__).resolve().parents[1] / "manifests"
CHECKOUT = Path(__file__).resolve().parents[3]
CP = "CellProfiler_features_rxrx3_core.parquet"
OP = "OpenPhenom_rxrx3_core_embeddings.parquet"
RX_SHA = "bd70303b800db39a4e3e8d74abd1d437d36174e36d43aaabc07b59dc52a1bbc8"
CP_SHA = "488702f582bb2c356c78a6519ad3b7d9319ed3c53b1b145d044841de49e47494"
HUMAN_SHA = "4857dda889a5ad2d5d2cf39ada13e14e02413e0b0cd5f1713e59537a32438aed"
ATOL = 1e-12


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify(path, sha256, size=None):
    require(not path.is_symlink() and path.is_file(), f"Missing input: {path.name}")
    if size is not None:
        require(path.stat().st_size == int(size), f"Size mismatch: {path.name}")
    require(digest(path) == sha256, f"Digest mismatch: {path.name}")


def prepare_output(path, inputs=None):
    """Require a fresh directory outside both the project and the input tree."""
    os.umask(0o077)
    path = Path(path)
    require(not path.is_symlink(), "Refusing an output alias")
    path = path.resolve()
    require(not path.is_relative_to(CHECKOUT), "Choose a private output outside the checkout")
    if inputs is not None:
        require(not path.is_relative_to(Path(inputs).resolve()), "Keep output separate from inputs")
    path.mkdir(mode=0o700, parents=True, exist_ok=False)
    return path


def set_threads(n):
    """Set environment limits before importing numerical libraries in the CLI."""
    for var in ("OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
        os.environ[var] = str(n)
    os.environ["OMP_NUM_THREADS"] = "1"


def environment(n):
    import numpy
    import pandas
    import pyarrow
    import scipy
    import sklearn
    from threadpoolctl import threadpool_info

    pools = [
        {k: pool.get(k) for k in ("internal_api", "version", "architecture", "num_threads")}
        for pool in threadpool_info()
        if pool["user_api"] == "blas"
    ]
    return {
        "system": platform.system(),
        "architecture": platform.machine(),
        "python": platform.python_version(),
        "libraries": {
            lib.__name__: lib.__version__ for lib in (numpy, pandas, pyarrow, scipy, sklearn)
        },
        "blas_threads_requested": n,
        "blas_pools_reported": pools,
        "thread_count_observed": bool(pools) and all(p["num_threads"] is not None for p in pools),
    }


def write_json(path, data):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, allow_nan=False, indent=2)
        stream.write("\n")


def verify_rx(root, *, include_op):
    manifest = MANIFESTS / "rx.tsv"
    verify(manifest, RX_SHA)
    with manifest.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream, delimiter="\t"))
    require(
        len(rows) == 3 and {r["path"] for r in rows} == {"rx.csv", CP, OP},
        "Unexpected profile manifest",
    )
    for row in rows:
        if include_op or row["path"] != OP:
            verify(root / "rx" / row["path"], row["sha256"], row["bytes"])


def metadata(root):
    import pandas as pd

    frame = pd.read_csv(root / "rx" / "rx.csv", low_memory=False)
    frame = frame[frame.perturbation_type == "CRISPR"].set_index("well_id", verify_integrity=True)
    query = frame[frame.well_type_label == "Query guides"]
    require(
        not query[["treatment", "gene", "experiment_name", "address"]].isna().any().any(),
        "Missing query fields",
    )
    require(query.groupby("treatment").gene.nunique().max() == 1, "A guide maps to multiple genes")
    return frame


def read_matrix(path, wells, chunk):
    """Align to metadata order. Keep the original float32 ingestion for every mode."""
    import numpy as np
    import pandas as pd
    import pyarrow.parquet as pq

    pf = pq.ParquetFile(path)
    keys = pd.Index(pf.read(columns=["well_id"], use_threads=False).column(0).to_pylist())
    require(keys.is_unique and not keys.hasnans, "Invalid profile well identifiers")
    index = keys.get_indexer(wells)
    columns = [k for k in pf.schema.names if k not in {"well_id", "__index_level_0__"}]
    require(len(keys) and len(columns), "Empty profile matrix")
    values = np.empty((len(index), len(columns)), np.float32)
    for offset in range(0, len(columns), chunk):
        block = pf.read(columns=columns[offset : offset + chunk], use_threads=False)
        for j, v in enumerate(block.columns):
            values[:, offset + j] = v.to_numpy()[index]
    values[index < 0] = np.nan
    return values, (index >= 0) & np.isfinite(values).all(1)


def max_rss_bytes():
    if sys.platform not in ("darwin", "linux"):
        return None
    import resource

    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (
        1 if sys.platform == "darwin" else 1024
    )
