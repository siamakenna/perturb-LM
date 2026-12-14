import numpy as np
import pandas as pd
import pytest

from perturb_lm.modeling.phase3c import (
    LinearSyntheticTextEncoder,
    make_synthetic_phase3c_profiles,
    run_phase3c_alignment,
)
from perturb_lm.modeling.phase3c_extensions import (
    EXTENDED_METHODS,
    HISTORICAL_METHODS,
    make_extended_split,
    run_phase3c_extended_alignment,
    train_centroid_scores,
    vectorized_bootstrap_mean,
    write_phase3c_extended_summary,
)
from perturb_lm.modeling.phase3c_tuning import gradient_boosting_projection


def _point(summary, mode, metric="average_precision"):
    rows = summary[
        (summary["mode"] == mode)
        & (summary["comparison"] == "point_estimate")
        & (summary["metric"] == metric)
    ]
    return float(rows["estimate"].iloc[0])


def test_held_out_gene_split_keeps_genes_and_sibling_treatments_together():
    profiles, _ = make_synthetic_phase3c_profiles(seed=0, n_treatments=24)
    profiles.loc[profiles.index[:4], "Metadata_gene"] = ""
    split = make_extended_split(profiles, split_type="held_out_gene", seed=0)
    frame = split.frame
    train_genes = set(frame.loc[frame["split"] == "train", "Metadata_gene"]) - {""}
    test_genes = set(frame.loc[frame["split"] == "test", "Metadata_gene"])
    assert test_genes and train_genes.isdisjoint(test_genes)
    assert (frame.loc[frame["Metadata_gene"] == "", "split"] == "train").all()
    assert any("without a Metadata_gene" in warning for warning in split.warnings)
    # Each synthetic gene has three treatments; all of them move together.
    for gene in test_genes:
        assert (frame.loc[frame["Metadata_gene"] == gene, "split"] == "test").all()


def test_held_out_gene_split_casefolds_gene_symbols():
    profiles, _ = make_synthetic_phase3c_profiles(seed=1, n_treatments=16)
    upper = profiles["treatment"].str.endswith(("0", "2", "4"))
    profiles.loc[upper, "Metadata_gene"] = profiles.loc[upper, "Metadata_gene"].str.upper()
    split = make_extended_split(profiles, split_type="held_out_gene", seed=1)
    keys = split.frame["Metadata_gene"].str.casefold()
    for _, group in split.frame.groupby(keys):
        assert group["split"].nunique() == 1


def test_train_centroid_scores_flag_missing_keys_and_use_training_means():
    train_y = np.array([[1.0, 0.0], [3.0, 0.0], [0.0, 1.0]])
    train_keys = np.array(["a", "a", "b"])
    test_y = np.array([[1.0, 0.0], [0.0, 1.0]])
    scores, missing = train_centroid_scores(train_y, train_keys, np.array(["a", "c"]), test_y)
    assert missing.tolist() == [False, True]
    np.testing.assert_allclose(scores[0], [1.0, 0.0])
    np.testing.assert_allclose(scores[1], [0.0, 0.0])


def _eight_plate_profiles(seed):
    profiles, features = make_synthetic_phase3c_profiles(
        seed=seed, n_treatments=24, replicates_per_treatment=8
    )
    # One replicate per plate, so a held-out-plate split leaves at least two test plates.
    profiles["plate"] = "plate-" + profiles["profile_id"].str.rsplit("-", n=1).str[-1]
    return profiles, features


def test_strict_path_runs_all_methods_under_held_out_plate():
    profiles, features = _eight_plate_profiles(seed=0)
    result = run_phase3c_extended_alignment(
        profiles,
        encoder=LinearSyntheticTextEncoder(seed=0),
        split_type="held_out_plate",
        retrieval_filter="exclude_same_plate_and_well",
        seed=0,
        feature_columns=features,
        bootstrap_samples=200,
    )
    summary = result["summary"]
    assert set(result["methods"]) == set(EXTENDED_METHODS)
    assert set(summary["mode"]) == set(EXTENDED_METHODS)
    assert _point(summary, "train_treatment_centroid_morphology") > _point(summary, "random")
    assert (
        summary["comparison"] == "paired_difference_vs_train_treatment_centroid_morphology"
    ).any()
    niw = result["alignment_fit_metadata"]["frozen_text_embeddings_bayesian_niw_projection"]
    assert niw["selected_lambda"] > 0
    assert 0 < niw["effective_degrees_of_freedom"] <= niw["text_dimension"]
    for mode in ("frozen_text_embeddings_pls_projection", "frozen_text_embeddings_cca_projection"):
        assert result["alignment_fit_metadata"][mode]["n_components"] >= 1


