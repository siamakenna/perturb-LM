#!/usr/bin/env python3
"""Numeric regression guard: compare a run's headline numbers with a golden file.

  python scripts/check_golden.py RUN_DIR GOLDEN_CSV [--update] [--tolerance 1e-4]

Compares mean point estimates of the headline metrics (query bootstrap unit) per
encoder, split, and mode. Fails if any value moved by more than the tolerance,
or if a row appeared or disappeared. ``--update`` rewrites the golden file
(do this only for an intended change, and say why in the commit message).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

HEADLINE = ["average_precision", "hit_at_10", "ndcg_at_10", "gene_hit_at_10"]
KEYS = ["encoder", "split", "mode", "metric"]


def headline(run_dir: Path) -> pd.DataFrame:
    table = pd.read_csv(run_dir / "matrix_aggregated_summary.csv")
    table = table[
        (table["comparison"] == "point_estimate")
        & (table["metric"].isin(HEADLINE))
        & (table["bootstrap_unit"] == "query")
    ]
    return table[[*KEYS, "mean_estimate"]].sort_values(KEYS).reset_index(drop=True)


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("run_dir", type=Path)
    parser.add_argument("golden", type=Path)
    parser.add_argument("--update", action="store_true")
    parser.add_argument("--tolerance", type=float, default=1e-4)
    args = parser.parse_args()
    current = headline(args.run_dir)
    if args.update:
        args.golden.parent.mkdir(parents=True, exist_ok=True)
        current.to_csv(args.golden, index=False, float_format="%.10f")
        print(f"Updated {args.golden} ({len(current)} rows)")
        return 0
    golden = pd.read_csv(args.golden)
    merged = golden.merge(
        current, on=KEYS, how="outer", suffixes=("_golden", "_current"), indicator=True
    )
    problems = merged[merged["_merge"] != "both"]
    both = merged[merged["_merge"] == "both"]
    moved = both[
        (both["mean_estimate_golden"] - both["mean_estimate_current"]).abs() > args.tolerance
    ]
    for _, row in problems.iterrows():
        print(f"ROW {row['_merge']}: {row['encoder']} {row['split']} {row['mode']} {row['metric']}")
    for _, row in moved.iterrows():
        print(
            f"MOVED: {row['split']} {row['mode']} {row['metric']}: "
            f"{row['mean_estimate_golden']:.6f} -> {row['mean_estimate_current']:.6f}"
        )
    if len(problems) or len(moved):
        print("Golden check FAILED.")
        return 1
    print(f"Golden check passed ({len(both)} values within {args.tolerance}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
