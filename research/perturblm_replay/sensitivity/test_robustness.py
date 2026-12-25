"""Small, fully enumerated checks of the exploratory aggregate diagnostics."""

from itertools import permutations, product
from xml.etree import ElementTree

import numpy as np
import pytest
import robustness as audit


@pytest.mark.parametrize("targets", [[0], [0, 2], [0, 1, 2, 3]])
def test_assignment_moments_include_unused_sources(targets):
    matrix = np.array([[1, 5, 3, 4], [2, 3, 1, 5], [5, 4, 3, 2], [4, 3, 3, 2]]) / 5
    values = [sum(matrix[p[j], j] for j in targets) for p in permutations(range(4))]
    mean, variance = audit.moments(matrix, np.isin(np.arange(4), targets))
    assert mean == pytest.approx(np.mean(values))
    assert variance == pytest.approx(np.var(values))


def test_fixed_rows_and_columns_against_all_bijections():
    # Each fold has a strict pair and a singleton. The looser design can
    # assign the singleton's score row to either of the two displayed targets.
    matrix = np.array([[1, 1, 4], [2, 4, 1], [4, 3, 1]]) / 4
    factors = [(2, 0, 1, "shared", x) for x in ("same", "same", "other")]
    matrices = [matrix, matrix.T]
    folds = [{"ap": {"function": m}, "factors": factors} for m in matrices]
    for mask, fixed in [(15, False), (15, True), (31, True)]:
        result = audit.assignment(folds, mask, fixed)
        n = 3 if mask == 15 and not fixed else 2
        values, derangements = [], []
        for pair in product(permutations(range(n)), repeat=2):
            value = sum(m[p[j], j] for m, p in zip(matrices, pair, strict=True) for j in (0, 1)) / 4
            values.append(value)
            if all(p[j] != j for p in pair for j in range(n)):
                derangements.append(value)
        assert result["targets"] == 4
        assert result["candidate_sources"] == 2 * n
        assert result["exact_expectation"] == pytest.approx(np.mean(values))
        assert result["assignment_sd"] == pytest.approx(np.std(values))
        assert result["expected_outside_fraction"] == pytest.approx((n - 2) / n)
        assert result["expected_self_fraction"] == pytest.approx(1 / n)
        assert result["mean_without_self_assignments"] == pytest.approx(np.mean(derangements))


def test_omit_one_uses_target_counts_and_paired_controls():
    arms = {"full": [0.1, 0.4, 0.9], "text_removed": [0.4, 0.4, 0.4]}
    for seed, level in zip(audit.SEEDS, [0.1, 0.2, 0.3], strict=True):
        arms[f"text_size_{seed}"] = [level] * 3
    result = audit.contrasts(arms, [3, 1, 2], "text")
    assert result["minus_full"]["pooled"] == pytest.approx(-0.1 / 6)
    assert result["minus_full"]["omit_one_min"] == pytest.approx(-1 / 3)
    assert result["minus_full"]["omit_one_max"] == pytest.approx(0.9 / 4)
    assert result["minus_size_mean"]["pooled"] == pytest.approx(0.2)
    assert result["minus_each_size_control"] == pytest.approx([0.3, 0.2, 0.1])
    with pytest.raises(ValueError, match="support"):
        audit.influence([1, 2], [1, 0])


def test_exclusion_audit_checks_partition_and_arm_sizes():
    groups = {"one": {"x"}, "two": set(), "train": {"x"}, "other": set()}
    matches = {"one": {"train"}, "two": set()}
    folds = [
        {
            "fold": i,
            "train": ["train", "other"],
            "q": ["one", "two"],
            "ap": {"function": np.diag([0.6, 0.8])},
        }
        for i in range(2)
    ]
    records = [
        dict(
            arm=arm,
            fold=i,
            status=status,
            n=n * scale,
            removed_training_genes=scale * len(removed),
            function=value,
        )
        for arm, removed in audit.deletions(folds[0], groups, matches).items()
        for i, scale in [("0", 1), ("1", 1), ("all", 2)]
        for status, value, n in [("all", 0.7, 2), ("affected", 0.6, 1), ("unaffected", 0.8, 1)]
    ]
    assert audit.exclusion_audit(records, folds, groups, matches)["affected"]["n"] == 2
    with pytest.raises(ValueError, match="reconstruct"):
        audit.exclusion_audit(
            [dict(records[0], function=0.9), *records[1:]], folds, groups, matches
        )
    with pytest.raises(ValueError, match="deletion count"):
        audit.exclusion_audit(
            [dict(records[0], removed_training_genes=1), *records[1:]], folds, groups, matches
        )


def test_figure_uses_one_linear_scale_and_only_aggregate_labels():
    keys = ("four_factors", "four_factors_strict_sources", "five_factors")
    data = {
        "assignment": {
            key: dict(
                targets=8,
                candidate_sources=12 if i == 0 else 8,
                gap=dict(pooled=point, omit_one_min=point - 0.01, omit_one_max=point + 0.01),
            )
            for i, (key, point) in enumerate(zip(keys, (0.04, 0, -0.04), strict=True))
        },
        "unused": "do-not-copy",
    }
    svg = audit.render_svg(data)
    assert svg == audit.render_svg(data) and "do-not-copy" not in svg
    root = ElementTree.fromstring(svg)
    centers = [float(c.attrib["cx"]) for c in root.findall("{*}circle")][1:]
    right, zero, left = centers
    assert left < zero < right and right - zero == pytest.approx(zero - left)
    assert "+0.03000 to +0.05000" in svg and "-0.04000" in svg
    assert "No confidence intervals" in svg
    data["assignment"]["five_factors"]["targets"] = 7
    with pytest.raises(ValueError, match="shared-target"):
        audit.render_svg(data)
