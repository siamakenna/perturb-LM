"""Small offline checks for public image and precomputed-profile audits."""

import importlib.util
import itertools
from pathlib import Path

import numpy as np
import pytest
from sklearn.metrics import average_precision_score


def script(path):
    source = Path(__file__).resolve().parents[1] / path
    spec = importlib.util.spec_from_file_location(source.stem, source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


cross = script("research/pixel_validation/cross.py")


def test_uniform_random_ap_matches_exact_enumeration():
    for n in range(1, 7):
        for count in range(1, n + 1):
            choices = list(itertools.combinations(range(n), count))
            aps = [np.mean(np.arange(1, count + 1) / (np.array(c) + 1)) for c in choices]
            assert cross.random_ap(n, count) == pytest.approx(np.mean(aps))


def test_ap_with_multiple_tied_positives():
    y = np.array([1, 0, 1, 1, 0], dtype=bool)
    s = np.array([1, 1, 0.5, 0.5, 0.5])
    assert cross.metrics(s, y) == pytest.approx(average_precision_score(y, s))
    assert np.isnan(cross.metrics(s, ~np.ones(5, dtype=bool)))


def test_fit_on_reference_only():
    a = np.array([[1.0, 2.0], [2.0, 4.0], [5.0, 8.0]])
    b = np.array([[9.0, 8.0], [5.0, 1000.0]])
    np.testing.assert_allclose(cross.similarity(a, b)[0], cross.similarity(a, b[:1])[0])
    with pytest.raises(ValueError, match="zero"):
        cross.similarity(a, np.mean(a, axis=0, keepdims=True))


def test_tampered_fields(tmp_path):
    mod = script("tools/pixel_pilot/fields.py")
    name = next(iter(mod.PINS))
    (tmp_path / name).write_bytes(b"wrong")
    with pytest.raises(ValueError, match="checksum"):
        mod.read(tmp_path, name)


def test_shared_retrieval_contract():
    mod = script("research/pixel_validation/retrieval.py")
    assert mod.evaluate([1, 0, 1], [0.0, 0.0, 1.0])[0] == pytest.approx((0.5 + 2 / 3) / 2)
    assert np.isnan(mod.evaluate([0, 0], [1.0, 2.0])[0])
    with pytest.raises(ValueError):
        mod.evaluate([0, 2], [1.0, 2.0])
    a = np.array([[1.0, 2.0, 3.0, 4.0], [5.0, 4.0, 2.0, 1.0]])
    assert mod.visual_scores("many nuclei", a, a[0], a)["descriptor"].argmax() == 1
    assert mod.visual_scores("few nuclei", a, a[0], a)["descriptor"].argmax() == 0
    with pytest.raises(ValueError):
        mod.visual_scores("arbitrary gene", a, a[0], a)
