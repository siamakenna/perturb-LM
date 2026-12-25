"""Synthetic tests, with no dependency on external assets."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import census
import numpy as np
import pandas as pd
from census import FIELDS, ap, render, support_mask


class AuditTests(unittest.TestCase):
    def test_tied(self):
        self.assertEqual(
            ap(
                np.array([0.2, 0.2, 0.1]),
                np.array([1, 0, 0], bool),
                np.ones(3, bool),
                True,
            ),
            0.5,
        )

    def test_excluded(self):
        self.assertEqual(
            ap(
                np.array([0.2, 0.9, 0.1]),
                np.array([1, 0, 0], bool),
                np.array([1, 0, 1], bool),
                True,
            ),
            1.0,
        )

    def test_missing(self):
        with self.assertRaisesRegex(ValueError, "finite"):
            ap(np.array([np.nan]), np.array([True]), np.array([True]), True)

    def test_integer_relevance_is_a_binary_indicator(self):
        # Integer indexing selects the scores at positions 0, 1, 0 instead of
        # selecting the sole positive. The highest score must have AP 1.
        scores = np.array([0.3, 0.7, 0.2])
        all_valid = np.ones(3, dtype=bool)
        self.assertEqual(ap(scores, np.array([0, 1, 0]), all_valid, True), 1.0)
        for wrong in ([0, 0, 0], [1, 1, 0], [0, 2, -1]):
            with self.assertRaises(ValueError):
                ap(scores, np.array(wrong), all_valid)
        with self.assertRaises(ValueError):
            ap(scores, np.array([0, 1, 0]), np.array([1, 1, 1]))
        with self.assertRaises(ValueError):
            ap(scores, np.array([0, 1, 0]), np.array([True, False, True]))

    def test_query_eligibility_and_pooling_of_repeated_labels(self):
        te = pd.DataFrame(
            {
                "plate": ["a", "a", "b", "b", "c", "c"],
                "well": ["1", "2", "1", "2", "3", "2"],
                "label": ["x", "y", "x", "y", "x", "z"],
            }
        )
        # x survives through c/3. The y wells only match at the same address.
        supported = np.array([True, False, True, False, True, False])
        labels, _, selected, truth, valid = support_mask(te, supported)
        np.testing.assert_array_equal(selected, [0, 2, 4])
        np.testing.assert_array_equal(labels, ["x", "y", "z"])
        np.testing.assert_array_equal(truth, [[True, False, False]] * 3)
        # For a/1, x has a blocked replicate before its admissible replicate.
        # For c/3, z cannot be used even as a negative.
        np.testing.assert_array_equal(valid, [[1, 1, 1], [1, 1, 1], [1, 1, 0]])
        for position in (0, 1):
            incorrect = supported.copy()
            incorrect[position] = ~incorrect[position]
            with self.assertRaisesRegex(ValueError, "support"):
                support_mask(te, incorrect)

    def test_all_unsupported_queries_stay_absent(self):
        te = pd.DataFrame({"plate": ["a", "b"], "well": ["1", "1"], "label": ["x", "x"]})
        _, _, selected, truth, valid = support_mask(te, np.zeros(2, dtype=bool))
        self.assertEqual(len(selected), 0)
        self.assertEqual(valid.shape, (0, 1))
        self.assertEqual(truth.shape, (0, 1))

    def test_manifest_rejected_before_inputs(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "changed.json"
            path.write_text('{"inputs":[]}', encoding="utf-8")
            with (
                patch.object(census, "MANIFEST", path),
                self.assertRaisesRegex(ValueError, "manifest"),
            ):
                census.load(Path(directory))

    def test_render(self):
        d = pd.DataFrame(
            [
                ["G1", "trt", None, None],
                ["G1", "trt", None, None],
                ["G2", "trt", None, None],
            ],
            columns=FIELDS,
        )
        self.assertEqual(render(d, "removed").tolist(), ["trt"] * 3)
        a, b, c = render(d, "code")
        self.assertEqual(a, b)
        self.assertNotEqual(a, c)
        with self.assertRaisesRegex(ValueError, "Unknown"):
            render(d, "remove_typo")


if __name__ == "__main__":
    unittest.main()
