"""Portable cosine index and paired-label checks using three invented sites."""

import json
import sys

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


def symlink_or_skip(path, target, *, directory=False):
    try:
        path.symlink_to(target, target_is_directory=directory)
    except OSError as exc:
        if sys.platform == "win32" and getattr(exc, "winerror", None) == 1314:
            pytest.skip("Windows symbolic-link creation privilege unavailable")
        raise


def test_index_rejects_traversal(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(ValueError, match="traversal"):
        save_sklearn_index(gallery(), tmp_path / "unsafe" / ".." / "escape", dataset="test")


def test_index_rejects_linked_components(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    outside = tmp_path / "private"
    outside.write_text("preserved")
    directory = tmp_path / "index"
    directory.mkdir()
    symlink_or_skip(directory / "id_mapping.csv", outside)
    with pytest.raises(ValueError, match="link"):
        save_sklearn_index(gallery(), directory, dataset="test")
    assert outside.read_text() == "preserved"
    assert not (directory / "embeddings.npy").exists()


def test_embedding_path_does_not_follow_directory_link(tmp_path, monkeypatch):
    from perturb_lm.retrieval.embeddings import load_site_embeddings

    monkeypatch.chdir(tmp_path)
    real = tmp_path / "real"
    real.mkdir()
    symlink_or_skip(tmp_path / "alias", real, directory=True)
    with pytest.raises(ValueError, match="Links"):
        load_site_embeddings(tmp_path / "alias" / "site.csv", gallery().manifest)