def test_held_out_gene_skips_treatment_centroid_and_reports_it():
    profiles, features = make_synthetic_phase3c_profiles(seed=2, n_treatments=24)
    result = run_phase3c_extended_alignment(
        profiles,
        encoder=LinearSyntheticTextEncoder(seed=2),
        split_type="held_out_gene",
        retrieval_filter="exclude_same_plate_and_well",
        seed=2,
        feature_columns=features,
        bootstrap_samples=10,
        methods=[
            "train_treatment_centroid_morphology",
            "train_query_text_centroid_morphology",
            "frozen_text_embeddings_bayesian_niw_projection",
        ],
    )
    assert "train_treatment_centroid_morphology" not in result["methods"]
    assert "train_query_text_centroid_morphology" not in result["methods"]
    assert any("train_treatment_centroid_morphology was skipped" in w for w in result["warnings"])
    assert "frozen_text_embeddings_bayesian_niw_projection" in result["methods"]
    assert len(result["per_query"]["query_id"].unique()) == result["query_count"]


def test_partially_available_centroid_masks_rather_than_ties():
    profiles, features = make_synthetic_phase3c_profiles(seed=3, n_treatments=24)
    result = run_phase3c_extended_alignment(
        profiles,
        encoder=LinearSyntheticTextEncoder(seed=3),
        split_type="held_out_treatment",
        seed=3,
        feature_columns=features,
        bootstrap_samples=10,
        methods=["train_query_text_centroid_morphology"],
    )
    per_query = result["per_query"]
    centroid = per_query[per_query["mode"] == "train_query_text_centroid_morphology"]
    assert centroid["mode_available"].any()
    assert centroid.loc[~centroid["mode_available"], "average_precision"].isna().all()
    availability = result["mode_query_availability"]["train_query_text_centroid_morphology"]
    assert availability == pytest.approx(centroid["mode_available"].mean())


def test_unknown_method_is_rejected():
    profiles, features = make_synthetic_phase3c_profiles(seed=4, n_treatments=8)
    with pytest.raises(ValueError, match="Unknown Phase 3C methods"):
        run_phase3c_extended_alignment(
            profiles,
            encoder=LinearSyntheticTextEncoder(seed=4),
            feature_columns=features,
            methods=["not_a_method"],
        )


def test_gene_split_requires_gene_column():
    profiles = pd.DataFrame({"treatment": ["a", "b"], "plate": ["p", "q"]})
    with pytest.raises(ValueError, match="Missing split column"):
        make_extended_split(profiles, split_type="held_out_gene")


@pytest.mark.parametrize("split_type", ["held_out_plate", "held_out_treatment"])
def test_historical_modes_match_the_frozen_runner_exactly(split_type):
    profiles, features = _eight_plate_profiles(seed=6)
    kwargs = dict(
        encoder=LinearSyntheticTextEncoder(seed=6),
        split_type=split_type,
        retrieval_filter="exclude_same_plate_and_well",
        seed=6,
        feature_columns=features,
        bootstrap_samples=10,
    )
    frozen = run_phase3c_alignment(profiles, **kwargs)
    extended = run_phase3c_extended_alignment(profiles, **kwargs)
    frozen_scorer = run_phase3c_extended_alignment(profiles, scoring_backend="frozen", **kwargs)
    pd.testing.assert_frame_equal(
        extended["per_query"], frozen_scorer["per_query"], check_exact=False, rtol=1e-12
    )
    columns = list(frozen["per_query"].columns)
    for mode in HISTORICAL_METHODS:
        left = frozen["per_query"][frozen["per_query"]["mode"] == mode][columns]
        right = extended["per_query"][extended["per_query"]["mode"] == mode][columns]
        pd.testing.assert_frame_equal(
            left.reset_index(drop=True), right.reset_index(drop=True), check_exact=False, rtol=1e-12
        )
    for key in ("query_inventory_sha256", "split_checksum", "query_coverage"):
        assert frozen[key] == extended[key]


