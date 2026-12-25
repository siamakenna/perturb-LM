"""Validate fresh replay outputs, accounting for thread and dtype changes separately."""

from __future__ import annotations

import argparse
import hashlib
import json

import numpy as np
import pandas as pd
from perturb_lm.engineering.replay_paths import private_path
from rx_common import ATOL, digest, prepare_output, require, write_json

ENDPOINTS = ("CP", "CP_cross", "OP", "OP_cross")
METHODS = ("function", "length", "constant")
SETTINGS = {"t1": ("float32", 1), "t2": ("float32", 2), "double": ("float64", 2)}
# SHA-256 of canonical anchor indices, guide/experiment codes and candidate counts.
ANCHORS = "771846ef3cc9d3cfdaa5fc746afebc2f2b1ca8c6dca2300b521b3003c66d88b7"
# SHA-256 of the ordered 0/1 eligibility bytes. Common to all four endpoints.
SUPPORT = "0e31bcca400eef8f4d34c9f7fb581fc95f6c7609dc05074b8a3fff418945542d"


def load_precision(folder, name):
    report = json.loads((folder / "rx_report.json").read_text())
    dtype, requested = SETTINGS[name]
    require(report["dtype"] == dtype and report["block_size"] == 64, "Invalid precision setting")
    require(report["environment"]["blas_threads_requested"] == requested, "Wrong thread setting")
    for file, key in [("rx_check.csv", "ap_sha256"), ("anchors.csv", "anchors_sha256")]:
        require(digest(folder / file) == report[key], "Precision file digest mismatch")
    anchors = pd.read_csv(folder / "anchors.csv")
    raw = anchors.to_csv(index=False, lineterminator="\n").encode("ascii")
    require(hashlib.sha256(raw).hexdigest() == ANCHORS, "Historical anchor population changed")
    ap = pd.read_csv(folder / "rx_check.csv", float_precision="round_trip")
    require(tuple(ap.columns) == ENDPOINTS, "Wrong endpoint order")
    require(len(ap) == len(anchors) == report["anchors"] == 8858, "Wrong anchor count")
    for name in ENDPOINTS:
        values = ap[name].to_numpy()
        present = np.isfinite(values)
        require(
            not np.isinf(values).any() and ((values[present] > 0) & (values[present] <= 1)).all(),
            "Out-of-range AP",
        )
        require(int(present.sum()) == report[name]["n"] == 8768, "Wrong support")
        require(
            hashlib.sha256(present.astype(np.uint8).tobytes()).hexdigest() == SUPPORT,
            "Historical endpoint population changed",
        )
        require(abs(np.nanmean(values) - report[name]["mean"]) <= ATOL, "Mean AP mismatch")
    return report, ap


def summarize_changes(candidate, base):
    """Compare APs only for matched support. The strict inequality is intentional."""
    candidate, base = np.asarray(candidate), np.asarray(base)
    require(not np.isinf(candidate).any() and not np.isinf(base).any(), "Infinite AP")
    np.testing.assert_array_equal(np.isnan(candidate), np.isnan(base))
    keep = np.isfinite(base)
    require(keep.any(), "No supported anchors")
    gap = candidate[keep] - base[keep]
    return {
        "n": int(keep.sum()),
        "higher": int((gap > ATOL).sum()),
        "lower": int((gap < -ATOL).sum()),
        "outside": int((np.abs(gap) > ATOL).sum()),
        "max_abs": float(np.max(np.abs(gap))),
        "mean_signed_gap": float(gap.mean()),
    }


def candidate_ap(scores, queries, genes):
    """Compute every source/target pairing by integrating tied precision-recall steps."""
    require(scores.shape == (len(queries), len(genes)), "Pilot score shape mismatch")
    require(np.isfinite(scores).all(), "Non-finite scores")
    relevant = genes[:, None] == queries
    totals = relevant.sum(axis=0)
    require((totals >= 2).all() and (relevant.sum(axis=1) == 1).all(), "Invalid gallery groups")
    result = np.zeros((len(queries), len(queries)))
    for j, row in enumerate(scores):
        order = np.argsort(-row, kind="stable")
        ends = np.r_[np.flatnonzero(np.diff(row[order])), len(row) - 1]
        cumulative = relevant[order].cumsum(axis=0)[ends]
        increments = np.diff(cumulative, axis=0, prepend=0)
        result[j] = (increments * cumulative / (1 + ends[:, None])).sum(axis=0) / totals
    return result


