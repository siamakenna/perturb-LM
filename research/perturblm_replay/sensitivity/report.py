"""Render retrieval diagnostics from completed, pooled sensitivity tables."""

import argparse
import csv
import json
import math
from pathlib import Path
from statistics import mean
from xml.sax.saxutils import escape

from perturb_lm.engineering.replay_paths import private_path

MODELS = ("function", "length", "constant")
SEEDS = range(20261231, 20261234)
FACTORS = "guide_count+length_band+coverage_band+group_status"
NAVY, IVORY, TEAL, VIOLET, SLATE = "#142136", "#F7F4EE", "#0F766E", "#5647B5", "#47566B"


def check(condition, message):
    if not condition:
        raise ValueError(message)


def pooled(path):
    with path.open(encoding="utf-8", newline="") as handle:
        return [r for r in csv.DictReader(handle, delimiter="\t") if r["fold"] == "all"]


def single(rows, **keys):
    matches = [r for r in rows if all(r[k] == v for k, v in keys.items())]
    check(len(matches) == 1, "Missing or duplicate pooled row")
    return matches[0]


def score(value):
    result = float(value)
    check(0 <= result <= 1, "Expected finite mAP in [0, 1]")
    return result


def exclusions(rows, status, n):
    def arm(name):
        row = single(rows, status=status, arm=name)
        check(int(row["n"]) == n, "Exclusion target count changed")
        size = int(row["removed_training_genes"])
        check(size >= 0 and (size == 0) == (name == "full"), "Invalid removal count")
        return size, {m: score(row[m]) for m in MODELS}

    _, full = arm("full")
    result = {"n": n, "full": full}
    for kind in ("group", "text"):
        size, removed = arm(f"{kind}_removed")
        controls = [arm(f"{kind}_size_{seed}") for seed in SEEDS]
        check(all(k == size for k, _ in controls), "Mismatched control size")
        average = {m: mean(v[m] for _, v in controls) for m in MODELS}
        result[kind] = {
            "removals_across_folds": size,
            "removed": removed,
            "control_mean": average,
            "control_runs": [v for _, v in controls],
            "function_change_from_full": removed["function"] - full["function"],
            "function_minus_control": removed["function"] - average["function"],
        }
    return result


def collect(root):
    done = json.loads((root / "completed.json").read_text(encoding="utf-8"))
    check(done["refits_completed"] is True and done["matching_only"] is False, "Full run required")
    total, affected = done["scored"], done["queries_with_wording_partner"]
    check(type(total) is int and type(affected) is int and 0 < affected <= total, "Invalid counts")
    rows = pooled(root / "deletions.tsv")
    overall = exclusions(rows, "all", total)
    overlap = exclusions(rows, "affected", affected)
    for kind in ("text", "group"):
        key = "removals_across_folds"
        check(overall[kind][key] == overlap[kind][key], "Different refits across subsets")

    designs = pooled(root / "designs.tsv")
    fixed = {}
    for name, mask, factors in (
        ("without_experiment", "15", FACTORS),
        ("with_experiment", "31", FACTORS + "+experiment_set"),
    ):
        row = single(designs, mask=mask, population="strict", method="function")
        n, observed = int(row["n"]), score(row["observed"])
        check(row["factors"] == factors and 0 < n <= total, "Invalid assignment design")
        check(n == int(row["swappable"]), "Expected movable targets")
        if fixed:
            check((n, observed) == (fixed["n"], fixed["observed"]), "Target comparison changed")
        else:
            fixed.update(n=n, outside_subset=total - n, observed=observed)
        expected, gap = score(row["exact_expectation"]), float(row["gap"])
        check(abs(observed - expected - gap) <= 1e-12, "Inconsistent assignment gap")
        fixed[name] = {"exact_expectation": expected, "gap": gap}
    # At mask 31, every target outside the strict subset is a singleton.
    # Its individual observed-minus-expected gap must therefore be zero.
    for model in MODELS:
        row = single(designs, mask="31", population="all", method=model)
        check(int(row["n"]) == total and int(row["swappable"]) == fixed["n"], "Support mismatch")
        observed = score(row["observed"])
        check(abs(overall["full"][model] - observed) <= 1e-12, "Different baseline fits")
        if model == "function":
            pooled_gap = observed - score(row["exact_expectation"])
            contribution = fixed["n"] / total * fixed["with_experiment"]["gap"]
            check(abs(pooled_gap - contribution) <= 1e-12, "Inconsistent singleton contribution")
    return {"all": overall, "wording_overlap": overlap, "assignment": fixed}