def test_extended_summary_writes_frozen_outputs_and_extension_manifest(tmp_path):
    profiles, features = _eight_plate_profiles(seed=7)
    result = run_phase3c_extended_alignment(
        profiles,
        encoder=LinearSyntheticTextEncoder(seed=7),
        feature_columns=features,
        seed=7,
        bootstrap_samples=5,
        methods=["train_treatment_centroid_morphology"],
    )
    out = tmp_path / "outputs" / "phase3c_extensions"
    write_phase3c_extended_summary(result, out)
    assert (out / "phase3c_alignment_summary.csv").exists()
    assert (out / "phase3c_public_safe_manifest.json").exists()
    assert (out / "phase3c_extensions_manifest.json").exists()


def test_vectorized_bootstrap_matches_frozen_estimand_and_shrinks_monte_carlo_error():
    from perturb_lm.modeling.phase3c import _bootstrap_mean

    values = np.random.default_rng(0).beta(0.5, 3.0, size=180)
    frozen = _bootstrap_mean(values, np.random.default_rng(1), 2000)
    fast = vectorized_bootstrap_mean(values, np.random.default_rng(1), 200_000)
    assert fast[0] == pytest.approx(frozen[0])
    assert fast[1] == pytest.approx(frozen[1], abs=0.01)
    assert fast[2] == pytest.approx(frozen[2], abs=0.01)
    repeats = [
        vectorized_bootstrap_mean(values, np.random.default_rng(seed), 200_000)[1]
        for seed in (2, 3)
    ]
    assert abs(repeats[0] - repeats[1]) < 0.002
    empty = vectorized_bootstrap_mean(np.array([np.nan]), np.random.default_rng(0), 10)
    assert np.isnan(empty[0])


def test_gradient_boosting_projection_recovers_a_nonlinear_map():
    rng = np.random.default_rng(0)
    x = rng.normal(size=(400, 6))
    latent = np.column_stack([np.sin(2 * x[:, 0]), np.abs(x[:, 1])])
    y = latent @ rng.normal(size=(2, 10)) + 0.05 * rng.normal(size=(400, 10))
    predictions, metadata = gradient_boosting_projection(
        x[:300], y[:300], x[300:], components=4, max_iter=150
    )
    residual = np.mean((predictions - y[300:]) ** 2)
    assert residual < 0.25 * np.var(y[300:])
    assert metadata["components"] == 4 and metadata["early_stopping"] is False


def test_treatment_cluster_bootstrap_runs_and_is_recorded():
    profiles, features = _eight_plate_profiles(seed=8)
    result = run_phase3c_extended_alignment(
        profiles,
        encoder=LinearSyntheticTextEncoder(seed=8),
        feature_columns=features,
        seed=8,
        bootstrap_samples=2000,
        bootstrap_unit="treatment_cluster",
        methods=["train_treatment_centroid_morphology"],
    )
    assert result["computation"]["bootstrap_unit"] == "treatment_cluster"
    point = result["summary"][result["summary"]["comparison"] == "point_estimate"]
    finite = point.dropna(subset=["estimate"])
    assert (finite["ci95_low"] <= finite["estimate"] + 1e-12).all()


def test_group_folds_never_split_a_group():
    from perturb_lm.modeling.phase3c_tuning import _group_folds

    groups = np.repeat([f"plate{i}" for i in range(9)], 5)
    folds = _group_folds(groups, folds=3, seed=0)
    for group in set(groups):
        assert len(set(folds[groups == group])) == 1
    assert set(folds) == {0, 1, 2}


