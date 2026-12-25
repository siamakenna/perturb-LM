"""Synthetic, offline tests. No dataset, account or model download is required."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

import compare
import numpy as np
import pandas as pd
import pilot
import precision
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import rx_common
from sklearn.metrics import average_precision_score


def test_hash_selection_reproducible_across_row_order():
    names = ["mock.W1", "mock.W2", "mock.W3", "mock.W4"]
    ex = np.array([1, 1, 1, 2])
    guide = np.array([2, 2, 3, 2])
    expected = {min(names[:2], key=lambda s: hashlib.sha256(s.encode()).digest()), *names[2:]}
    for order in ([0, 1, 2, 3], [2, 1, 0, 3], [3, 0, 1, 2]):
        rows = np.array(names)[order]
        q = precision.anchors(rows, ex[order], guide[order])
        assert set(rows[q]) == expected
        assert np.all(np.diff(q) > 0)


def test_same_experiment_or_same_address_excluded_before_max_pool():
    # The three top-scoring wells each fail at least one exclusion.
    x = np.array([[1.0], [0.97], [0.93], [0.2], [0.4], [0.1], [0.3]])
    ex = np.array([0, 0, 1, 2, 1, 2, 1])
    addr = np.array([0, 1, 0, 2, 2, 1, 3])
    guide = np.array([0, 0, 0, 0, 1, 1, 2])
    genes = np.array(["a", "a", "b"])
    orig, cross, available = precision.score(x, np.array([0]), ex, addr, guide, genes)
    assert (orig[0], cross[0], available[0]) == (1 / 3, 1.0, 3)


def test_exact_and_cross_support_independent():
    genes = np.array(["a", "a", "b"])
    original, cross = precision.endpoint(np.array([-np.inf, 0.1, 0.5]), 0, genes)
    assert np.isnan(original) and cross == 0.5
    original, cross = precision.endpoint(np.array([0.1, -np.inf, 0.5]), 0, genes)
    assert original == 0.5 and np.isnan(cross)


@pytest.mark.parametrize("seed", range(5))
def test_endpoint_matches_reference_with_ties_and_reordered_candidates(seed):
    rng = np.random.default_rng(seed)
    genes = np.repeat(["a", "b", "c", "d"], 4)
    raw = rng.integers(-2, 3, size=len(genes)).astype(float)
    raw[rng.choice(len(raw), 3, replace=False)] = -np.inf
    for i in range(len(genes)):
        exact, cross = precision.endpoint(raw, i, genes)
        keep = np.isfinite(raw)
        if keep[i]:
            assert exact == pytest.approx(
                average_precision_score(np.arange(len(raw))[keep] == i, raw[keep])
            )
        else:
            assert np.isnan(exact)
        keep[i] = False
        match = (genes == genes[i]) & keep
        if match.any():
            assert cross == pytest.approx(average_precision_score(match[keep], raw[keep]))
        else:
            assert np.isnan(cross)


def test_cross_removes_own_guide_even_when_tied():
    scores = np.array([1.0, 1.0, 1.0, 1.0])
    assert precision.endpoint(scores, 0, np.array(["a", "a", "a", "b"])) == (0.25, 2 / 3)
    np.testing.assert_array_equal(scores, 1)


def test_group_centroids_weight_guides_equally():
    meta = pd.DataFrame({"treatment": ["d", "b", "b", "b"], "gene": ["a"] * 4})
    keys, label, matrix = pilot.guide(
        meta,
        np.array([[4.0], [0.0], [0.0], [0.0]]),
        np.ones(4, bool),
        np.array([0.0]),
        np.array([2.0]),
    )
    assert keys.tolist() == ["b", "d"]
    _, average = pilot.group(matrix, label)
    np.testing.assert_array_equal(average, [[1.0]])


def test_holdout_hash_known_values():
    assert [pilot.fold(k) for k in ("GENE_A", "GENE_B", "EXPERIMENT_B", "SYNTH_A")] == [0, 2, 3, 4]


def test_annotation_scrub_is_literal_and_handles_brackets():
    raw = "FUNCTION: MockA helps molecular circuits (PubMed 413) {ECO:1} 3mock ABC [other]."
    assert pilot.clean(raw, re.compile("mocka", re.I)) == "helps molecular circuits"


def test_clean_duplicate_and_exclusion_rules(tmp_path):
    source = tmp_path / "fixture.tsv"
    desc = "one two three four five six seven eight nine"
    pd.DataFrame(
        [
            ["id0", "MockA", "", "ProteinA", desc],
            ["id1", "MockB", "", "ProteinB", desc],
            ["id2", "MockC", "", "ProteinC", desc + " ten"],
            ["id3", "MockD", "", "ProteinD", desc + " eleven"],
            ["id4", "MockE", "", "ProteinE", "too short"],
        ],
        columns=["entry", "primary", "aliases", "names", "raw"],
    ).to_csv(source, sep="\t", index=False)
    cp = pd.DataFrame(
        {
            "Metadata_gene": ["MockC"],
            "Metadata_pert_iname": ["drug0"],
            "Metadata_InChIKey": ["compound0"],
        }
    )
    output = pilot.annotations(source, {f"Mock{x}" for x in "ABCDE"}, cp)
    assert output[output.elig].gene.tolist() == ["MockD"]
    assert set(output.manual_review) == {"pending"}
    assert "raw" not in output


def test_all_scores_and_empty_heldout_text():
    profiles = np.array([[1.0, 2.0], [0.4, 0.3], [0.1, 1.2]])
    values, unseen = pilot.score_models(
        ["cat dog", "moose parrot", "duck alpaca tiger"],
        ["newtokens", "dog"],
        profiles,
        profiles,
    )
    assert unseen == 1
    assert all(v.shape == (2, 3) and np.isfinite(v).all() for v in values.values())
    np.testing.assert_allclose(values["constant"][0], values["constant"][1])


def test_assignment_matrix_for_ties_and_permutations():
    q = np.array(["x", "y"])
    g = np.array(["x", "y", "y", "x"])
    scores = np.array([[3.0, 3.0, 1.0, 3.0], [2.0, 2.0, 2.0, 2.0]])
    matrix = compare.candidate_ap(scores, q, g)
    for i, row in enumerate(scores):
        for j, target in enumerate(q):
            expected = average_precision_score(g == target, row)
            assert matrix[i, j] == pytest.approx(expected)
            assert pilot.direct_ap(g == target, row) == pytest.approx(expected)
    with pytest.raises(ValueError, match="ties"):
        pilot.permutations(scores, q[:, None] == g, matrix.diagonal(), np.random.default_rng(7))
    scores = np.array([[3.0, 2.0, 1.0, 4.0], [3.0, 2.0, 4.0, 1.0]])
    matrix = compare.candidate_ap(scores, q, g)
    draws = pilot.permutations(scores, q[:, None] == g, matrix.diagonal(), np.random.default_rng(7))
    rng = np.random.default_rng(7)
    expected = np.array([matrix[rng.permutation(2), np.arange(2)] for _ in range(999)])
    np.testing.assert_allclose(draws, expected, rtol=0, atol=1e-12)


def test_read_matrix_aligns_wells_and_marks_missing(tmp_path):
    path = tmp_path / "profiles.parquet"
    pq.write_table(pa.table({"well_id": ["a", "c"], "v": [2, 3], "w": [4, 5]}), path)
    array, good = rx_common.read_matrix(path, pd.Index(["c", "b", "a"]), 1)
    assert array.dtype == np.float32
    np.testing.assert_array_equal(good, [True, False, True])
    np.testing.assert_array_equal(array, [[3, 5], [np.nan, np.nan], [2, 4]])
    pq.write_table(pa.table({"well_id": ["a", "a"], "v": [2, 3]}), path)
    with pytest.raises(ValueError, match="identifiers"):
        rx_common.read_matrix(path, pd.Index(["a"]), 1)


def test_precision_side_checks():
    with pytest.raises(AssertionError):
        compare.summarize_changes([1.0, np.nan], [np.nan, 1.0])
    with pytest.raises(ValueError, match="Infinite"):
        compare.summarize_changes([np.inf], [1.0])
    result = compare.summarize_changes([np.nan, 0.5, 0.5, 0.5], [np.nan, 0.2, 0.7, 0.5 + 1e-13])
    assert (result["n"], result["higher"], result["lower"], result["outside"]) == (3, 1, 1, 2)


def test_input_and_output_guards(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    f = data / "tiny"
    f.write_bytes(b"test")
    original = rx_common.digest(f)
    rx_common.verify(f, original, 4)
    f.write_bytes(b"swap")
    with pytest.raises(ValueError, match="Digest"):
        rx_common.verify(f, original, 4)
    with pytest.raises(ValueError, match="Size"):
        rx_common.verify(f, original, 1)
    assert not (tmp_path / "checkout").exists()
    monkeypatch.setattr(rx_common, "CHECKOUT", tmp_path / "checkout")
    with pytest.raises(ValueError, match="checkout"):
        rx_common.prepare_output(tmp_path / "checkout" / "results", data)
    with pytest.raises(ValueError, match="inputs"):
        rx_common.prepare_output(data / "results", data)
    dst = rx_common.prepare_output(tmp_path / "private", data)
    with pytest.raises(FileExistsError):
        rx_common.prepare_output(dst, data)
    assert isinstance(dst, Path)


def test_exact_guide_inverts_to_a_feasible_integer_rank():
    n = np.array([1, 4, 7, 49, 1187])
    compare.check_rank_bounds(1 / n, n, exact=True)
    with pytest.raises(ValueError, match="rank bound"):
        compare.check_rank_bounds(1 / (n + 1), n, exact=True)
    # Valid as a multi-positive AP, impossible as a single positive's AP.
    score = np.array([(1 + 2 / 3) / 2])
    compare.check_rank_bounds(score, np.array([3]), exact=False)
    with pytest.raises(ValueError, match="reciprocal"):
        compare.check_rank_bounds(score, np.array([3]), exact=True)


def test_design_binds_masks_labels_text_and_training_cache():
    ann = pd.DataFrame({"id": ["X"], "gene": ["gene"], "clean": ["text"], "elig": [True]})
    counts = pd.DataFrame({"train_genes": [1] * 5})
    scores, cache = {}, {}
    for i in range(5):
        for k, key in enumerate(("tr", "te", "ct")):
            mask = np.zeros(126900, dtype=bool)
            mask[k] = True
            scores[f"{i}{key}"] = mask
        scores[f"{i}query"] = np.array(["gene"])
        scores[f"{i}gallery"] = np.array(["a", "b"])
        scores[f"{i}gene"] = np.array(["gene", "gene"])
        cache[f"{i}training_order"] = np.array(["train"])
        cache[f"{i}train_profiles"] = np.ones((1, 951))
        cache[f"{i}gallery_profiles"] = np.ones((2, 951))

    def signature():
        return compare.pilot_design(ann, counts, scores, cache)

    valid = signature()
    scores["0te"][[1, 3]] = [False, True]
    assert signature() != valid  # Same support, different members.
    scores["0te"][[1, 3]] = [True, False]
    scores["2gallery"] = scores["2gallery"][::-1]
    assert signature() != valid
    scores["2gallery"] = scores["2gallery"][::-1]
    ann.loc[0, "clean"] = "other text"
    assert signature() != valid
    ann.loc[0, "clean"] = "text"
    assert signature() == valid

    scores["0te"][:] = False
    with pytest.raises(ValueError, match="mask"):
        signature()
    scores["0te"][1] = True
    cache["3training_order"] = scores["3query"]
    with pytest.raises(ValueError, match="overlap"):
        signature()
    cache["3training_order"] = np.array(["train"])
    cache["0train_profiles"][0, 0] = np.nan
    with pytest.raises(ValueError, match="cached profiles"):
        signature()


def test_redaction_uses_the_entire_annotation_roster(tmp_path):
    source = tmp_path / "fixture.tsv"
    desc = "one two three four five six seven eight switch"
    pd.DataFrame(
        [
            ["id0", "MockA", "", "ProteinA", desc],
            ["id1", "MockB", "switch", "ProteinB", "another description"],
        ],
        columns=["entry", "primary", "aliases", "names", "raw"],
    ).to_csv(source, sep="\t", index=False)
    cp = pd.DataFrame(
        {"Metadata_gene": ["other"], "Metadata_pert_iname": ["drug"], "Metadata_InChIKey": ["key"]}
    )
    single = pilot.annotations(source, {"MockA"}, cp)
    both = pilot.annotations(source, {"MockA", "MockB"}, cp)
    assert single.iloc[0].clean == desc
    assert both.iloc[0].clean == desc.removesuffix(" switch")


def test_sparse_pilot_matches_training_only_closed_form():
    """Independently evaluate centered ridge with a tiny hand-built word matrix."""
    train = ["x red red green", "green blue", "blue red"]
    query = ["red x blue unseen", "red green blue"]
    y = np.array([[1.0, 0.2], [0.4, 0.8], [0.05, 1.2]])
    gallery = np.eye(2)
    observed, empty = pilot.score_models(train, query, y, gallery)
    assert empty == 0

    # Every training term has document frequency two, so its IDF cancels in
    # L2 normalization. One-character and held-out terms contribute no column.
    x = np.array([[2, 1, 0], [0, 1, 1], [1, 0, 1], [1, 0, 1], [1, 1, 1]], float)
    x /= np.linalg.norm(x, axis=1, keepdims=True)

    def normalized(v):
        return v / np.linalg.norm(v, axis=1, keepdims=True)

    def expected(features):
        center = features[:3].mean(0)
        a = features[:3] - center
        weights = np.linalg.solve(a.T @ a + np.eye(a.shape[1]), a.T @ (y - y.mean(0)))
        return normalized((features[3:] - center) @ weights + y.mean(0))

    lengths = np.log1p(np.array([4, 2, 2, 4, 3])[:, None])
    for method, reference in [
        ("function", expected(x)),
        ("length", expected(lengths)),
        ("constant", normalized(np.tile(y.mean(0), (2, 1)))),
    ]:
        np.testing.assert_allclose(observed[method], reference, atol=1e-12, rtol=0)