def svg(data):
    all_targets, overlap, fixed = data["all"], data["wording_overlap"], data["assignment"]
    parts = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="1100" '
        'viewBox="0 0 1280 1100">',
        "<title>Retrieval sensitivity in the RxRx3-core language pilot</title>",
        "<desc>Training exclusions and exact assignment means on fixed target subsets.</desc>",
        '<rect width="1280" height="1100" fill="white"/>',
    ]

    def rect(x, y, width, height, color):
        parts.append(
            f'<rect x="{x:.3f}" y="{y}" width="{width:.3f}" height="{height}" fill="{color}"/>'
        )

    def text(x, y, label, size=20, color=NAVY, weight=400, anchor="start"):
        parts.append(
            f'<text x="{x}" y="{y}" text-anchor="{anchor}" fill="{color}" '
            f'font-family="Arial, Helvetica, sans-serif" font-size="{size}" '
            f'font-weight="{weight}">{escape(label)}</text>'
        )

    def section(y, letter, title, columns):
        rect(54, y - 26, 34, 34, NAVY)
        text(71, y, letter, 23, "white", 700, "middle")
        text(104, y, title, 26, NAVY, 700)
        rect(54, y + 22, 1172, 36, IVORY)
        for x, label in zip((66, 370, 887, 1049, 1212), columns, strict=True):
            text(x, y + 47, label, 17, SLATE, 700, "end" if x > 370 else "start")

    def training_rows(group, kinds):
        yield "All training genes", group["full"], NAVY
        for kind, label, color in kinds:
            yield label + " exclusion", group[kind]["removed"], color
            yield label + " size control", group[kind]["control_mean"], SLATE

    kinds = [("group", "HGNC group", TEAL), ("text", "Wording", VIOLET)]
    rows_a = list(training_rows(all_targets, kinds))
    rows_b = list(training_rows(overlap, kinds[1:]))
    upper = max(1, math.ceil(20 * max(v["function"] for _, v, _ in rows_a + rows_b))) / 20
    text(54, 54, "PERTURB-LM   /   RXRX3-CORE", 18, TEAL, 700)
    text(1226, 54, "EXPLORATORY ANALYSIS", 17, SLATE, 700, "end")
    text(54, 111, "Retrieval sensitivity", 46, NAVY, 700)
    text(
        54, 150, "Mean average precision (mAP) gives each held-out target equal weight.", 22, SLATE
    )
    for y, letter, name, group, rows in (
        (213, "A", "Training exclusions across all scored targets", all_targets, rows_a),
        (556, "B", "Targets with a wording match in training", overlap, rows_b),
    ):
        section(
            y,
            letter,
            f"{name}   (n = {group['n']})",
            (
                "Training set",
                f"Function mAP   /   0 to {upper:.2f}",
                "Function",
                "Length",
                "Constant",
            ),
        )
        for i, (label, values, color) in enumerate(rows):
            baseline = y + 89 + i * 40
            text(66, baseline, label)
            rect(370, baseline - 14, 358 * values["function"] / upper, 14, color)
            for x, model in zip((887, 1049, 1212), MODELS, strict=True):
                text(x, baseline, f"{values[model]:.5f}", 21, NAVY, 700 if x == 887 else 400, "end")
    text(
        54,
        495,
        "Each size control averages three refits deleting the same number of genes per fold.",
        18,
        SLATE,
    )
    text(
        54,
        760,
        "B is a subset of A. All refits preserve the original targets and gallery in each fold.",
        18,
        SLATE,
    )
    section(
        820,
        "C",
        f"Assignment matching on the same movable targets   (n = {fixed['n']})",
        ("Matching within fold", "Gap around zero", "Observed", "Exact mean", "Gap"),
    )
    pairs = [
        ("Four factors", fixed["without_experiment"]),
        ("Add experiment set", fixed["with_experiment"]),
    ]
    limit = max(abs(row["gap"]) for _, row in pairs) or 1
    for i, (label, row) in enumerate(pairs):
        baseline = 909 + i * 40
        text(66, baseline, label)
        length = 165 * row["gap"] / limit
        rect(549 + min(0, length), baseline - 14, abs(length), 14, (TEAL, VIOLET)[i])
        text(887, baseline, f"{fixed['observed']:.5f}", 21, NAVY, 400, "end")
        text(1049, baseline, f"{row['exact_expectation']:.5f}", 21, NAVY, 400, "end")
        text(1212, baseline, f"{row['gap']:+.5f}", 21, NAVY, 700, "end")
    rect(548, 884, 2, 74, SLATE)
    text(
        54,
        994,
        "Gap = observed function mAP minus the exact mean over allowed assignments.",
        18,
        SLATE,
    )
    text(
        54,
        1025,
        "Both rows match guide count, length band, coverage band and HGNC group status.",
        18,
        SLATE,
    )
    text(
        54,
        1056,
        f"The other {fixed['outside_subset']} targets have no alternate assignment "
        "after matching experiment sets.",
        18,
        SLATE,
    )
    return "\n".join([*parts, "</svg>", ""])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    try:
        local_root = private_path(args.root)
        local_out = private_path(args.out)
    except (ValueError, OSError) as error:
        parser.error(str(error))
    check(not local_out.is_symlink(), "Choose a fresh output path")
    root, out = local_root.resolve(), local_out.resolve()
    check(not out.is_relative_to(Path(__file__).resolve().parents[3]), "Output inside checkout")
    check(not out.is_relative_to(root), "Output inside inputs")
    data = collect(root)
    figure = svg(data)
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    (out / "sensitivity.svg").write_text(figure, encoding="utf-8")
    (out / "summary.json").write_text(
        json.dumps(data, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
