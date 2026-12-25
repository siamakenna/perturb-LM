import unittest

import numpy as np
from sklearn.metrics import average_precision_score

from lab import LABELS, METHODS, evaluate, numpy_ap


class TestSyntheticLab(unittest.TestCase):
    def test_tied_threshold(self):
        scores = np.array([0.9, 0.9, 0.3, 0.1])
        truth = np.array([True, False, True, False])
        self.assertAlmostEqual(numpy_ap(truth, scores), average_precision_score(truth, scores))

    def test_undefined(self):
        result = evaluate(9, 1, 1, 0, "cosine")
        self.assertIsNone(result["numpy_ap"])
        self.assertIsNone(result["sklearn_ap"])

    def test_masks_and_metrics(self):
        for query in range(12):
            for plate in (False, True):
                for well in (False, True):
                    expected = {i for i in range(36) if i != query and
                                (not plate or i >= 12) and (not well or i % 12 != query)}
                    for method in METHODS:
                        for bias in range(3):
                            r = evaluate(query, plate, well, bias, method)
                            self.assertEqual({x[0] for x in r["rows"]}, expected)
                            self.assertEqual(len(r["rows"]), len(expected))
                            self.assertLessEqual(r["max_gap"], 1e-10)
                            for i, a, b, hit in r["rows"]:
                                self.assertEqual(hit, LABELS[query] == LABELS[i])
                                self.assertAlmostEqual(a, b, places=10)
