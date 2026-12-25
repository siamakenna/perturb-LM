"""Initial nearest-neighbor retrieval index."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.neighbors import NearestNeighbors

from perturb_lm.retrieval._paths import artifact_file, artifact_path
from perturb_lm.retrieval.embeddings import EmbeddingLoadResult


@dataclass(frozen=True)
class SavedIndex:
    out_dir: Path
    metadata_path: Path
    embeddings_path: Path
    id_mapping_path: Path
    index_path: Path


@dataclass(frozen=True)
class LoadedSklearnIndex:
    index: NearestNeighbors
    embeddings: np.ndarray
    id_mapping: pd.DataFrame
    metadata: dict[str, object]


INDEX_FORMAT = "cosine-matrix-v1"
SPEC = "sklearn_nearest_neighbors.json"


def _digest(path):
    checksum = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            checksum.update(block)
    return checksum.hexdigest()


def _validate(matrix, ids):
    if matrix.ndim != 2 or 0 in matrix.shape or matrix.dtype.kind not in "fiu":
        raise ValueError("Expected a nonempty real numeric index matrix")
    if not np.isfinite(matrix).all():
        raise ValueError("Index embeddings must be finite")
    labels = pd.Series(ids, dtype="string")
    if (
        len(labels) != len(matrix)
        or labels.isna().any()
        or labels.str.strip().eq("").any()
        or labels.duplicated().any()
    ):
        raise ValueError("Index requires one unique, nonempty ID per embedding")


def nearest_neighbors(
    embeddings: np.ndarray, metadata: pd.DataFrame, top_k: int = 10
) -> pd.DataFrame:
    """Return self-nearest neighbors for an embedding matrix and aligned metadata."""

    if type(top_k) is not int or top_k < 1:
        raise ValueError("top_k must be a positive integer")
    if len(embeddings) != len(metadata):
        raise ValueError("embeddings and metadata must have the same number of rows")
    model = NearestNeighbors(metric="cosine", n_neighbors=min(top_k + 1, len(metadata)))
    model.fit(embeddings)
    distances, indices = model.kneighbors(embeddings)
    rows = []
    for query_index, neighbors in enumerate(indices):
        rank = 0
        for distance, candidate_index in zip(distances[query_index], neighbors, strict=False):
            if candidate_index == query_index:
                continue
            rank += 1
            candidate = metadata.iloc[candidate_index]
            rows.append(
                {
                    "query_id": str(metadata.iloc[query_index].get("site_id", query_index)),
                    "rank": rank,
                    "site_id": candidate.get("site_id", candidate_index),
                    "score": 1.0 - float(distance),
                }
            )
            if rank == top_k:
                break
    return pd.DataFrame(rows)


def build_sklearn_index(embeddings: np.ndarray) -> NearestNeighbors:
    if embeddings.ndim != 2:
        raise ValueError("Embeddings must be a 2D matrix.")
    index = NearestNeighbors(metric="cosine", algorithm="brute")
    index.fit(embeddings)
    return index


def save_sklearn_index(
    result: EmbeddingLoadResult,
    out_dir: Path,
    *,
    dataset: str,
    id_column: str = "site_id",
) -> SavedIndex:
    """Save a simple sklearn index, normalized matrix, ID mapping, and metadata."""

    _validate(result.embeddings, result.ids)
    if not id_column or id_column == "row_index":
        raise ValueError("Invalid index ID column")
    if result.matched != len(result.ids) or result.unmatched < 0:
        raise ValueError("Index counts disagree with the ID list")
    if id_column not in result.manifest or result.manifest[id_column].astype(str).tolist() != [
        str(value) for value in result.ids
    ]:
        raise ValueError("Index IDs and manifest rows differ")
    out_dir = artifact_path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    embeddings_path = artifact_file(out_dir, "embeddings.npy")
    id_mapping_path = artifact_file(out_dir, "id_mapping.csv")
    metadata_path = artifact_file(out_dir, "index_metadata.json")
    index_path = artifact_file(out_dir, SPEC)

    np.save(embeddings_path, result.embeddings)
    pd.DataFrame({id_column: result.ids, "row_index": range(len(result.ids))}).to_csv(
        id_mapping_path, index=False
    )
    spec = {
        "format": INDEX_FORMAT,
        "dataset": dataset,
        "id_column": id_column,
        "embeddings_sha256": _digest(embeddings_path),
        "mapping_sha256": _digest(id_mapping_path),
    }
    index_path.write_text(json.dumps(spec, indent=2) + "\n")
    metadata = {
        "dataset": dataset,
        "backend": "sklearn-nearest-neighbors",
        "index_format": INDEX_FORMAT,
        "metric": "cosine",
        "id_column": id_column,
        **result.summary(),
        "faiss": "optional future backend; not required for Phase 1",
    }
    metadata_path.write_text(json.dumps(metadata, indent=2) + "\n")
    return SavedIndex(out_dir, metadata_path, embeddings_path, id_mapping_path, index_path)


def load_index_matrix(index_dir: Path) -> tuple[np.ndarray, pd.DataFrame, dict[str, object]]:
    index_dir = artifact_path(index_dir)
    metadata = json.loads(artifact_file(index_dir, "index_metadata.json").read_text())
    column = metadata.get("id_column", metadata.get("profile_id_column", "site_id"))
    matrix_path, mapping_path = (
        artifact_file(index_dir, "embeddings.npy"),
        artifact_file(index_dir, "id_mapping.csv"),
    )
    spec_path = artifact_file(index_dir, SPEC)
    if "index_format" in metadata or spec_path.exists():
        if metadata.get("index_format") != INDEX_FORMAT or not spec_path.is_file():
            raise ValueError("Missing or unsupported index specification")
        expected = {
            "format": INDEX_FORMAT,
            "dataset": metadata.get("dataset"),
            "id_column": column,
            "embeddings_sha256": _digest(matrix_path),
            "mapping_sha256": _digest(mapping_path),
        }
        if json.loads(spec_path.read_text()) != expected:
            raise ValueError("Index matrix, mapping or metadata differs from the specification")
    if metadata.get("metric", metadata.get("distance_metric")) != "cosine":
        raise ValueError("Expected cosine index metadata")
    embeddings = np.load(matrix_path, allow_pickle=False)
    id_mapping = pd.read_csv(mapping_path, dtype={column: str}, keep_default_na=False)
    if list(id_mapping) != [column, "row_index"] or not np.array_equal(
        id_mapping.row_index.to_numpy(), np.arange(len(embeddings))
    ):
        raise ValueError("Index rows must be ordered and complete")
    _validate(embeddings, id_mapping[column])
    if embeddings.shape != (
        metadata.get("n_embeddings_loaded"),
        metadata.get("embedding_dimension"),
    ) or metadata.get("n_matched_to_manifest") != len(embeddings):
        raise ValueError("Index shape or count differs from metadata")
    return embeddings, id_mapping, metadata


def load_sklearn_index(index_dir: Path) -> LoadedSklearnIndex:
    """Rebuild from validated arrays. Legacy pickle sidecars are never executed."""

    embeddings, id_mapping, metadata = load_index_matrix(index_dir)
    index = build_sklearn_index(embeddings)
    return LoadedSklearnIndex(
        index=index,
        embeddings=embeddings,
        id_mapping=id_mapping,
        metadata=metadata,
    )
