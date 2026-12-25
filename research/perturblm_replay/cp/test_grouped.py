"""Synthetic, offline tests for the opt-in grouped CPJUMP1 diagnostic."""

import importlib.util
import itertools
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import torch

spec = importlib.util.spec_from_file_location("cp_grouped", Path(__file__).with_name("grouped.py"))
cp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cp)


def metadata():
    return pd.DataFrame(
        {
            "plate": ["a", "a", "b", "b", "c", "c", "c"],
            "well": ["01", "02", "01", "03", "02", "03", "04"],
            "label": ["one", "one", "one", "two", "one", "two", "three"],
            "Metadata_pert_type": ["trt", "trt", "trt", "control", "trt", "control", "trt"],
        }
    )


def test_manifest_reserves_final_plates():
    plates = [Path(item[0]).parent.name for item in cp.development_inputs()]
    assert not cp.FINAL.intersection(plates)
    assert len(set(itertools.combinations(plates, 3))) == 84
    assert set(cp.SMOKE) <= set(plates)


def test_malformed_manifest_rejected_before_data_access(tmp_path, monkeypatch):
    bad = tmp_path / "cp.json"
    bad.write_text('{"inputs":[]}')
    monkeypatch.setattr(cp, "MANIFEST", bad)
    with pytest.raises(ValueError, match="manifest"):
        cp.load_data(tmp_path)


def test_wrong_profile_rejected(tmp_path):
    target = tmp_path / "cp" / cp.development_inputs()[0][0]
    target.parent.mkdir(parents=True)
    target.write_bytes(b"not a profile")
    with pytest.raises(ValueError, match="checksum"):
        cp.load_data(tmp_path)


def test_spatial_filter_before_pooling():
    val = metadata()
    gallery = cp.Gallery(val)
    # The two control wells share an address. The final treatment has no replicate.
    np.testing.assert_array_equal(gallery.query, [0, 1, 2, 4])
    assert not gallery.mask[0, 1]  # same plate
    assert not gallery.mask[0, 2]  # same well
    assert gallery.mask[0, 4]
    scores = np.ones(gallery.mask.shape)
    rank, n = gallery.score(scores)
    np.testing.assert_array_equal(n, [3, 3, 3, 2])
    np.testing.assert_array_equal(rank, n)
    scores[0, 1] = 1000
    scores[0, 2] = 1000
    scores[0, 4] = 0
    # Two valid control wells pool to one candidate. Excluded high scores do not count.
    assert gallery.score(scores)[0][0] == 3


def test_invalid_scores_and_duplicate_wells():
    val = metadata()
    with pytest.raises(ValueError, match="Duplicate"):
        cp.Gallery(pd.concat([val, val.iloc[:1]]))
    gallery = cp.Gallery(val)
    for bad in (np.zeros((2, 2)), np.full(gallery.mask.shape, np.nan)):
        with pytest.raises(ValueError, match="score"):
            gallery.score(bad)


def test_missing_treatment_stratum_is_null():
    val = metadata()
    val["Metadata_pert_type"] = "control"
    gallery = cp.Gallery(val)
    summary = gallery.summary(np.full(len(gallery.query), 0.4))
    assert summary["control"] == pytest.approx(0.4)
    assert summary["treatment_macro"] is None


def test_macro_weights_labels_once():
    val = metadata()
    val.loc[5, "well"] = "05"
    val["Metadata_pert_type"] = "trt"
    gallery = cp.Gallery(val)
    ap = np.where(gallery.labels[gallery.query] == "one", 1.0, 0.5)
    assert len(ap) == 6
    assert gallery.summary(ap)["treatment_macro"] == 0.75
    assert gallery.summary(ap)["control"] is None


def test_text_field_boundary_and_train_only_vocabulary():
    val = pd.DataFrame(
        {
            "Metadata_gene": ["aa", "bb", "unseen"],
            "Metadata_pert_type": ["trt"] * 3,
            "Metadata_control_type": [None] * 3,
            "Metadata_negcon_control_type": ["trt"] * 3,
            "Metadata_target_sequence": ["forbidden"] * 3,
            "Metadata_broad_sample": ["hidden"] * 3,
        }
    )
    assert cp.render(val).tolist() == ["aa trt", "bb trt", "unseen trt"]
    assert cp.render(val, remove=True).tolist() == ["trt"] * 3
    train = np.array([0, 1])
    test = np.array([2])
    codes = {"aa": "z1", "bb": "z0", "unseen": "z2"}
    original = cp.vectorize(cp.render(val), train, test)
    coded = cp.vectorize(cp.render(val, codes=codes), train, test)
    assert "unseen" not in original[2].vocabulary_
    assert "z2" not in coded[2].vocabulary_
    x, t = cp.align(original, coded, codes)
    np.testing.assert_allclose(x, original[0])
    np.testing.assert_allclose(t, original[1])
    with pytest.raises(ValueError, match="bijective"):
        cp.align(original, coded, {"aa": "z0", "bb": "z0"})


