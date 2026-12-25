"""Synthetic tests, with no dependency on external assets."""

import unittest

import numpy as np
import pandas as pd
from census import FIELDS, ap, render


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
        with self.assertRaises(AssertionError):
            ap(np.array([np.nan]), np.array([True]), np.array([True]), True)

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


if __name__ == "__main__":
    unittest.main()
