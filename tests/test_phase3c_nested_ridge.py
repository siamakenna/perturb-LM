"""Synthetic-only independent regression checks for exploratory grouped tuning."""

import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd
from sklearn.impute import SimpleImputer
from sklearn.linear_model import Ridge
from sklearn.metrics.pairwise import cosine_similarity
from sklearn.preprocessing import StandardScaler

from perturb_lm.modeling import nested_ridge
from perturb_lm.modeling.held_out_gene import build_held_out_gene_split
from perturb_lm.modeling.preprocessing import MorphologyPreprocessor

FEATURES = ("Cells_A", "Cells_B", "Cells_rare")
ALPHAS = (0.1, 1.0, 10.0)


def fixture():
    rows, vectors = [], []
    for plate in range(6):
        for treatment in range(4):
            signal = float(treatment + 1)
            profile_id = f"p{plate}-t{treatment}"
            rows.append({
                "profile_id": profile_id,
                "split": "train",
                "plate": f"p{plate}",
                "well": f"A{plate * 4 + treatment + 1:02d}",
                "batch": "b",
                "treatment": f"t{treatment}",
                "species": "9606",
                "gene": f"g{treatment // 2}",
                "Cells_A": signal + plate * 0.2,
                "Cells_B": np.nan if plate == 0 else signal**2 - plate,
                "Cells_rare": 1.0 if plate == 0 else np.nan,
            })
            vectors.append([signal, signal**2, 1.0])
    frame = pd.DataFrame(rows)
    embeddings = pd.DataFrame(vectors, index=frame["profile_id"])
    return frame, embeddings


def tune(frame, embeddings, **kwargs):
    return nested_ridge.tune_ridge(
        frame, embeddings,
        **{"feature_columns": FEATURES, "split_kind": "held_out_plate",
           "alphas": ALPHAS, "folds": 3, "seed": 9, **kwargs}
    )


def independent_ap(prediction, gallery, labels, query):
    scores = cosine_similarity(prediction[None, :], gallery)[0]
    aggregated = {}
    for label, score, plate, well in zip(
        labels["treatment"], scores, labels["plate"], labels["well"], strict=True
    ):
        if plate != query["plate"] and well != query["well"]:
            aggregated[label] = max(aggregated.get(label, -np.inf), score)
    if query["treatment"] not in aggregated:
        return None
    threshold = aggregated[query["treatment"]]
    return 1 / sum(value >= threshold for value in aggregated.values())