def test_tuning_is_recorded_and_ignores_test_rows():
    profiles, features = _eight_plate_profiles(seed=9)
    grids = {"pls": {"n_components": [1, 4]}, "cca": {"n_components": [1, 2]}}
    kwargs = dict(
        encoder=LinearSyntheticTextEncoder(seed=9),
        feature_columns=features,
        seed=9,
        bootstrap_samples=50,
        retrieval_filter="exclude_same_plate_and_well",
        methods=["frozen_text_embeddings_pls_projection", "frozen_text_embeddings_cca_projection"],
        tune=True,
        tuning_grids=grids,
    )
    result = run_phase3c_extended_alignment(profiles, **kwargs)
    pls = result["alignment_fit_metadata"]["frozen_text_embeddings_pls_projection"]
    assert pls["tuning"]["selected"]["n_components"] in {1, 4}
    assert len(pls["tuning"]["grid"]) == 2
    assert result["tuning"]["enabled"] is True

    # Changing test-partition morphology must not change any tuning decision.
    test_plates = set(
        make_extended_split(profiles, split_type="held_out_plate", seed=9)
        .frame.query("split == 'test'")["plate"]
    )
    shifted = profiles.copy()
    rows = shifted["plate"].isin(test_plates)
    shifted.loc[rows, features] = shifted.loc[rows, features].to_numpy() * -3.0 + 7.0
    again = run_phase3c_extended_alignment(shifted, **kwargs)
    for mode in ("frozen_text_embeddings_pls_projection", "frozen_text_embeddings_cca_projection"):
        before = result["alignment_fit_metadata"][mode]["tuning"]
        after = again["alignment_fit_metadata"][mode]["tuning"]
        assert before == after


def test_graded_metrics_are_reported_with_their_own_coverage():
    profiles, features = _eight_plate_profiles(seed=10)
    result = run_phase3c_extended_alignment(
        profiles,
        encoder=LinearSyntheticTextEncoder(seed=10),
        feature_columns=features,
        seed=10,
        bootstrap_samples=50,
        retrieval_filter="exclude_same_plate_and_well",
        methods=["train_treatment_centroid_morphology"],
        gene_gain=0.5,
    )
    per_query = result["per_query"]
    for column in ("ndcg_at_10", "ndcg", "gene_hit_at_1", "n_relevant_treatments"):
        assert column in per_query
    assert result["graded_query_coverage"] >= result["query_coverage"]
    summary = result["summary"]
    point = summary["comparison"] == "point_estimate"
    ndcg = summary[(summary["metric"] == "ndcg_at_10") & point]
    assert ndcg["n_evaluable_queries"].min() >= result["evaluable_query_count"]


def test_holm_adjustment_matches_textbook_example():
    from perturb_lm.modeling.phase3c_extensions import holm_adjust

    p = np.array([0.01, 0.04, 0.03, np.nan, 0.005])
    adjusted = holm_adjust(p)
    # sorted: 0.005*4=0.02, 0.01*3=0.03, 0.03*2=0.06, 0.04*1=0.04 -> monotone 0.06
    np.testing.assert_allclose(adjusted[[4, 0, 2, 1]], [0.02, 0.03, 0.06, 0.06])
    assert np.isnan(adjusted[3])


def test_bootstrap_p_value_is_small_for_clear_effects_and_large_for_none():
    from perturb_lm.fastpath import api

    rng = np.random.default_rng(0)
    clear = api.bootstrap_interval(
        rng.normal(0.5, 1, 200), n_draws=20_000, seed=1, backend="numpy", return_p_value=True
    )
    null = api.bootstrap_interval(
        rng.normal(0.0, 1, 200), n_draws=20_000, seed=1, backend="numpy", return_p_value=True
    )
    assert clear[3] < 0.001
    assert null[3] > 0.05


def test_paired_rows_carry_p_values_and_holm_columns():
    profiles, features = _eight_plate_profiles(seed=11)
    result = run_phase3c_extended_alignment(
        profiles,
        encoder=LinearSyntheticTextEncoder(seed=11),
        feature_columns=features,
        seed=11,
        bootstrap_samples=200,
        methods=["random", "train_treatment_centroid_morphology"],
    )
    paired = result["summary"][result["summary"]["comparison"] != "point_estimate"]
    assert {"p_value_bootstrap", "p_value_holm"} <= set(paired.columns)
    finite = paired.dropna(subset=["p_value_bootstrap", "p_value_holm"])
    assert (finite["p_value_holm"] >= finite["p_value_bootstrap"] - 1e-12).all()
