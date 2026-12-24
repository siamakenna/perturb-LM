"""Synthetic tests for independent, train-only morphology references."""

from __future__ import annotations

import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

from perturb_lm.modeling import centroid_references as extension
from perturb_lm.modeling.phase3c import (
    PHASE3C_METHODS,
    LinearSyntheticTextEncoder,
    make_phase3c_split,
    run_phase3c_alignment,
)

FEATURES = ["Cells_x", "Cells_y"]


def fixture() -> pd.DataFrame:
    """Eight plates; two held-out plates with different wells and known positives."""

    rows = []
    for plate in range(8):
        for offset, (label, gene, center) in enumerate([
            ("treatment-alpha", "GENE-A", (4.0, 0.0)),
            ("treatment-beta", "GENE-B", (0.0, 4.0)),
            ("treatment-gamma", "GENE-C", (-4.0, -4.0)),
        ]):
            rows.append({
                "profile_id": f"synthetic-{plate}-{offset}",
                "plate": f"plate-{plate}",
                "well": f"{chr(65 + plate)}{offset + 1:02d}",
                "batch": "synthetic-batch",
                "treatment": label,
                "Metadata_gene": gene,
                "Metadata_pert_type": "crispr",
                FEATURES[0]: center[0] + plate / 100,
                FEATURES[1]: center[1] - plate / 100,
            })
    return pd.DataFrame(rows)


def held_out_plates(profiles: pd.DataFrame) -> set[str]:
    split = make_phase3c_split(profiles, split_type="held_out_plate", seed=0)
    return set(split.frame.loc[split.frame["split"] == "test", "plate"])


class CentroidUnitTests(unittest.TestCase):
    def test_exact_keys_profile_weighted_means_and_cosine(self):
        result = extension.centroid_scores(
            ["A", "A", "B", "a"],
            np.array([[2., 0.], [0., 2.], [0., 3.], [-1., 0.]]),
            ["A", "B", "a", "unseen"],
            np.array([[1., 0.], [0., 1.], [-1., 0.]]),
        )
        root = 1 / np.sqrt(2)
        np.testing.assert_allclose(
            result.scores[:3], [[root, root, -root], [0, 1, 0], [-1, 0, 1]]
        )
        self.assertTrue(np.isnan(result.scores[3]).all())
        self.assertEqual(result.availability_reason, (
            "available", "available", "available", "missing_training_key"
        ))
        np.testing.assert_array_equal(result.n_train_profiles, [2, 1, 1, 0])

    def test_zero_norm_center_is_not_a_ranking(self):
        result = extension.centroid_scores(
            ["A", "A"], np.array([[1., 0.], [-1., 0.]]),
            ["A"], np.array([[1., 0.]]),
        )
        self.assertEqual(result.availability_reason, ("zero_norm_training_centroid",))
        self.assertTrue(np.isnan(result.scores).all())
        self.assertEqual(result.n_train_profiles.tolist(), [2])

    def test_cosine_is_stable_for_extreme_finite_vectors(self):
        # A direct sum of the A rows overflows; ordinary squared norms
        # overflow for the large candidates and underflow for the tiny ones.
        result = extension.centroid_scores(
            ["A", "A", "B", "small"],
            np.array([[1e308, 0.], [1e308, 0.], [0., 1e200], [1e-20, 0.]]),
            ["A", "B", "small"],
            np.array([[1e200, 0.], [0., 1e-300], [-1e200, 0.], [0., 0.]]),
        )
        np.testing.assert_allclose(result.scores[:2], [[1., 0., -1., 0.], [0., 1., 0., 0.]])
        self.assertTrue(np.isnan(result.scores[2]).all())
        self.assertEqual(result.availability_reason, (
            "available", "available", "zero_norm_training_centroid"
        ))

    def test_invalid_inputs_are_rejected(self):
        train = np.ones((2, 2))
        candidate = np.ones((1, 2))
        cases = [
            (["A"], train, ["A"], candidate),
            (["A", "B"], train, ["A"], np.ones((1, 3))),
            (["A", "B"], np.full((2, 2), np.inf), ["A"], candidate),
            (["A", "B"], train, ["A"], np.full((1, 2), np.nan)),
            (["A", ""], train, ["A"], candidate),
            (["A", "B"], train, [""], candidate),
        ]
        for args in cases:
            with self.subTest(args=args), self.assertRaises(ValueError):
                extension.centroid_scores(*args)