def test_cross_plate_sampling_and_coordinate_neural_control():
    torch.set_num_threads(1)
    n = 48
    labels = np.repeat([f"label{i}" for i in range(n)], 2)
    genes = np.repeat([f"gene{i}" for i in range(n)], 2)
    meta = pd.DataFrame({"plate": ["a", "b"] * n, "label": labels, "Metadata_gene": genes})
    rng = np.random.default_rng(5)
    idx = cp.sample_batch(rng, cp.sample_groups(meta), meta.plate.to_numpy())
    assert len(set(idx)) == 2 * n
    assert all(labels[i] == labels[j] for i, j in zip(idx[::2], idx[1::2], strict=True))
    assert all(meta.plate[i] != meta.plate[j] for i, j in zip(idx[::2], idx[1::2], strict=True))
    train, query = np.arange(2 * n), np.arange(5)
    mapping = {gene: f"z{n - i}" for i, gene in enumerate(sorted(set(genes)))}
    original = cp.vectorize(genes, train, query)
    coded = cp.vectorize(np.array([mapping[k] for k in genes]), train, query)
    aligned = cp.align(original, coded, mapping)
    y, g = rng.normal(size=(2 * n, 64)), rng.normal(size=(8, 64))
    eigensystem = np.linalg.eigh(np.cov(y, rowvar=False))
    model_args = (y, g, eigensystem, meta, "dual")
    first = cp.dual(original, *model_args)
    assert first.shape == (5, 8)
    assert np.isfinite(first).all()
    assert first.tobytes() == cp.dual(aligned, *model_args).tobytes()


def test_incomplete_results_cannot_pass_full_coverage():
    with pytest.raises(ValueError, match="support"):
        cp.summarize([{"treatment": 52}], smoke=False)


compare_spec = importlib.util.spec_from_file_location(
    "cp_compare", Path(__file__).with_name("compare.py")
)
checker = importlib.util.module_from_spec(compare_spec)
compare_spec.loader.exec_module(checker)


def mock_summary():
    return {
        "mode": "smoke",
        "manifest_sha256": cp.PIN,
        "folds": 1,
        "folds_with_treatments": 1,
        "treatment_count_histogram": {"52": 1},
        "totals": {
            "treatment": 52,
            "control": 128,
            "seen_label": 52,
            "seen_gene": 52,
            "sklearn_ap_checks": 78,
            "aligned_score_bytes_identical": 1,
            "alignment_rank_changes": 0,
            "unmatched_order_rank_changes": 12,
            "whitened_code_rank_changes": 0,
        },
        "equal_fold_means": {
            name: {"treatment_macro": 0.1, "control": 0.2} for name in checker.METHODS
        },
    }


def test_calibration_checks_exact_counts_and_no_relative_tolerance():
    ref, obs = mock_summary(), mock_summary()
    assert checker.compare(ref, obs)["pass"]
    obs["equal_fold_means"]["ridge1"]["control"] += 1.01e-12
    obs["totals"]["unmatched_order_rank_changes"] -= 1
    result = checker.compare(ref, obs)
    assert not result["pass"]
    assert len(result["differences"]) == 2


@pytest.mark.parametrize("bad", [float("inf"), float("nan"), -0.5, 0.0, None, False])
def test_malformed_values_rejected(bad):
    ref, obs = mock_summary(), mock_summary()
    obs["equal_fold_means"]["ridge1"]["control"] = bad
    with pytest.raises(ValueError, match="average precision"):
        checker.compare(ref, obs)


def test_duplicate_keys_and_missing_methods_cannot_pass(tmp_path):
    source = tmp_path / "report.json"
    source.write_text('{"folds": 84, "folds": 83}')
    with pytest.raises(ValueError, match="Duplicate"):
        checker.load(source)
    obs = mock_summary()
    del obs["equal_fold_means"]["dual_s1"]
    with pytest.raises(ValueError, match="model panel"):
        checker.compare(mock_summary(), obs)


def test_failed_coordinate_control_cannot_be_a_reference():
    ref = mock_summary()
    ref["totals"]["alignment_rank_changes"] = 1
    with pytest.raises(ValueError, match="coordinate"):
        checker.compare(ref, ref)


@pytest.mark.parametrize("invalid", ["unknown", None, "control"])
def test_invalid_or_inconsistent_query_strata(invalid):
    val = metadata()
    val.loc[0, "Metadata_pert_type"] = invalid
    with pytest.raises(ValueError, match="stratum"):
        cp.Gallery(val)


def test_distinct_well_scores_are_masked_then_max_pooled_per_label():
    val = metadata()
    gallery = cp.Gallery(val)
    scores = np.zeros(gallery.mask.shape)
    # Candidate order: three blocked positive wells, a valid negative, the
    # admissible positive, a better replicate of the negative, a tied negative.
    scores[0] = [100, 100, 100, 0.1, 0.5, 0.9, 0.5]
    ranks, counts = gallery.score(scores)
    assert counts[0] == 3 and ranks[0] == 3
    scores[0, 5] = 0.2
    assert gallery.score(scores)[0][0] == 2


def test_summary_rejects_unscored_supported_query():
    gallery = cp.Gallery(metadata())
    for invalid in (np.zeros(4), np.ones(3), np.array([0.1, 0.5, np.nan, 1.0])):
        with pytest.raises(ValueError, match="per supported query"):
            gallery.summary(invalid)


@pytest.mark.parametrize("missing", ["treatment_macro", "control"])
def test_missing_method_value_cannot_silently_change_fold_denominator(missing):
    summary = mock_summary()
    fold = dict(summary["totals"], metrics=summary["equal_fold_means"])
    cp.summarize([fold], smoke=True)
    fold["metrics"]["ridge10"][missing] = None
    with pytest.raises(ValueError, match="stratum"):
        cp.summarize([fold], smoke=True)


def test_missing_gene_does_not_create_independent_sample_groups():
    meta = pd.DataFrame(
        {
            "label": ["a", "a", "b", "b", "c", "c"],
            "Metadata_gene": [None, None, None, None, "gene", "gene"],
        }
    )
    groups = cp.sample_groups(meta)
    assert len(groups) == 2
    assert len(groups["unknown"]) == 2
    assert len(groups["gene"]) == 1
