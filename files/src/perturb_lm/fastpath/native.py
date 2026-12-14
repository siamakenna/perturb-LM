"""ctypes loader for the optional C++ kernels (``cpp/perturb_fast.cpp``).

Uses only the Python standard library. If the shared library has not been
built, ``available()`` returns False and callers fall back to NumPy.
Build it with ``python scripts/build_fast_kernels.py``.
"""

from __future__ import annotations

import ctypes
import os
import sys
from pathlib import Path

import numpy as np

ABI_VERSION = 2
_LIBRARY_NAME = {"win32": "perturb_fast.dll", "darwin": "libperturb_fast.dylib"}.get(
    sys.platform, "libperturb_fast.so"
)
DEFAULT_LIBRARY_PATH = Path(__file__).resolve().parent / "_native" / _LIBRARY_NAME
_library: ctypes.CDLL | None = None
_load_error: str | None = None

_double_p = ctypes.POINTER(ctypes.c_double)
_int32_p = ctypes.POINTER(ctypes.c_int32)


def library_path() -> Path:
    override = os.environ.get("PERTURB_LM_FAST_LIB")
    return Path(override) if override else DEFAULT_LIBRARY_PATH


def _load() -> ctypes.CDLL | None:
    global _library, _load_error
    if _library is not None or _load_error is not None:
        return _library
    path = library_path()
    if not path.exists():
        _load_error = f"native library not built: {path}"
        return None
    try:
        library = ctypes.CDLL(str(path))
        library.pl_abi_version.restype = ctypes.c_int
        if library.pl_abi_version() != ABI_VERSION:
            _load_error = "native library ABI version mismatch; rebuild it"
            return None
        library.pl_score_queries.restype = ctypes.c_int
        library.pl_score_queries.argtypes = [
            ctypes.c_int64, ctypes.c_int64, _double_p,
            _int32_p, _int32_p, _int32_p, _int32_p, _int32_p, _int32_p,
            ctypes.c_int, ctypes.c_int32, ctypes.c_int,
            _int32_p, _double_p, _int32_p, _int32_p, _int32_p,
        ]  # fmt: skip
        library.pl_graded_scores.restype = ctypes.c_int
        library.pl_graded_scores.argtypes = [
            ctypes.c_int64, ctypes.c_int64, _double_p,
            _int32_p, _int32_p, _int32_p, _int32_p, _int32_p, _int32_p,
            ctypes.c_int, ctypes.c_int32, _int32_p, ctypes.c_double, ctypes.c_int32, ctypes.c_int,
            _int32_p, _double_p, _double_p, _int32_p,
        ]  # fmt: skip
        library.pl_bootstrap_means.restype = ctypes.c_int
        library.pl_bootstrap_means.argtypes = [
            ctypes.c_int64, _double_p, ctypes.c_int64, ctypes.c_uint64, ctypes.c_int, _double_p
        ]
        library.pl_cluster_bootstrap_means.restype = ctypes.c_int
        library.pl_cluster_bootstrap_means.argtypes = [
            ctypes.c_int64, _double_p, _int32_p, ctypes.c_int32,
            ctypes.c_int64, ctypes.c_uint64, ctypes.c_int, _double_p,
        ]  # fmt: skip
    except OSError as exc:  # pragma: no cover - platform specific
        _load_error = f"could not load native library: {exc}"
        return None
    _library = library
    return _library


def available() -> bool:
    return _load() is not None


def load_error() -> str | None:
    _load()
    return _load_error


def default_threads() -> int:
    return max(1, min(os.cpu_count() or 1, 32))


def _f64(array: np.ndarray) -> np.ndarray:
    return np.ascontiguousarray(array, dtype=np.float64)


def _i32(array: np.ndarray) -> np.ndarray:
    return np.ascontiguousarray(array, dtype=np.int32)


def _ptr(array: np.ndarray, kind):
    return array.ctypes.data_as(kind)