class CentroidIntegrationTests(unittest.TestCase):
    def test_historical_tfidf_parity_and_frozen_registry(self):
        profiles = fixture()
        result = extension.run_phase3c_centroid_references(profiles)
        frozen = run_phase3c_alignment(
            profiles, encoder=LinearSyntheticTextEncoder(seed=0),
            split_type="held_out_plate", retrieval_filter="exclude_same_plate_and_well",
            seed=0, bootstrap_samples=5,
        )
        original = frozen["per_query"].query("mode == 'identifier_stripped_tfidf'")
        actual = result["per_query"].query("mode == 'identifier_stripped_tfidf'")
        pd.testing.assert_frame_equal(
            actual[original.columns].reset_index(drop=True),
            original.reset_index(drop=True),
        )
        self.assertEqual(result["query_inventory_sha256"], frozen["query_inventory_sha256"])
        self.assertEqual(result["split_checksum"], frozen["split_checksum"])
        self.assertEqual(result["preprocessing_fit_scope"], "train")
        self.assertEqual(len(PHASE3C_METHODS), 5)
        self.assertNotIn(extension.TREATMENT_REFERENCE, PHASE3C_METHODS)
        self.assertNotIn(extension.TEXT_REFERENCE, PHASE3C_METHODS)
        self.assertEqual(set(result["summary"]["n_scored_queries"]), {6})

    def test_unseen_treatment_can_have_seen_exact_text(self):
        profiles = fixture()
        held = profiles["plate"].isin(held_out_plates(profiles))
        profiles.loc[held & profiles["treatment"].eq("treatment-alpha"), "treatment"] = (
            "unseen-treatment"
        )
        result = extension.run_phase3c_centroid_references(profiles)
        rows = result["summary"].set_index("mode")
        oracle = rows.loc[extension.TREATMENT_REFERENCE]
        text = rows.loc[extension.TEXT_REFERENCE]
        self.assertEqual(oracle["n_evaluable_queries"], 6)
        self.assertEqual(oracle["n_available_queries"], 4)
        self.assertEqual(oracle["n_scored_queries"], 4)
        self.assertEqual(oracle["n_common_scored_queries_vs_tfidf"], 4)
        self.assertEqual(text["n_scored_queries"], 6)
        per_query = result["per_query"]
        missing = per_query[
            per_query["mode"].eq(extension.TREATMENT_REFERENCE) & ~per_query["available"]
        ]
        self.assertEqual(set(missing["n_positives"]), {1})
        self.assertTrue(missing["average_precision"].isna().all())
        self.assertTrue(missing["hit_at_1"].isna().all())
        self.assertTrue(missing["same_treatment_at_1"].isna().all())
        self.assertEqual(set(missing["availability_reason"]), {"missing_training_key"})
        eligible = per_query[
            per_query["mode"].eq(extension.TREATMENT_REFERENCE) & per_query["scored"]
        ]
        lexical = per_query[per_query["mode"].eq(extension.TFIDF_REFERENCE)]
        paired = eligible.merge(lexical, on="query_id", suffixes=("", "_tfidf"))
        self.assertAlmostEqual(
            oracle["paired_map_delta_vs_tfidf"],
            (paired["average_precision"] - paired["average_precision_tfidf"]).mean(),
        )

    def test_exact_text_pools_profiles_across_different_treatments(self):
        profiles = fixture()
        profiles.loc[profiles["treatment"].eq("treatment-gamma"), "Metadata_gene"] = "GENE-B"
        result = extension.run_phase3c_centroid_references(profiles)
        per_query = result["per_query"]
        oracle = per_query[per_query["mode"].eq(extension.TREATMENT_REFERENCE)]
        text = per_query[per_query["mode"].eq(extension.TEXT_REFERENCE)]
        self.assertEqual(set(oracle["n_train_profiles"]), {6})
        self.assertEqual(sorted(text["n_train_profiles"].tolist()), [6, 6, 12, 12, 12, 12])
        self.assertTrue(text["available"].all())

    def test_all_unseen_modes_retained_with_nan_metrics(self):
        profiles = fixture()
        held = profiles["plate"].isin(held_out_plates(profiles))
        profiles.loc[held, "treatment"] = "unseen-" + profiles.loc[held, "treatment"]
        profiles.loc[held, "Metadata_gene"] = "new-" + profiles.loc[held, "Metadata_gene"]
        result = extension.run_phase3c_centroid_references(profiles)
        rows = result["summary"].set_index("mode")
        for mode in (extension.TREATMENT_REFERENCE, extension.TEXT_REFERENCE):
            self.assertEqual(rows.loc[mode, "n_evaluable_queries"], 6)
            self.assertEqual(rows.loc[mode, "n_available_queries"], 0)
            self.assertEqual(rows.loc[mode, "n_scored_queries"], 0)
            self.assertTrue(np.isnan(rows.loc[mode, "average_precision"]))
            self.assertTrue(np.isnan(rows.loc[mode, "paired_map_delta_vs_tfidf"]))

    def test_availability_is_distinct_from_no_eligible_positives(self):
        profiles = fixture()
        profiles["well"] = "A01"
        result = extension.run_phase3c_centroid_references(profiles)
        summary = result["summary"]
        self.assertEqual(set(summary["n_available_queries"]), {6})
        self.assertEqual(set(summary["n_evaluable_queries"]), {0})
        self.assertEqual(set(summary["n_scored_queries"]), {0})
        self.assertTrue(summary["average_precision"].isna().all())

    def test_test_features_do_not_change_training_fit_or_keys(self):
        profiles = fixture()
        changed = profiles.copy()
        held = changed["plate"].isin(held_out_plates(changed))
        changed.loc[held, FEATURES] *= 1000
        with patch.object(extension, "centroid_scores", wraps=extension.centroid_scores) as spy:
            extension.run_phase3c_centroid_references(profiles)
            first = [call.args for call in spy.call_args_list]
            spy.reset_mock()
            extension.run_phase3c_centroid_references(changed)
            second = [call.args for call in spy.call_args_list]
        for before, after in zip(first, second, strict=True):
            self.assertEqual(before[0], after[0])
            np.testing.assert_array_equal(before[1], after[1])
            self.assertEqual(before[2], after[2])
            self.assertFalse(np.array_equal(before[3], after[3]))

    def test_conflicting_metadata_and_prohibited_identifiers_fail_closed(self):
        profiles = fixture()
        profiles.loc[0, "Metadata_gene"] = "conflict"
        with self.assertRaisesRegex(ValueError, "Conflicting permitted"):
            extension.run_phase3c_centroid_references(profiles)
        profiles = fixture()
        profiles["Metadata_gene"] = profiles["treatment"]
        with self.assertRaisesRegex(ValueError, "prohibited"):
            extension.run_phase3c_centroid_references(profiles)

    def test_missing_labels_excluded_before_split(self):
        original = fixture()
        extra = original.iloc[[0]].assign(
            treatment="", profile_id="excluded-profile", plate="extra-plate"
        )
        result = extension.run_phase3c_centroid_references(pd.concat([original, extra]))
        baseline = extension.run_phase3c_centroid_references(original)
        self.assertEqual(result["excluded_unlabeled_profile_count"], 1)
        self.assertEqual(result["labeled_profile_count"], 24)
        self.assertEqual(result["query_inventory_sha256"], baseline["query_inventory_sha256"])
        pd.testing.assert_frame_equal(result["per_query"], baseline["per_query"])

    def test_malformed_metadata_features_and_filter_rejected(self):
        profiles = fixture()
        for field in ("profile_id", "plate", "well", "batch"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                extension.run_phase3c_centroid_references(profiles.drop(columns=field))
        duplicates = profiles.assign(profile_id="duplicate")
        with self.assertRaisesRegex(ValueError, "unique"):
            extension.run_phase3c_centroid_references(duplicates)
        with self.assertRaisesRegex(ValueError, "morphology"):
            extension.run_phase3c_centroid_references(
                profiles, feature_columns=["Metadata_gene"]
            )
        with self.assertRaisesRegex(ValueError, "Unsupported"):
            extension.run_phase3c_centroid_references(profiles, retrieval_filter="invalid")

    def test_unavailable_split_and_determinism(self):
        profiles = fixture()
        result = extension.run_phase3c_centroid_references(profiles.assign(plate="only"))
        self.assertEqual(result["status"], "unavailable")
        self.assertNotIn("summary", result)
        first = extension.run_phase3c_centroid_references(profiles, seed=3)
        second = extension.run_phase3c_centroid_references(profiles, seed=3)
        pd.testing.assert_frame_equal(first["per_query"], second["per_query"])
        pd.testing.assert_frame_equal(first["summary"], second["summary"])


if __name__ == "__main__":
    unittest.main()
