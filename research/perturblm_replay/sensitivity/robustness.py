"""Audit source support, assignment dispersion and influence of evaluation folds."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from statistics import mean
from xml.sax.saxutils import escape

import numpy as np
from sensitivity_core import (
    SEEDS,
    TOL,
    annotations,
    deletions,
    load_inputs,
    require,
    restrictions,
    rows,
    verify_language,
    wording,
)

from perturb_lm.engineering.replay_paths import private_path


def moments(ap, keep):
    """Mean and variance of a sum over selected columns of a uniform bijection."""
    n = len(ap)
    require(ap.shape == (n, n) and keep.shape == (n,) and n > 1, "Invalid block")
    # Retain rows outside the displayed target subset. Zero the columns that
    # contribute nothing to its sum before double centering (Chen & Fang, 1.2).
    values = np.where(keep[None, :], ap, 0.0)
    centered = values - values.mean(0)
    centered -= centered.mean(1, keepdims=True)
    return float(values.sum() / n), float(np.square(centered).sum() / (n - 1))


def influence(totals, counts):
    """Target-weighted pooled contrast and range after omitting one evaluation fold."""
    require(len(totals) == len(counts) > 1 and min(counts) > 0, "Missing fold support")
    total, count = math.fsum(totals), sum(counts)
    omitted = [(total - v) / (count - n) for v, n in zip(totals, counts, strict=True)]
    return {"pooled": total / count, "omit_one_min": min(omitted), "omit_one_max": max(omitted)}


def assignment(folds, mask, fixed_sources):
    """Compare the same strict targets with the original or restricted source pool."""
    sizes, counts, gaps = [], [], []
    observed = expected = variance = outside = self_mass = off_diagonal = 0.0
    for f in folds:
        matrix, factors = f["ap"]["function"], f["factors"]
        strict = np.zeros(len(matrix), dtype=bool)
        for block in restrictions(factors, 31):
            strict[block] = len(block) > 1
        n = int(strict.sum())
        counts.append(n)
        actual = float(matrix.diagonal()[strict].sum())
        observed += actual
        fold_mean = 0.0
        for block in restrictions(factors, mask):
            if fixed_sources:
                block = block[strict[block]]
            keep = strict[block]
            k, m = int(keep.sum()), len(block)
            if not k:
                continue
            sizes.append(m)
            sub = matrix[np.ix_(block, block)]
            mu, var = moments(sub, keep)
            fold_mean += mu
            variance += var
            outside += k * (m - k) / m
            self_mass += k / m
            off_diagonal += float(sub[:, keep].sum() - sub.diagonal()[keep].sum()) / (m - 1)
        expected += fold_mean
        gaps.append(actual - fold_mean)
    total = sum(counts)
    return {
        "targets": total,
        "candidate_sources": sum(sizes),
        "contributing_blocks": len(sizes),
        "pairs": sizes.count(2),
        "triples": sizes.count(3),
        "expected_outside_fraction": outside / total,
        "expected_self_fraction": self_mass / total,
        "observed": observed / total,
        "exact_expectation": expected / total,
        "assignment_sd": math.sqrt(variance) / total,
        "gap": influence(gaps, counts),
        "mean_without_self_assignments": off_diagonal / total,
    }


def contrasts(arms, counts, kind):
    """Function mAP after the indicated removal minus full or size-matched refits."""
    removed = arms[kind + "_removed"]
    controls = [arms[f"{kind}_size_{s}"] for s in SEEDS]

    def compare(reference):
        totals = [n * (a - b) for n, a, b in zip(counts, removed, reference, strict=True)]
        return influence(totals, counts)

    return {
        "minus_full": compare(arms["full"]),
        "minus_size_mean": compare(list(map(mean, zip(*controls, strict=True)))),
        "minus_each_size_control": [compare(v)["pooled"] for v in controls],
    }


def contribution(row):
    return int(row["n"]) * float(row["function"])


def exclusion_audit(records, folds, groups, matches):
    """Reconstruct arm sizes, affected counts and baseline AP from the private pilot."""
    index = {(r["arm"], r["fold"], r["status"]): r for r in records}
    require(len(index) == len(records), "Duplicate deletion row")
    masks, removals = [], []
    for f in folds:
        removal = deletions(f, groups, matches)
        removals.append(removal)
        hit = np.array([bool(set(f["train"]) & matches[g]) for g in f["q"]])
        masks.append({"all": np.ones(len(hit), bool), "affected": hit, "unaffected": ~hit})

    for arm in removals[0]:
        for f in folds:
            fold = str(f["fold"])
            difference = contribution(index[arm, fold, "all"]) - sum(
                contribution(index[arm, fold, s]) for s in ("affected", "unaffected")
            )
            require(abs(difference) <= TOL, "Subgroups do not reconstruct the fold")
    results = {}
    for status in masks[0]:
        counts = [int(m[status].sum()) for m in masks]
        arms = {}
        for arm in removals[0]:
            values, total_removed = [], 0
            for f, m, r, n in zip(folds, masks, removals, counts, strict=True):
                row = index[arm, str(f["fold"]), status]
                require(int(row["n"]) == n and n > 0, "Wrong target subset")
                require(int(row["removed_training_genes"]) == len(r[arm]), "Wrong deletion count")
                total_removed += len(r[arm])
                value = float(row["function"])
                require(0 <= value <= 1, "Invalid deletion mAP")
                if arm == "full":
                    actual = f["ap"]["function"].diagonal()[m[status]].mean()
                    require(abs(actual - value) <= TOL, "Different baseline")
                values.append(value)
            pooled = index[arm, "all", status]
            require(int(pooled["n"]) == sum(counts), "Wrong pooled support")
            require(int(pooled["removed_training_genes"]) == total_removed, "Wrong pooled removals")
            ap = np.average(values, weights=counts)
            require(abs(ap - float(pooled["function"])) <= TOL, "Pooled mAP mismatch")
            arms[arm] = values
        results[status] = {"n": sum(counts)}
        for kind in ("group", "text"):
            results[status][kind] = contrasts(arms, counts, kind)
    return results


def audit(data_root, language, hgnc, root):
    done = json.loads((root / "completed.json").read_text(encoding="utf-8"))
    require(
        done["refits_completed"] is True and done["matching_only"] is False, "Full run required"
    )
    verify_language(language, matching_only=True)
    text, groups = annotations(language, hgnc)
    folds, _ = load_inputs(data_root / "rx/rx.csv", language, text, groups)
    reference = list(rows(root / "designs.tsv", "\t"))
    designs = {}
    for label, mask, fixed in (
        ("four_factors", 15, False),
        ("four_factors_strict_sources", 15, True),
        ("five_factors", 31, True),
    ):
        result = assignment(folds, mask, fixed)
        if mask == 31 or not fixed:
            (row,) = [
                r
                for r in reference
                if r["population"] == "strict"
                and r["method"] == "function"
                and r["fold"] == "all"
                and int(r["mask"]) == mask
            ]
            require(int(row["n"]) == result["targets"], "Matching support changed")
            for key in ("observed", "exact_expectation"):
                require(abs(float(row[key]) - result[key]) <= TOL, "Matching baseline mismatch")
        designs[label] = result
    exclusion = exclusion_audit(
        list(rows(root / "deletions.tsv", "\t")), folds, groups, wording(text)
    )
    require(exclusion["all"]["n"] == done["scored"], "Wrong total")
    require(exclusion["affected"]["n"] == done["queries_with_wording_partner"], "Wrong subset")
    return {"assignment": designs, "exclusions": exclusion}


def render_svg(result):
    """Draw three fixed-target contrasts with one symmetric, linear mAP axis."""
    navy, teal, violet, slate, ivory = "#142136", "#0F766E", "#5647B5", "#47566B", "#F7F4EE"
    groups = result["assignment"]
    targets = int(groups["five_factors"]["targets"])
    entries = [
        ("four_factors", "Four factors", "All eligible sources", navy),
        ("four_factors_strict_sources", "Four factors", "Fixed sources", teal),
        ("five_factors", "Add experiment set", "Fixed sources", violet),
    ]
    points = []
    for key, title, subtitle, color in entries:
        row = groups[key]
        gap = row["gap"]
        lo, mid, hi = (float(gap[k]) for k in ("omit_one_min", "pooled", "omit_one_max"))
        require(
            targets == row["targets"] > 0 and -1 <= lo <= hi <= 1 and -1 <= mid <= 1,
            "Invalid shared-target gap",
        )
        size = int(row["candidate_sources"])
        points.append((title, f"{subtitle}  (n = {size})", color, lo, mid, hi))

    span = max(abs(value) for point in points for value in point[-3:]) or 0.01
    base = 10 ** math.floor(math.log10(span / 2))
    tick = next(m * base for m in (1, 2, 5, 10) if 2 * m * base >= span)
    decimals = max(3, -math.floor(math.log10(tick)))
    parts = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="1400" height="760" '
        'viewBox="0 0 1400 760" role="img" aria-labelledby="title desc">',
        '<title id="title">Retrieval gaps under stricter matching</title>',
        '<desc id="desc">Dots show pooled mAP gaps. Capped lines span estimates after '
        "omitting each evaluation fold in turn. All values are printed on the right.</desc>",
        '<rect width="1400" height="760" fill="white"/>',
    ]

    def text(x, y, label, size=20, color=navy, weight=400, align="start"):
        parts.append(
            f'<text x="{x}" y="{y}" fill="{color}" text-anchor="{align}" '
            f'font-family="Arial, Helvetica, sans-serif" font-size="{size}" '
            f'font-weight="{weight}">{escape(label)}</text>'
        )

    def line(x1, y1, x2, y2, color, width):
        parts.append(
            f'<line x1="{x1:.3f}" y1="{y1}" x2="{x2:.3f}" y2="{y2}" '
            f'stroke="{color}" stroke-width="{width}"/>'
        )

    def dot(x, y, color):
        parts.append(
            f'<circle cx="{x:.3f}" cy="{y}" r="10" fill="{color}" stroke="white" stroke-width="3"/>'
        )

    def interval(a, b, y, color):
        line(a, y, b, y, color, 5)
        for endpoint in (a, b):
            line(endpoint, y - 10, endpoint, y + 10, color, 3)

    text(54, 53, "PERTURB-LM   /   RXRX3-CORE", 18, teal, 700)
    text(1346, 53, "EXPLORATORY ANALYSIS", 17, slate, 700, "end")
    text(54, 113, "Retrieval gaps under stricter matching", 44, navy, 700)
    text(
        54,
        156,
        f"Observed function mAP minus the exact assignment mean on the same {targets} targets.",
        23,
        slate,
    )
    dot(65, 205, navy)
    text(86, 212, "Pooled gap", 20, navy, 700)
    interval(262, 322, 205, navy)
    text(343, 212, "Range after omitting one evaluation fold at a time", 20)
    parts.append(f'<rect x="54" y="244" width="1292" height="44" fill="{ivory}"/>')
    text(68, 273, "Matching design", 18, slate, 700)
    text(619, 273, "Gap in mAP", 18, slate, 700, "middle")
    text(1043, 273, "Pooled", 18, slate, 700, "end")
    text(1332, 273, "Fold-omission range", 18, slate, 700, "end")
    for j in range(-2, 3):
        x = 619 + 130 * j
        line(x, 300, x, 573, slate if j == 0 else ivory, 2 if j == 0 else 3)
        label = f"{tick * j:+.{decimals}f}" if j else "0"
        text(x, 605, label, 18, slate, 700 if not j else 400, "middle")
    for i, (title, subtitle, color, lo, mid, hi) in enumerate(points):
        y = 343 + 94 * i
        text(68, y - 4, title, 22, navy, 700)
        text(68, y + 24, subtitle, 18, slate)
        interval(619 + 130 * lo / tick, 619 + 130 * hi / tick, y, color)
        dot(619 + 130 * mid / tick, y, color)
        text(1043, y + 7, f"{mid:+.5f}", 22, color, 700, "end")
        text(1332, y + 7, f"{lo:+.5f} to {hi:+.5f}", 20, navy, 400, "end")
    line(54, 635, 1346, 635, ivory, 3)
    text(
        54,
        677,
        "All rows match guide count, length band, coverage band and HGNC group status within fold.",
        20,
        slate,
    )
    text(
        54,
        716,
        "Ranges describe sensitivity to evaluation folds with fixed fits. "
        "No confidence intervals were estimated.",
        20,
        navy,
        700,
    )
    return "\n".join([*parts, "</svg>", ""])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("data-root", "language", "hgnc", "root", "out"):
        parser.add_argument("--" + name, required=True)
    args = parser.parse_args()
    try:
        sources = [private_path(v) for v in (args.data_root, args.language, args.hgnc, args.root)]
        out = private_path(args.out)
    except (ValueError, OSError) as error:
        parser.error(str(error))
    require(not out.is_relative_to(Path(__file__).resolve().parents[3]), "Output inside checkout")
    require(not any(out.is_relative_to(p) for p in sources), "Output inside input")
    result = audit(*sources)
    figure = render_svg(result)
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    (out / "robustness.svg").write_text(figure, encoding="utf-8")
    (out / "summary.json").write_text(
        json.dumps(result, allow_nan=False, sort_keys=True, indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
