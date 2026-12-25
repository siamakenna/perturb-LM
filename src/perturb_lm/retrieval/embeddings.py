"""Embedding loading and manifest alignment."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from perturb_lm.retrieval._paths import artifact_path


@dataclass(frozen=True)
class EmbeddingLoadResult:
    ids: list[str]
    embeddings: np.ndarray
    manifest: pd.DataFrame
    matched: int
    unmatched: int

    @property
    def n_embeddings(self) -> int:
        return int(self.embeddings.shape[0])

    @property
    def dimension(self) -> int:
        return int(self.embeddings.shape[1]) if self.embeddings.ndim == 2 else 0

    def summary(self) -> dict[str, int]:
        return {
            "n_embeddings_loaded": self.n_embeddings,
            "embedding_dimension": self.dimension,
            "n_matched_to_manifest": self.matched,
            "n_unmatched": self.unmatched,
        }


def load_site_embeddings(
    path: Path,
    site_manifest: pd.DataFrame,
    *,
    id_column: str = "site_id",
    normalize: bool = True,
) -> EmbeddingLoadResult:
    ids, embeddings = _read_embeddings(artifact_path(path), id_column=id_column)
    if ids is None:
        ids = [str(i) for i in range(len(embeddings))]
        if list(site_manifest.columns).count(id_column) != 1 or set(
            _ids(site_manifest[id_column], "manifest")
        ) != set(ids):
            raise ValueError("A matrix without explicit IDs requires all zero-based row IDs.")
    if normalize:
        embeddings = normalize_embeddings(embeddings)
    aligned_ids, aligned_embeddings, aligned_manifest, unmatched = align_embeddings_to_manifest(
        ids, embeddings, site_manifest, id_column=id_column
    )
    return EmbeddingLoadResult(
        ids=aligned_ids,
        embeddings=aligned_embeddings,
        manifest=aligned_manifest,
        matched=len(aligned_ids),
        unmatched=unmatched,
    )


def _matrix(values: np.ndarray) -> np.ndarray:
    matrix = np.asarray(values)
    if matrix.ndim != 2 or not all(matrix.shape) or matrix.dtype.kind not in "iuf":
        raise ValueError("Embeddings must be a nonempty real numeric 2D matrix.")
    if not np.isfinite(matrix).all():
        raise ValueError("Embeddings must contain only finite values.")
    return matrix


def normalize_embeddings(embeddings: np.ndarray) -> np.ndarray:
    matrix = _matrix(embeddings).astype(float, copy=False)
    with np.errstate(over="ignore", under="ignore"):
        norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    # Preserve the usual calculation and zero vectors. Rescale only rows
    # where squaring has overflowed or underflowed the norm.
    scale = np.max(np.abs(matrix), axis=1, keepdims=True)
    extreme = ((norms == 0) & (scale > 0) | ~np.isfinite(norms)).ravel()
    if extreme.any():
        matrix = matrix.copy()
        matrix[extreme] /= scale[extreme]
        norms[extreme] = np.linalg.norm(matrix[extreme], axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return matrix / norms


def _ids(values, source: str) -> list[str]:
    result = []
    for value in values:
        if not pd.api.types.is_scalar(value) or pd.isna(value):
            raise ValueError(f"Missing or invalid {source} ID.")
        if isinstance(value, (float, np.floating)) and not np.isfinite(value):
            raise ValueError(f"Nonfinite {source} ID.")
        key = value.decode("utf-8") if isinstance(value, bytes) else str(value)
        if key.strip().lower() in {"", "nan", "none", "null", "<na>"}:
            raise ValueError(f"Missing {source} ID.")
        result.append(key)
    if len(result) != len(set(result)):
        raise ValueError(f"Duplicate {source} IDs.")
    return result


def align_embeddings_to_manifest(
    ids: list[str],
    embeddings: np.ndarray,
    site_manifest: pd.DataFrame,
    *,
    id_column: str = "site_id",
) -> tuple[list[str], np.ndarray, pd.DataFrame, int]:
    if list(site_manifest.columns).count(id_column) != 1:
        raise ValueError(f"Site manifest must have one ID column '{id_column}'.")
    embeddings = _matrix(embeddings)
    if len(ids) != len(embeddings):
        raise ValueError("Embedding ID count does not match embedding row count.")
    by_id = {key: i for i, key in enumerate(_ids(ids, "embedding"))}
    manifest_ids = _ids(site_manifest[id_column], "manifest")
    positions = [i for i, key in enumerate(manifest_ids) if key in by_id]
    if not positions:
        raise ValueError("No embeddings matched the site manifest.")
    # DataFrame index labels may repeat. The pairing is by ID and row position.
    aligned = site_manifest.iloc[positions].reset_index(drop=True)
    keep = [manifest_ids[i] for i in positions]
    return keep, embeddings[[by_id[key] for key in keep]], aligned, len(ids) - len(keep)


def _read_embeddings(path: Path, *, id_column: str) -> tuple[list[str] | None, np.ndarray]:
    suffix = path.suffix.lower()
    if suffix == ".csv":
        # Check before pandas can silently rename repeated headers.
        with path.open(encoding="utf-8-sig", newline="") as stream:
            header = next(csv.reader(stream), [])
            if len(set(header)) != len(header):
                raise ValueError("Duplicate embedding table headers.")
            stream.seek(0)
            frame = pd.read_csv(stream, dtype={id_column: "string"})
        if not isinstance(frame.index, pd.RangeIndex):
            raise ValueError("Embedding rows have more fields than the header.")
        return _read_tabular_embeddings(frame, id_column)
    if suffix == ".parquet":
        return _read_tabular_embeddings(pd.read_parquet(path), id_column)
    if suffix in {".npy", ".npz"}:
        data = np.load(path, allow_pickle=False)
        if isinstance(data, np.ndarray):
            if suffix != ".npy":
                raise ValueError("Expected an NPZ archive.")
            matrix = _matrix(data).astype(float, copy=False)
            return None, matrix
        with data as archive:
            if suffix != ".npz" or len(archive.files) != len(set(archive.files)):
                raise ValueError("Unexpected archive format or duplicate array names.")
            keys = set(archive.files)
            id_keys = keys & {"ids", id_column, "record_ids"}
            matrix_keys = keys - id_keys
            if len(matrix_keys) != 1 or len(id_keys) > 1:
                raise ValueError(
                    "Expected one unambiguous embedding matrix and at most one ID array."
                )
            matrix = _matrix(archive[matrix_keys.pop()]).astype(float, copy=False)
            if not id_keys:
                return None, matrix
            values = archive[id_keys.pop()]
            if values.ndim != 1:
                raise ValueError("Embedding IDs must be a one-dimensional array.")
            return _ids(values, "embedding"), matrix
    raise ValueError(
        f"Unsupported embedding format '{path.suffix}'. Expected CSV, parquet, npy, or npz."
    )


def _read_tabular_embeddings(frame: pd.DataFrame, id_column: str) -> tuple[list[str], np.ndarray]:
    if not frame.columns.is_unique or id_column not in frame.columns:
        raise ValueError(f"Embedding table must have one ID column '{id_column}'.")
    numeric = []
    for name in frame.columns:
        if name == id_column:
            continue
        column = frame[name]
        if pd.api.types.is_bool_dtype(column) or pd.api.types.is_complex_dtype(column):
            raise ValueError("Embedding features must be real numeric values.")
        if pd.api.types.is_numeric_dtype(column):
            numeric.append(name)
        elif pd.to_numeric(column, errors="coerce").notna().any():
            raise ValueError("Mixed numeric and nonnumeric embedding values.")
    if not numeric:
        raise ValueError("Embedding table does not contain numeric embedding columns.")
    return _ids(frame[id_column], "embedding"), frame[numeric].to_numpy(
        dtype=float, na_value=np.nan
    )
