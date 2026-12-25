"""Portable cosine index and paired-label checks using three invented sites."""

import json

import numpy as np
import pandas as pd
import pytest

from perturb_lm.retrieval.embeddings import EmbeddingLoadResult
from perturb_lm.retrieval.index import load_index_matrix, load_sklearn_index, save_sklearn_index
from perturb_lm.retrieval.search import shuffled_label_retrieval


def gallery():
    labels = ["001", "010", "011"]
    return EmbeddingLoadResult(labels, np.eye(3), pd.DataFrame({"site_id": labels}), 3, 0)


def test_index_rebuilds_from_verified_matrix_preserving_ids(tmp_path):
    saved = save_sklearn_index(gallery(), tmp_path, dataset="example")
    assert saved.index_path.suffix == ".json"
    loaded = load_sklearn_index(tmp_path)
    assert loaded.id_mapping.site_id.tolist() == ["001", "010", "011"]
    distances, positions = loaded.index.kneighbors(np.eye(3), n_neighbors=1)
    np.testing.assert_array_equal(positions[:, 0], np.arange(3))
    np.testing.assert_allclose(distances, 0)


@pytest.mark.parametrize("change", ["mapping", "matrix", "dimensions", "missing_spec"])
def test_reject_mismatched_artifacts(tmp_path, change):
    saved = save_sklearn_index(gallery(), tmp_path, dataset="example")
    if change == "mapping":
        saved.id_mapping_path.write_text("site_id,row_index\\n010,0\\n001,1\\n011,2\\n")
    elif change == "matrix":
        np.save(saved.embeddings_path, 2 * np.eye(3))
    elif change == "dimensions":
        metadata = json.loads(saved.metadata_path.read_text())
        metadata["embedding_dimension"] = 4
        saved.metadata_path.write_text(json.dumps(metadata))
    else:
        saved.index_path.unlink()
    with pytest.raises(ValueError):
        load_index_matrix(tmp_path)


def test_legacy_index_validates_row_order_without_loading_pickle(tmp_path):
    saved = save_sklearn_index(gallery(), tmp_path, dataset="example")
    saved.index_path.unlink()
    legacy = json.loads(saved.metadata_path.read_text())
    legacy.pop("index_format")
    saved.metadata_path.write_text(json.dumps(legacy))
    (tmp_path / "sklearn_nearest_neighbors.pkl").write_bytes(b"not a pickle")
    assert load_sklearn_index(tmp_path).index.metric == "cosine"
    saved.id_mapping_path.write_text("site_id,row_index\\n001,0\\n010,2\\n011,1\\n")
    with pytest.raises(ValueError, match="ordered"):
        load_index_matrix(tmp_path)


def test_shuffling_moves_the_label_and_its_id_as_a_pair():
    candidates = gallery().manifest.assign(
        perturbation_key=["a", "b", "c"], perturbation_id=["1", "2", "3"]
    )
    queries = pd.DataFrame({"query_id": ["q1", "q2"]})
    for seed in range(6):
        observed = shuffled_label_retrieval(queries, candidates, dataset="test", top_k=3, seed=seed)
        mapping = dict(zip(observed.perturbation_key, observed.perturbation_id, strict=True))
        assert mapping == {"a": "1", "b": "2", "c": "3"}
        assert observed.groupby("site_id").perturbation_id.nunique().eq(1).all()