class NestedRidgeTests(unittest.TestCase):
    def setUp(self):
        self.frame, self.x = fixture()

    def test_grouped_fold_predictions_against_independent_reference(self):
        result = tune(self.frame, self.x)
        self.assertEqual(result.status, "completed")
        frame = self.frame.merge(result.assignments, on="profile_id").sort_values("profile_id")
        self.assertTrue(frame.groupby("plate")["inner_fold"].nunique().eq(1).all())
        for row in result.fold_results.itertuples():
            left = frame[frame.inner_fold != row.inner_fold]
            right = frame[frame.inner_fold == row.inner_fold]
            # Independent raw-fold feature selection, imputation and scaling.
            varied = [
                name for name in FEATURES
                if left[name].notna().any() and left[name].var(ddof=0) > 1e-12
            ]
            imputer = SimpleImputer(strategy="median").fit(left[varied])
            a = imputer.transform(left[varied])
            scaler = StandardScaler().fit(a)
            train = scaler.transform(a)
            gallery = scaler.transform(imputer.transform(right[varied]))
            model = Ridge(alpha=row.alpha).fit(self.x.loc[left.profile_id], train)
            prediction = model.predict(self.x.loc[right.profile_id])
            values = [
                independent_ap(vector, gallery, right, query)
                for vector, (_, query) in zip(prediction, right.iterrows(), strict=True)
            ]
            values = [v for v in values if v is not None]
            self.assertEqual(row.n_evaluable, len(values))
            self.assertAlmostEqual(row.ap_sum, sum(values))
            self.assertEqual(row.n_features, len(varied))
        self.assertEqual(result.preprocessor.fit_metadata_["fit_split"], "outer_train")
        self.assertEqual(result.preprocessor.fit_metadata_["n_fit_rows"], len(frame))

    def test_validation_mutations_cannot_change_target_fold_fit(self):
        def capture(frame):
            records = []
            models = []
            original = MorphologyPreprocessor.fit
            original_ridge = Ridge.fit

            def fit(processor, raw, *args, **kwargs):
                value = original(processor, raw, *args, **kwargs)
                records.append((
                    tuple(raw["profile_id"]),
                    tuple(processor.feature_columns_),
                    processor.imputer_.statistics_.copy(),
                    processor.scaler_.mean_.copy(),
                    processor.scaler_.scale_.copy(),
                ))
                return value

            def fit_model(model, x, y, *args, **kwargs):
                value = original_ridge(model, x, y, *args, **kwargs)
                models.append((model.alpha, x.copy(), y.copy(), model.coef_.copy()))
                return value

            with (
                patch.object(MorphologyPreprocessor, "fit", fit),
                patch.object(Ridge, "fit", fit_model),
            ):
                result = tune(frame, self.x)
            return result, records, models

        baseline, first, first_models = capture(self.frame)
        target_ids = baseline.assignments.loc[
            baseline.assignments.inner_fold == 0, "profile_id"
        ]
        changed = self.frame.copy()
        mask = changed.profile_id.isin(target_ids)
        changed.loc[mask, "Cells_B"] = 1000000.0
        changed.loc[mask, "Cells_rare"] = np.arange(mask.sum()) * 10000.0
        changed.loc[mask, "Cells_A"] = np.nan
        second, records, second_models = capture(changed)
        self.assertEqual(first[0][:2], records[0][:2])
        self.assertTrue(set(target_ids).isdisjoint(first[0][0]))
        for before, after in zip(first[0][2:], records[0][2:], strict=True):
            np.testing.assert_array_equal(before, after)
        for before, after in zip(
            first_models[:len(ALPHAS)], second_models[:len(ALPHAS)], strict=True
        ):
            self.assertEqual(before[0], after[0])
            for a, b in zip(before[1:], after[1:], strict=True):
                np.testing.assert_array_equal(a, b)
        # Mutation may legitimately change model selection because these rows are
        # validation rows for fold 0 and training rows for other folds.
        pd.testing.assert_frame_equal(baseline.assignments, second.assignments)

    def test_input_data_not_mutated(self):
        raw_before = self.frame.copy(deep=True)
        x_before = self.x.copy(deep=True)
        tune(self.frame, self.x)
        pd.testing.assert_frame_equal(self.frame, raw_before)
        pd.testing.assert_frame_equal(self.x, x_before)

    def test_outer_test_rows_rejected(self):
        invalid = self.frame.copy()
        invalid.loc[0, "split"] = "test"
        with self.assertRaisesRegex(ValueError, "outer-training"):
            tune(invalid, self.x)

    def test_outer_test_embeddings_rejected(self):
        x = self.x.copy()
        x.loc["external-profile"] = [1, 2, 3]
        with self.assertRaisesRegex(ValueError, "exactly"):
            tune(self.frame, x)

    def test_row_permutation_and_embedding_alignment(self):
        result = tune(self.frame, self.x)
        shuffled = tune(
            self.frame.sample(frac=1, random_state=4),
            self.x.sample(frac=1, random_state=5),
        )
        self.assertEqual(result.best_alpha, shuffled.best_alpha)
        pd.testing.assert_frame_equal(result.assignments, shuffled.assignments)
        pd.testing.assert_frame_equal(result.summary, shuffled.summary)
        np.testing.assert_array_equal(result.model.coef_, shuffled.model.coef_)

    def test_treatment_and_gene_grouping(self):
        for kind, count, keys in [
            ("held_out_treatment", 2, ["treatment"]),
            ("held_out_gene", 2, ["species", "gene"]),
        ]:
            with self.subTest(kind=kind):
                result = tune(self.frame, self.x, split_kind=kind, folds=count)
                joined = self.frame.merge(result.assignments, on="profile_id")
                self.assertTrue(joined.groupby(keys)["inner_fold"].nunique().eq(1).all())
                self.assertEqual(result.status, "completed")

    def test_package02_outer_assignment_and_test_mutation(self):
        annotations = pd.DataFrame(
            {
                "treatment": [f"t{i}" for i in range(4)],
                "status": ["resolved"] * 4,
                "species_taxid": ["9606"] * 4,
                "gene_id": [f"SYN-GENE-{i}" for i in range(4)],
            }
        )
        split = build_held_out_gene_split(
            self.frame,
            annotations,
            annotation_release="synthetic-v1",
            gene_namespace="synthetic",
            seed=3,
        )
        membership = split.assignments
        train = membership[membership["split"] == "train"]
        test_ids = set(membership.loc[membership["split"] == "test", "profile_id"])

        def select(raw, vectors):
            joined = raw.drop(columns=["species", "gene", "split"]).merge(
                train[["profile_id", "species", "gene", "split"]],
                on="profile_id",
                how="inner",
                validate="one_to_one",
            )
            return tune(
                joined,
                vectors.loc[joined["profile_id"]],
                split_kind="held_out_gene",
                folds=2,
            )

        baseline = select(self.frame, self.x)
        changed = self.frame.copy()
        changed.loc[changed["profile_id"].isin(test_ids), "Cells_A"] = 1e9
        changed_embeddings = self.x.copy()
        changed_embeddings.loc[list(test_ids)] = 1e9
        revised = select(changed, changed_embeddings)
        self.assertEqual(baseline.status, "completed")
        self.assertEqual(baseline.best_alpha, revised.best_alpha)
        self.assertTrue(test_ids.isdisjoint(baseline.assignments["profile_id"]))
        pd.testing.assert_frame_equal(baseline.summary, revised.summary)
        np.testing.assert_array_equal(baseline.model.coef_, revised.model.coef_)

    def test_gene_group_must_be_canonical_and_unambiguous(self):
        bad = self.frame.copy()
        bad.loc[0, "gene"] = "OTHER"
        with self.assertRaisesRegex(ValueError, "canonical gene"):
            tune(bad, self.x, split_kind="held_out_gene", folds=2)
        bad.loc[0, "gene"] = "other"
        with self.assertRaisesRegex(ValueError, "multiple canonical"):
            tune(bad, self.x, split_kind="held_out_gene", folds=2)

    def test_physical_well_cannot_cross_groups(self):
        bad = self.frame.copy()
        bad.loc[1, "well"] = bad.loc[0, "well"]
        with self.assertRaisesRegex(ValueError, "physical well"):
            tune(bad, self.x, split_kind="held_out_treatment", folds=2)

    def test_missing_and_ambiguous_metadata(self):
        for column, value in [("treatment", "ＮＵＬＬ"), ("plate", ""), ("well", None)]:
            with self.subTest(column=column):
                bad = self.frame.copy()
                bad.loc[0, column] = value
                with self.assertRaisesRegex(ValueError, "metadata"):
                    tune(bad, self.x)
        bad = self.frame.copy()
        bad.loc[0, "plate"] = "P0"
        with self.assertRaisesRegex(ValueError, "aliases"):
            tune(bad, self.x)

    def test_invalid_grid_groups_and_feature_schema(self):
        for options in [
            {"alphas": (0,)}, {"alphas": (np.nan,)}, {"alphas": (1, 1)},
            {"alphas": (True,)}, {"folds": 7}, {"folds": True}, {"seed": -1},
            {"feature_columns": ("treatment",)}, {"feature_columns": ("Cells_A", "Cells_A")},
        ]:
            with self.subTest(options=options), self.assertRaises(ValueError):
                tune(self.frame, self.x, **options)

    def test_embedding_validation(self):
        for bad in [self.x.iloc[:-1], self.x.assign(nonfinite=np.inf),
                    self.x.assign(nonreal=1j), self.x.assign(nonnumeric="x")]:
            with self.subTest(shape=bad.shape), self.assertRaises(ValueError):
                tune(self.frame, bad)

    def test_no_eligible_queries_does_not_select_or_refit(self):
        # One held-out plate per fold makes strict same-plate exclusion remove
        # every candidate. Unavailable is not a zero score.
        result = tune(self.frame, self.x, folds=6)
        self.assertEqual(result.status, "unavailable")
        self.assertIsNone(result.best_alpha)
        self.assertIsNone(result.model)
        self.assertIsNone(result.preprocessor)
        self.assertTrue(result.summary["map"].isna().all())
        self.assertTrue(result.summary["n_nonevaluable"].eq(len(self.frame)).all())

    def test_tie_break_and_query_weighted_pooling(self):
        x = self.x * 0.0
        result = tune(self.frame, x, alphas=(10.0, 0.1))
        self.assertEqual(result.best_alpha, 10.0)
        for row in result.summary.itertuples():
            subset = result.fold_results[result.fold_results.grid_index == row.grid_index]
            self.assertAlmostEqual(row.map, subset.ap_sum.sum() / subset.n_evaluable.sum())
            self.assertEqual(row.n_queries, len(self.frame))


if __name__ == "__main__":
    unittest.main()
