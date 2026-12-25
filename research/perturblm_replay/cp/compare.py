"""Strictly compare two aggregate reports produced by grouped.py, offline."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

METHODS = {
    "ridge1",
    "ridge10",
    "whiten",
    "dual",
    "dual_s1",
    "dual_s2",
    "dual_white",
    "dual_nonlinear",
    "whiten_mask",
    "dual_mask",
    "whiten_code",
    "dual_code",
    "dual_aligned",
    "uniform",
}
MEASURES = ("treatment_macro", "control")
ATOL = 1e-12


def unique_pairs(pairs):
    obj = dict(pairs)
    if len(pairs) != len(obj):
        raise ValueError("Duplicate report field")
    return obj


def load(path):
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_pairs)


def validate(report, pin):
    if not isinstance(report, dict) or set(report) != {
        "mode",
        "manifest_sha256",
        "folds",
        "folds_with_treatments",
        "treatment_count_histogram",
        "totals",
        "equal_fold_means",
    }:
        raise ValueError("Incomplete or unknown report schema")
    if report["mode"] not in ("full", "smoke") or report["manifest_sha256"] != pin:
        raise ValueError("Expected a pinned full or smoke report")
    smoke = report["mode"] == "smoke"
    expect = {
        "folds": 1 if smoke else 84,
        "folds_with_treatments": 1 if smoke else 50,
        "treatment_count_histogram": {"52": 1} if smoke else {"0": 34, "52": 40, "78": 10},
    }
    if any(report[k] != v for k, v in expect.items()):
        raise ValueError("Unexpected validation support")
    for k in ("folds", "folds_with_treatments"):
        if type(report[k]) is not int:
            raise ValueError("Fold counts must be integers")
    if any(type(n) is not int for n in report["treatment_count_histogram"].values()):
        raise ValueError("Histogram counts must be integers")
    treatment = 52 if smoke else 2860
    control = 128 if smoke else 8792
    expected_counts = {
        "treatment": treatment,
        "control": control,
        "seen_label": treatment,
        "seen_gene": treatment,
        "sklearn_ap_checks": 78 if smoke else 5226,
        "aligned_score_bytes_identical": expect["folds"],
        "alignment_rank_changes": 0,
    }
    totals = report["totals"]
    mutable = {"unmatched_order_rank_changes", "whitened_code_rank_changes"}
    if not isinstance(totals, dict) or set(totals) != set(expected_counts) | mutable:
        raise ValueError("Unexpected total fields")
    if any(type(v) is not int or not 0 <= v <= control + treatment for v in totals.values()):
        raise ValueError("Invalid count")
    if any(totals[k] != v for k, v in expected_counts.items()):
        raise ValueError("Support or coordinate invariant failed")
    metrics = report["equal_fold_means"]
    if not isinstance(metrics, dict) or set(metrics) != METHODS:
        raise ValueError("Incomplete model panel")
    for values in metrics.values():
        if not isinstance(values, dict) or set(values) != set(MEASURES):
            raise ValueError("Expected both treatment and control metrics")
        for x in values.values():
            if type(x) not in (int, float) or not 0 <= x <= 1:
                raise ValueError("Invalid average precision")
    if metrics["dual"] != metrics["dual_aligned"]:
        raise ValueError("Aligned and original metrics differ")


def compare(reference, observed):
    pin = "488702f582bb2c356c78a6519ad3b7d9319ed3c53b1b145d044841de49e47494"
    for report in (reference, observed):
        validate(report, pin)
    if reference["mode"] != observed["mode"]:
        raise ValueError("Cannot compare smoke and full reports")
    differences = []
    largest = 0.0
    for key, a in reference["totals"].items():
        b = observed["totals"][key]
        if a != b:
            differences.append({"field": key, "expected": a, "observed": b})
    for name in sorted(METHODS):
        for metric in MEASURES:
            a = reference["equal_fold_means"][name][metric]
            b = observed["equal_fold_means"][name][metric]
            largest = max(largest, abs(a - b))
            if not math.isclose(a, b, abs_tol=ATOL, rel_tol=0):
                differences.append({"field": f"{name}.{metric}", "expected": a, "observed": b})
    return {
        "scope": "aggregate metrics and exact validation counts only",
        "mode": observed["mode"],
        "aggregate_metrics_checked": len(METHODS) * len(MEASURES),
        "max_abs_gap": largest,
        "differences": differences,
        "pass": not differences,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    parser.add_argument("observed", type=Path)
    args = parser.parse_args()
    try:
        result = compare(load(args.reference), load(args.observed))
    except (OSError, ValueError, TypeError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2, allow_nan=False))
    raise SystemExit(0 if result["pass"] else 1)


if __name__ == "__main__":
    main()