def score_queries(
    scores, cand_label, cand_plate, cand_well, q_label, q_plate, q_well,
    *, filter_mode: int, n_labels: int, n_threads: int | None = None,
) -> dict[str, np.ndarray]:  # fmt: skip
    library = _load()
    if library is None:
        raise RuntimeError(_load_error)
    scores = _f64(scores)
    arrays = [_i32(a) for a in (cand_label, cand_plate, cand_well, q_label, q_plate, q_well)]
    n_queries, n_candidates = scores.shape
    out = {
        "n_pos": np.zeros(n_queries, dtype=np.int32),
        "ap": np.zeros(n_queries, dtype=np.float64),
        "rank": np.zeros(n_queries, dtype=np.int32),
        "top": np.zeros(n_queries, dtype=np.int32),
        "n_cand": np.zeros(n_queries, dtype=np.int32),
    }
    status = library.pl_score_queries(
        n_queries, n_candidates, _ptr(scores, _double_p),
        *[_ptr(a, _int32_p) for a in arrays],
        int(filter_mode), int(n_labels), int(n_threads or default_threads()),
        _ptr(out["n_pos"], _int32_p), _ptr(out["ap"], _double_p), _ptr(out["rank"], _int32_p),
        _ptr(out["top"], _int32_p), _ptr(out["n_cand"], _int32_p),
    )  # fmt: skip
    if status != 0:
        raise ValueError(f"pl_score_queries failed with status {status}")
    return out


def graded_scores(
    scores, cand_label, cand_plate, cand_well, q_label, q_plate, q_well,
    *, filter_mode: int, n_labels: int, label_gene, gene_gain: float, ndcg_k: int,
    n_threads: int | None = None,
) -> dict[str, np.ndarray]:  # fmt: skip
    library = _load()
    if library is None:
        raise RuntimeError(_load_error)
    scores = _f64(scores)
    arrays = [_i32(a) for a in (cand_label, cand_plate, cand_well, q_label, q_plate, q_well)]
    label_gene = _i32(label_gene)
    n_queries, n_candidates = scores.shape
    out = {
        "n_rel": np.zeros(n_queries, dtype=np.int32),
        "ndcg_k": np.zeros(n_queries, dtype=np.float64),
        "ndcg": np.zeros(n_queries, dtype=np.float64),
        "first_rel": np.zeros(n_queries, dtype=np.int32),
    }
    status = library.pl_graded_scores(
        n_queries, n_candidates, _ptr(scores, _double_p),
        *[_ptr(a, _int32_p) for a in arrays],
        int(filter_mode), int(n_labels), _ptr(label_gene, _int32_p), float(gene_gain),
        int(ndcg_k), int(n_threads or default_threads()),
        _ptr(out["n_rel"], _int32_p), _ptr(out["ndcg_k"], _double_p),
        _ptr(out["ndcg"], _double_p), _ptr(out["first_rel"], _int32_p),
    )  # fmt: skip
    if status != 0:
        raise ValueError(f"pl_graded_scores failed with status {status}")
    return out


def bootstrap_means(values, n_draws: int, seed: int, n_threads: int | None = None) -> np.ndarray:
    library = _load()
    if library is None:
        raise RuntimeError(_load_error)
    values = _f64(values)
    out = np.empty(int(n_draws), dtype=np.float64)
    status = library.pl_bootstrap_means(
        len(values), _ptr(values, _double_p), int(n_draws), int(seed) & (2**64 - 1),
        int(n_threads or default_threads()), _ptr(out, _double_p),
    )  # fmt: skip
    if status != 0:
        raise ValueError(f"pl_bootstrap_means failed with status {status}")
    return out


def cluster_bootstrap_means(
    values, cluster, n_draws: int, seed: int, n_threads: int | None = None
) -> np.ndarray:
    library = _load()
    if library is None:
        raise RuntimeError(_load_error)
    values = _f64(values)
    cluster = _i32(cluster)
    out = np.empty(int(n_draws), dtype=np.float64)
    status = library.pl_cluster_bootstrap_means(
        len(values), _ptr(values, _double_p), _ptr(cluster, _int32_p), int(cluster.max()) + 1,
        int(n_draws), int(seed) & (2**64 - 1), int(n_threads or default_threads()),
        _ptr(out, _double_p),
    )  # fmt: skip
    if status != 0:
        raise ValueError(f"pl_cluster_bootstrap_means failed with status {status}")
    return out