def check_language(folder):
    summary = json.loads((folder / "summary.json").read_text())
    expected = {"audit_queue.tsv", "ap.csv", "folds.csv", "scores.npz", "profile_cache.npz"}
    require(set(summary["files"]) == expected, "Pilot file list changed")
    for key in expected:
        require(digest(folder / key) == summary["files"][key], f"Pilot digest mismatch for {key}")
    ap = pd.read_csv(folder / "ap.csv", float_precision="round_trip", keep_default_na=False)
    require(len(ap) == 636 and not ap.duplicated(["gene", "method"]).any(), "Invalid pilot rows")
    counts = pd.read_csv(folder / "folds.csv").set_index("fold", verify_integrity=True)
    require(counts.index.tolist() == list(range(5)), "Five ordered folds required")
    ann = pd.read_csv(folder / "audit_queue.tsv", sep="\t", keep_default_na=False)
    require(
        ann.elig.dtype == bool and len(ann) == 732 and ann.elig.sum() == 584,
        "Pilot eligibility changed",
    )
    eligible = ann[ann.elig]
    require(eligible.gene.is_unique and eligible.clean.is_unique, "Duplicate annotations")
    require(set(ap.gene) <= set(eligible.gene), "Ineligible query in AP table")
    require(ap.gene.nunique() == summary["genes"] == 212, "Query population changed")
    require(summary["unscored"] == 372 and summary["eligible"] == 584, "Wrong coverage")
    rng = np.random.default_rng(20261224)
    null, per_fold = [], []
    with np.load(folder / "scores.npz", allow_pickle=False) as z:
        for i in range(5):
            tr, te, ct = [z[str(i) + k] for k in ("tr", "te", "ct")]
            q, g, guides = [z[str(i) + k] for k in ("query", "gene", "gallery")]
            require(
                all(v.dtype == bool and len(v) == len(tr) for v in (tr, te, ct)),
                "Malformed split masks",
            )
            require(not ((tr & te) | (tr & ct) | (te & ct)).any(), "Overlapping masks")
            require(
                tr.sum() == counts.at[i, "train_wells"]
                and ct.sum() == counts.at[i, "train_controls"],
                "Training coverage mismatch",
            )
            require(
                len(q) == counts.at[i, "query_genes"] and len(g) == counts.at[i, "gallery_guides"],
                "Test coverage mismatch",
            )
            require(len(g) == len(guides) == len(set(guides)), "Guide inventory mismatch")
            item = {"fold": i, "queries": len(q), "guides": len(g)}
            for name in METHODS:
                selected = ap[(ap.fold == i) & (ap.method == name)]
                np.testing.assert_array_equal(selected.gene.to_numpy(), q)
                np.testing.assert_array_equal(
                    selected.positives.to_numpy(), (q[:, None] == g).sum(1)
                )
                require((selected.gallery == len(g)).all(), "Gallery size mismatch")
                matrix = candidate_ap(z[str(i) + name], q, g)
                np.testing.assert_allclose(matrix.diagonal(), selected.AP, atol=ATOL, rtol=0)
                item[name] = float(matrix.diagonal().mean())
                if name == "function":
                    null.append(
                        np.stack(
                            [matrix[rng.permutation(len(q)), np.arange(len(q))] for _ in range(999)]
                        )
                    )
            per_fold.append(item)
        draws = np.hstack(null).mean(1)
        np.testing.assert_allclose(draws, z["null"], atol=ATOL, rtol=0)
    for name in METHODS:
        require(abs(ap[ap.method == name].AP.mean() - summary[name]) <= ATOL, "Pilot mean mismatch")
    require(abs(draws.mean() - summary["null"]) <= ATOL, "Null mean mismatch")
    require(int((draws >= summary["function"]).sum()) == summary["null_ge"], "Null count mismatch")
    return {"verified_AP": len(ap), "verified_permutations": len(draws), "folds": per_fold}


def run(root, output):
    require(
        not any(
            output.resolve().is_relative_to((root / k).resolve()) for k in (*SETTINGS, "language")
        ),
        "Keep comparison outside each stage",
    )
    out = prepare_output(output)
    scores, precision = {}, {}
    for stage in SETTINGS:
        precision[stage], scores[stage] = load_precision(root / stage, stage)
    require(len({r["keys"] for r in precision.values()}) == 1, "Well order differs across runs")
    results = {
        "scope": "Local consistency and population only. Historical scores unchecked.",
        "language": check_language(root / "language"),
        "APs_per_precision_setting": sum(precision["t2"][k]["n"] for k in ENDPOINTS),
        "absolute_tolerance": ATOL,
        "changes_vs_t2": {
            stage: {k: summarize_changes(scores[stage][k], scores["t2"][k]) for k in ENDPOINTS}
            for stage in ("t1", "double")
        },
    }
    write_json(out / "verification.json", results)
    print("Pilot AP, permutations, anchor identity, coverage and local comparisons verified.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    try:
        local_root = private_path(args.root)
        local_out = private_path(args.out)
    except (ValueError, OSError) as error:
        parser.error(str(error))
    run(local_root, local_out)


if __name__ == "__main__":
    main()
