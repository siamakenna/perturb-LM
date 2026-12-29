"""Synthetic contracts for the separate held-out-gene split builder."""

from __future__ import annotations

import unittest

import pandas as pd

from perturb_lm.modeling.held_out_gene import build_held_out_gene_split

COLUMNS = ["treatment", "status", "species_taxid", "gene_id"]
OPTIONS = {"annotation_release": "synthetic-release-v1", "gene_namespace": "SYNTHETIC"}


def fixture() -> tuple[pd.DataFrame, pd.DataFrame]:
    profiles = []
    annotations = []
    for gene in range(4):
        for treatment in range(2):
            label = f"treatment-{gene}-{treatment}"
            # Different gene strings for sibling perturbations; only the
            # verified mapping supplies a common canonical identity.
            annotations.append([label, "resolved", "9606", f"SYN-GENE-{gene}"])
            for replicate in range(2):
                profiles.append({
                    "profile_id": f"profile-{gene}-{treatment}-{replicate}",
                    "treatment": label,
                    "Metadata_gene": f"alias-{gene}-{treatment}",
                    "batch": "batch-one",
                    "plate": f"plate-{replicate}",
                    "well": f"A{gene * 2 + treatment + 1:02d}",
                    "Cells_x": float(gene + replicate),
                })
    return pd.DataFrame(profiles), pd.DataFrame(annotations, columns=COLUMNS)


def build(profiles, annotations, **options):
    return build_held_out_gene_split(
        profiles, annotations, **(OPTIONS | options)
    )


