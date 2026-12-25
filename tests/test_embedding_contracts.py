"""Synthetic checks for site IDs, file formats and physical row alignment."""

import numpy as np
import pandas as pd
import pytest

from perturb_lm.retrieval.embeddings import (
    align_embeddings_to_manifest,
    load_site_embeddings,
    normalize_embeddings,
)


def manifest(*ids):
    return pd.DataFrame({"site_id": ids, "position": range(len(ids))}, index=[7] * len(ids))


@pytest.mark.parametrize("suffix", ["csv", "parquet", "npz"])
def test_exact_ids_manifest_order_and_repeated_index(tmp_path, suffix):
    path = tmp_path / f"test.{suffix}"
    ids = ["01", "1", "99"]
    rows = pd.DataFrame({"site_id": ids, "x": [10, 20, 30]})
    if suffix == "csv":
        rows.to_csv(path, index=False)
    elif suffix == "parquet":
        rows.to_parquet(path, index=False)
    else:
        np.savez(path, record_ids=np.array(ids, dtype="S"), embeddings=rows[["x"]].to_numpy())
    result = load_site_embeddings(path, manifest("1", "missing", "01"), normalize=False)
    assert result.ids == ["1", "01"]
    assert result.manifest.position.tolist() == [0, 2]
    assert result.matched == 2 and result.unmatched == 1
    np.testing.assert_array_equal(result.embeddings, [[20], [10]])


@pytest.mark.parametrize("invalid", [None, pd.NA, np.nan, "", "  ", "null", "a"])
def test_both_id_lists_require_unique_present_ids(invalid):
    with pytest.raises(ValueError, match="ID"):
        align_embeddings_to_manifest(["a", invalid], np.eye(2), manifest("a", "b"))
    with pytest.raises(ValueError, match="ID"):
        align_embeddings_to_manifest(["a", "b"], np.eye(2), manifest("a", invalid))


@pytest.mark.parametrize("normalize", [True, False])
@pytest.mark.parametrize("bad", [np.nan, np.inf, -np.inf])
def test_nonfinite_unmatched_embedding_rejected(tmp_path, bad, normalize):
    path = tmp_path / "test.npz"
    np.savez(path, ids=["a", "b"], features=[[1.0], [bad]])
    with pytest.raises(ValueError, match="finite"):
        load_site_embeddings(path, manifest("a"), normalize=normalize)


@pytest.mark.parametrize(
    "values",
    [
        {"ids": np.array(["a", "b"], dtype=object), "embeddings": np.eye(2)},
        {"embeddings": np.eye(2, dtype=object)},
        {"embeddings": np.eye(2), "features": np.eye(2)},
        {"embeddings": np.eye(2), "ids": ["a", "b"], "site_id": ["b", "a"]},
        {"embeddings": np.eye(2), "ids": [["a"], ["b"]]},
        {"embeddings": np.eye(2), "ids": ["a"]},
        {"ids": ["a", "b"]},
        {"embeddings": np.zeros((2, 0))},
        {"embeddings": np.eye(2, dtype=complex)},
    ],
)
def test_reject_unsafe_or_ambiguous_archives(tmp_path, values):
    path = tmp_path / "test.npz"
    np.savez(path, **values)
    with pytest.raises(ValueError):
        load_site_embeddings(path, manifest("0", "1", "a", "b"))


def test_no_silent_loss_of_malformed_numeric_column(tmp_path):
    source = tmp_path / "emb.csv"
    source.write_text("site_id,x,y\na,1,2\nb,3,error\n")
    with pytest.raises(ValueError, match="numeric"):
        load_site_embeddings(source, manifest("a", "b"))


@pytest.mark.parametrize("suffix", ["npy", "npz"])
def test_positional_ids_are_zero_based_and_independent_of_manifest_order(tmp_path, suffix):
    path = tmp_path / f"test.{suffix}"
    (np.save if suffix == "npy" else np.savez)(path, np.eye(2))
    result = load_site_embeddings(path, manifest("1", "0"))
    np.testing.assert_array_equal(result.embeddings, np.eye(2)[::-1])


def test_normalization_is_finite_for_extreme_values_and_preserves_zero():
    rows = [[1e300, 0], [0, 1e-300], [0, 0]]
    np.testing.assert_array_equal(normalize_embeddings(rows), [[1, 0], [0, 1], [0, 0]])


def test_partial_positional_match_cannot_shift_one_based_ids(tmp_path):
    path = tmp_path / "test.npy"
    np.save(path, np.eye(2))
    with pytest.raises(ValueError, match="zero-based"):
        load_site_embeddings(path, manifest("1", "2"))


def test_csv_duplicate_column_cannot_become_an_embedding_feature(tmp_path):
    path = tmp_path / "test.csv"
    path.write_text("site_id,site_id,x\na,12,2\nb,13,3\n")
    with pytest.raises(ValueError, match="Duplicate"):
        load_site_embeddings(path, manifest("a", "b"))
