"""Synthetic layout, precision and reference tests."""

import numpy as np
import pytest
from fingerprint import FORMAT, differences, fingerprint


def test_canonical_encoding():
    x = np.array([[1.0, 2.0], [np.nan, 4.0]])
    assert fingerprint(x) == fingerprint(np.asfortranarray(x.astype(">f8")))
    assert fingerprint(x) != fingerprint(x.T)
    assert fingerprint(x) != fingerprint(x.ravel())
    assert fingerprint(x) != fingerprint(np.nan_to_num(x))
    assert fingerprint(x) != fingerprint(*x)


def test_precision_and_invalid_values():
    assert fingerprint([1.0]) != fingerprint([np.nextafter(1.0, 2)])
    with pytest.raises(ValueError):
        fingerprint([np.inf])


def test_reject_lossy_or_ambiguous_inputs():
    # Dropping an imaginary component or rounding a large integer could falsely
    # certify distinct arrays as identical after canonical float64 conversion.
    assert fingerprint([2**53]) == fingerprint([float(2**53)])
    for invalid in ([2**53 + 1], [-(2**53 + 1)], [1 + 0.25j], ["1.0"]):
        with pytest.raises(ValueError):
            fingerprint(invalid)


def test_panel_checks():
    record = {"format": FORMAT, "panels": {"a": "x", "b": "y"}}
    assert differences(record, record) == []
    assert differences(record, {**record, "panels": {"b": "z", "a": "x"}}) == ["b"]
    with pytest.raises(ValueError):
        differences(record, {**record, "panels": {"a": "x"}})
    with pytest.raises(ValueError):
        differences(record, {**record, "format": "future"})