class HeldOutGeneTests(unittest.TestCase):
    def assert_disjoint(self, result):
        frame = result.assignments
        train = frame[frame["split"] == "train"]
        test = frame[frame["split"] == "test"]
        self.assertFalse(train.empty)
        self.assertFalse(test.empty)
        for columns in [
            ["species", "gene"], ["treatment"], ["profile_id"], ["batch", "plate", "well"]
        ]:
            train_keys = set(train[columns].itertuples(index=False, name=None))
            test_keys = set(test[columns].itertuples(index=False, name=None))
            self.assertTrue(train_keys.isdisjoint(test_keys), columns)

    def test_sibling_treatments_and_aliases_move_together(self):
        profiles, annotations = fixture()
        result = build(profiles, annotations)
        self.assertEqual(result.status, "completed")
        self.assert_disjoint(result)
        self.assertEqual(result.summary["n_train_genes"], 3)
        self.assertEqual(result.summary["n_test_genes"], 1)
        self.assertEqual(result.summary["n_train_profiles"], 12)
        self.assertEqual(result.summary["n_test_profiles"], 4)
        self.assertEqual(result.summary["n_test_treatments"], 2)
        self.assertEqual(result.summary["n_excluded_profiles"], 0)
        self.assertTrue((result.assignments.groupby(["species", "gene"])["split"].nunique() == 1)
                        .all())

    def test_canonical_id_case_and_redundant_rows_are_conservative(self):
        profiles, annotations = fixture()
        annotations.loc[1, "gene_id"] = " syn-gene-0 "
        repeated = pd.concat([annotations, annotations.iloc[[1]]], ignore_index=True)
        result = build(profiles, repeated)
        self.assert_disjoint(result)
        self.assertEqual(result.summary["n_eligible_genes"], 4)
        self.assertEqual(result.summary["n_excluded_profiles"], 0)

    def test_resolved_multi_target_excludes_whole_treatment(self):
        profiles, annotations = fixture()
        extra = pd.DataFrame([["treatment-0-0", "resolved", "9606", "SYN-GENE-3"]],
                             columns=COLUMNS)
        result = build(profiles, pd.concat([annotations, extra], ignore_index=True))
        excluded = result.assignments.query("treatment == 'treatment-0-0'")
        self.assertEqual(set(excluded["split"]), {"excluded"})
        self.assertEqual(set(excluded["exclusion_reason"]), {"multi_target"})
        self.assertEqual(result.summary["excluded_by_reason"], {"multi_target": 2})
        self.assert_disjoint(result)

    def test_exclusion_categories_and_accounting(self):
        profiles, annotations = fixture()
        annotations = annotations.iloc[1:].copy()  # treatment 0-0: absent mapping
        annotations.loc[annotations["treatment"] == "treatment-0-1",
                        ["status", "species_taxid", "gene_id"]] = ["unresolved", "", ""]
        annotations.loc[annotations["treatment"] == "treatment-1-0",
                        ["status", "species_taxid", "gene_id"]] = ["multi_target", "", ""]
        annotations.loc[annotations["treatment"] == "treatment-1-1",
                        ["status", "species_taxid", "gene_id"]] = ["non_targeting_control", "", ""]
        extra = pd.DataFrame([["treatment-2-0", "unresolved", "", ""]], columns=COLUMNS)
        annotations = pd.concat([annotations, extra], ignore_index=True)
        missing = profiles.iloc[[0]].assign(profile_id="unlabeled", treatment=pd.NA)
        profiles = pd.concat([profiles, missing], ignore_index=True)
        result = build(profiles, annotations, seed=3)
        self.assert_disjoint(result)
        expected = {
            "missing_annotation": 2, "unresolved_annotation": 2, "multi_target": 2,
            "non_targeting_control": 2, "conflicting_annotation": 2, "missing_treatment_label": 1,
        }
        self.assertEqual(result.summary["excluded_by_reason"], expected)
        self.assertEqual(result.summary["qc_profile_count"], 17)
        self.assertEqual(result.summary["labeled_profile_count"], 16)
        self.assertEqual(result.summary["excluded_unlabeled_profile_count"], 1)
        self.assertEqual(result.summary["n_eligible_profiles"], 6)
        self.assertEqual(result.summary["n_excluded_profiles"], 11)
        self.assertEqual(result.summary["n_eligible_genes"], 2)
        self.assertEqual(
            result.summary["n_train_profiles"] + result.summary["n_test_profiles"], 6
        )

    def test_raw_gene_name_cannot_replace_verified_mapping(self):
        profiles, annotations = fixture()
        empty = annotations.iloc[:0]
        result = build(profiles, empty)
        self.assertEqual(result.status, "unavailable")
        self.assertEqual(result.summary["excluded_by_reason"], {"missing_annotation": 16})
        self.assertTrue(result.assignments["gene"].eq("").all())
        self.assertEqual(result.summary["n_train_profiles"], 0)

    def test_gene_identity_is_species_scoped(self):
        profiles, annotations = fixture()
        mask = annotations["treatment"].str.startswith("treatment-1-")
        annotations.loc[mask, "gene_id"] = "SYN-GENE-0"
        annotations.loc[mask, "species_taxid"] = "10090"
        result = build(profiles, annotations)
        self.assertEqual(result.summary["n_eligible_genes"], 4)
        self.assert_disjoint(result)

    def test_reproducible_under_reordering_and_feature_changes(self):
        profiles, annotations = fixture()
        before = build(profiles, annotations, seed=7)
        modified = profiles.sample(frac=1, random_state=18).assign(
            Cells_x=-1e20, Metadata_gene="untrusted-raw-gene"
        )
        after = build(modified, annotations.sample(frac=1, random_state=9), seed=7)
        pd.testing.assert_frame_equal(before.assignments, after.assignments)
        self.assertEqual(before.summary, after.summary)

    def test_hash_binds_membership_and_annotation_provenance(self):
        profiles, annotations = fixture()
        before = build(profiles, annotations)
        after = build(profiles, annotations, annotation_release="synthetic-release-v2")
        self.assertNotEqual(before.summary["annotation_sha256"],
                            after.summary["annotation_sha256"])
        self.assertEqual(before.summary["membership_sha256"], after.summary["membership_sha256"])
        changed = profiles.copy()
        changed.loc[0, "profile_id"] = "new-profile"
        other = build(changed, annotations)
        self.assertNotEqual(before.summary["membership_sha256"], other.summary["membership_sha256"])

    def test_unused_annotation_records_are_counted_and_bound(self):
        profiles, annotations = fixture()
        before = build(profiles, annotations)
        extra = pd.DataFrame([["unused-t", "resolved", "9606", "GENE-EXTRA"]], columns=COLUMNS)
        after = build(profiles, pd.concat([annotations, extra], ignore_index=True))
        self.assertEqual(after.summary["n_unused_annotation_treatments"], 1)
        self.assertNotEqual(before.summary["annotation_sha256"],
                            after.summary["annotation_sha256"])
        self.assertEqual(before.summary["membership_sha256"], after.summary["membership_sha256"])

    def test_all_seeds_respect_holdout_and_nonempty_partitions(self):
        profiles, annotations = fixture()
        test_groups = set()
        for seed in range(20):
            with self.subTest(seed=seed):
                result = build(profiles, annotations, seed=seed)
                self.assert_disjoint(result)
                self.assertEqual(result.summary["n_test_genes"], 1)
                test_groups.update(result.assignments.query("split == 'test'")["gene"])
        self.assertEqual(len(test_groups), 4)

    def test_insufficient_genes_explicitly_unavailable(self):
        profiles, annotations = fixture()
        annotations["gene_id"] = "only-gene"
        result = build(profiles, annotations)
        self.assertEqual(result.status, "unavailable")
        self.assertEqual(result.summary["unavailable_reason"], "insufficient_eligible_genes")
        self.assertEqual(result.summary["n_unavailable_profiles"], 16)
        self.assertEqual(result.summary["n_excluded_profiles"], 0)
        self.assertEqual(set(result.assignments["split"]), {"unavailable"})

    def test_empty_population_explicitly_unavailable(self):
        profiles, annotations = fixture()
        result = build(profiles.iloc[:0], annotations)
        self.assertEqual(result.status, "unavailable")
        self.assertEqual(result.summary["qc_profile_count"], 0)
        self.assertEqual(result.summary["n_unavailable_profiles"], 0)
        self.assertTrue(result.assignments.empty)

    def test_invalid_profile_identity_and_missing_layout_fail_closed(self):
        profiles, annotations = fixture()
        duplicate = profiles.copy()
        duplicate.loc[1, "profile_id"] = " " + duplicate.loc[0, "profile_id"] + " "
        with self.assertRaisesRegex(ValueError, "Profile IDs"):
            build(duplicate, annotations)
        for field in ("batch", "plate", "well"):
            with self.subTest(field=field):
                changed = profiles.copy()
                changed.loc[0, field] = pd.NA
                with self.assertRaisesRegex(ValueError, "complete batch"):
                    build(changed, annotations)
        for field in ("batch", "plate", "well"):
            with self.subTest(field=field):
                changed = profiles.copy()
                changed.loc[0, field] = "ＮＵＬＬ"
                with self.assertRaisesRegex(ValueError, "complete batch"):
                    build(changed, annotations)
        missing = profiles.copy()
        missing.loc[0, "profile_id"] = None
        with self.assertRaisesRegex(ValueError, "Profile IDs"):
            build(missing, annotations)

    def test_physical_well_alias_collision_rejected_independent_of_seed(self):
        profiles, annotations = fixture()
        profiles.loc[4, ["batch", "plate", "well"]] = [" BATCH-ONE ", "PLATE-0", "a1"]
        for seed in (0, 1, 4):
            with self.subTest(seed=seed), self.assertRaisesRegex(ValueError, "physical well"):
                build(profiles, annotations, seed=seed)

    def test_replicate_sites_in_same_physical_well_remain_together(self):
        profiles, annotations = fixture()
        profiles.loc[1, ["plate", "well"]] = ["PLATE-0", "a1"]
        result = build(profiles, annotations)
        self.assert_disjoint(result)
        self.assertEqual(result.assignments.iloc[:2]["split"].nunique(), 1)

    def test_invalid_annotations_fail_closed(self):
        profiles, annotations = fixture()
        for field, bad in [
            ("gene_id", "A;B"), ("gene_id", "A B"), ("gene_id", ""),
            ("species_taxid", "0"), ("species_taxid", "9606.0"),
            ("status", "guess"), ("status", "unresolved"),
        ]:
            with self.subTest(field=field, bad=bad):
                changed = annotations.copy()
                changed.loc[0, field] = bad
                with self.assertRaises(ValueError):
                    build(profiles, changed)
        with self.assertRaisesRegex(ValueError, "missing columns"):
            build(profiles, annotations.drop(columns="gene_id"))

    def test_invalid_seed_missing_provenance_and_multiple_datasets_fail(self):
        profiles, annotations = fixture()
        for seed in (-1, 0.5, True, "1"):
            with self.subTest(seed=seed), self.assertRaisesRegex(ValueError, "seed"):
                build(profiles, annotations, seed=seed)
        for field in ("gene_namespace", "annotation_release"):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, field):
                build(profiles, annotations, **{field: ""})
        with self.assertRaisesRegex(ValueError, "single Phase 3C dataset"):
            build(profiles.assign(dataset=["D1", "D2"] * 8), annotations)

    def test_input_frames_are_not_mutated(self):
        profiles, annotations = fixture()
        original_profiles = profiles.copy(deep=True)
        original_annotations = annotations.copy(deep=True)
        build(profiles, annotations)
        pd.testing.assert_frame_equal(profiles, original_profiles)
        pd.testing.assert_frame_equal(annotations, original_annotations)


if __name__ == "__main__":
    unittest.main()
