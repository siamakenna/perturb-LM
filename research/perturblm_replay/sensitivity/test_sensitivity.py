"""Synthetic tests. No data downloads, profile caches or network access."""

from __future__ import annotations

import hashlib
import importlib.util
import json
from itertools import permutations
from pathlib import Path

import numpy as np
import pytest
from sklearn.metrics import average_precision_score

spec = importlib.util.spec_from_file_location(
    "replay_sensitivity", Path(__file__).with_name("sensitivity_core.py")
)
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


def test_candidate_ap_matches_all_tie_aware_sklearn_targets():
    labels = np.array(["A", "B", "A", "C", "B", "C"])
    queries = np.array(["A", "B", "C"])
    scores = np.array([[1, 2, 2, 1, 1, 2], [0] * 6, [1, 2, 3, 4, 5, 6]], dtype=float)
    actual = audit.candidate_ap(scores, queries, labels)
    reference = [[average_precision_score(labels == g, row) for g in queries] for row in scores]
    np.testing.assert_allclose(actual, reference, rtol=0, atol=1e-15)
    order = [3, 0, 2, 5, 4, 1]
    shuffled = audit.candidate_ap(scores[:, order], queries, labels[order])
    np.testing.assert_array_equal(actual, shuffled)


def test_empty_and_unassigned_gallery_targets_fail():
    q, labels = np.array(["A", "B"]), np.array(["A", "A"])
    with pytest.raises(ValueError, match="partition"):
        audit.candidate_ap(np.ones((2, 2)), q, labels)
    with pytest.raises(ValueError, match="partition"):
        audit.candidate_ap(np.ones((2, 2)), q, np.array(["A", "C"]))
    with pytest.raises(ValueError, match="finite"):
        audit.candidate_ap(np.ones((2, 2)) * np.nan, q, q)


def test_exact_means_equal_exhaustive_block_permutations():
    ap = np.array([[1.0, 0.7, 0.4], [0.3, 0.5, 0.1], [0.5, 0.4, 0.6]])
    factors = [(2, 1, 0, "x", "a"), (2, 1, 0, "x", "a"), (2, 1, 0, "x", "b")]
    for mask in range(32):
        blocks = audit.restrictions(factors, mask)
        observed, sizes = audit.expectations(ap, blocks)
        possible = [
            ap[list(perm), np.arange(3)]
            for perm in permutations(range(3))
            if mask < 16 or perm[-1] == 2
        ]
        np.testing.assert_allclose(observed, np.mean(possible, axis=0), atol=1e-15, rtol=0)
        assert sizes.tolist() == ([3, 3, 3] if mask < 16 else [2, 2, 1])
    singleton, _ = audit.expectations(ap, [np.array([i]) for i in range(3)])
    np.testing.assert_array_equal(singleton, ap.diagonal())


def test_wording_containment_and_thresholds():
    # A contains exactly five spans, all present in the much longer B.
    a = "alpha beta gamma delta epsilon zeta eta theta iota"
    text = {
        "a": a,
        "b": a + " k l m n o p q r s t u v w x y z",
        "c": "alpha beta gamma delta epsilon xx yy zz aa",
        "d": "nothing of the sort applies to this example",
    }
    assert audit.wording(text) == {"a": {"b"}, "b": {"a"}, "c": set(), "d": set()}


def test_deletions_are_direct_and_size_matched():
    f = {"fold": 1, "train": ["b", "c", "d", "e"], "q": ["a"]}
    groups = {"a": {"x"}, "b": {"x", "y"}, "c": {"y"}, "d": set(), "e": {"x"}}
    matches = {"a": {"d"}, "d": {"a", "b"}}
    arms = audit.deletions(f, groups, matches)
    assert arms["group_removed"] == {"b", "e"}
    assert arms["text_removed"] == {"d"}
    assert not arms["full"]
    reverse = dict(f, train=list(reversed(f["train"])))
    assert audit.deletions(reverse, groups, matches) == arms
    for seed in audit.SEEDS:
        assert len(arms[f"group_size_{seed}"]) == 2
        assert len(arms[f"text_size_{seed}"]) == 1


def test_fit_uses_training_vocabulary():
    text = {"a": "one two", "b": "two three", "c": "two four", "d": "novel"}
    profiles = np.array([[2.0, 1.0], [1.0, 3.0]])
    result = audit.refit(text, ["a", "b"], profiles, ["c"], profiles)
    assert set(result) == set(audit.METHODS)
    assert all(m.shape == (1, 2) and np.isfinite(m).all() for m in result.values())
    with pytest.raises(ValueError, match="Empty query"):
        audit.refit(text, ["a", "b"], profiles, ["d"], profiles)
    with pytest.raises(ValueError, match="Invalid training"):
        audit.refit(text, ["a", "b"], profiles, ["b"], profiles)


def test_matching_requires_correct_private_intermediate_hashes(tmp_path):
    generated = {}
    for name in ["ap.csv", "audit_queue.tsv", "scores.npz", "folds.csv"]:
        (tmp_path / name).write_bytes(b"fixture")
        generated[name] = hashlib.sha256(b"fixture").hexdigest()
    summary = {"genes": 212, "eligible": 584, "files": generated}
    (tmp_path / "summary.json").write_text(json.dumps(summary))
    audit.verify_language(tmp_path, True)
    with pytest.raises(ValueError, match="Missing pilot"):
        audit.verify_language(tmp_path, False)
    (tmp_path / "scores.npz").write_bytes(b"changed")
    with pytest.raises(ValueError, match="digest"):
        audit.verify_language(tmp_path, True)


def test_denominators_and_cross_fold_well_membership():
    metadata = [(str(j), "toy", "toy", f"guide{j}", "Query guides") for j in range(2)]
    folds, raw, rows = [], {}, []
    held = audit.fold("toy")
    for i in range(5):
        raw.update(
            {
                f"{i}tr": np.full(2, i != held),
                f"{i}te": np.full(2, i == held),
                f"{i}ct": np.zeros(2, dtype=bool),
            }
        )
        labels = ["toy", "toy"] if i == held else []
        folds.append(dict(fold=i, train=["toy"] if i != held else [], q=labels[:1], labels=labels))
        rows.append(
            dict(
                fold=i,
                train_genes=int(i != held),
                train_wells=2 * int(i != held),
                train_controls=0,
                candidate_genes=int(i == held),
                query_genes=int(i == held),
                gallery_guides=len(labels),
                test_experiments=int(i == held),
            )
        )
    ap = [dict(fold=held, gallery=2, gene="toy", positives=2)]
    audit.verify_support(folds, raw, metadata, rows, ap)
    with pytest.raises(ValueError, match="denominator"):
        audit.verify_support(folds, raw, metadata, rows, [dict(ap[0], positives=1)])
    with pytest.raises(ValueError, match="count mismatch"):
        audit.verify_support(folds, raw, metadata, [*rows[:4], dict(rows[4], train_wells=99)], ap)
    raw[f"{(held + 1) % 5}tr"][0] = False
    with pytest.raises(ValueError, match="membership"):
        audit.verify_support(folds, raw, metadata, rows, ap)
