"""Check aggregate regression targets without exposing private identifiers."""

import csv
import json
import math
import sys
from pathlib import Path


def check(actual, expected):
    if not math.isclose(actual, expected, rel_tol=0, abs_tol=1e-10):
        raise ValueError(f"Replay drift: {actual} versus {expected}")


def load(name):
    return json.loads(Path(name).read_text())


def run(mode):
    if mode == "support":
        x = load("support/summary.json")
        for key, value in [
            ("assignments", 220),
            ("appearances", 32614),
            ("fixed_set_total", 1079),
            ("fixed_set_supported", 180),
            ("fixed_set_treatment_supported", 52),
            ("no_treatment_support", 80),
            ("fixed_set_label_mAP", 0.15740740740740738),
        ]:
            check(x[key], value)
        with open("support/assignments.csv") as f:
            rows = [
                r
                for r in csv.DictReader(f)
                if r["group"] == "all" and r["plates"] == "BR00116993|BR00116998|BR00117000"
            ]
        if len(rows) != 1:
            raise ValueError("Fixed assignment missing or duplicated")
        check(float(rows[0]["removed"]), 0.0474721726222068)
    elif mode == "grouped":
        x = load("grouped/summary.json")
        check(x["folds"], 84)
        check(x["folds_with_treatments"], 50)
        check(x["totals"]["sklearn_ap_checks"], 5226)
        check(x["totals"]["alignment_rank_changes"], 0)
    elif mode in ("fields", "images"):
        x = load("fieldout/fields.json")
        check(x["BBBC002"]["mAP_top1"]["all"][0], 0.7531206318288458)
        check(x["BBBC001"]["mean_absolute_relative_error"], 0.07659731930293916)
        check(x["BBBC002"]["mean_absolute_relative_error"], 0.2662830717079622)
        if mode == "images":
            with open("images/out/instances.csv") as f:
                t = [r for r in csv.DictReader(f) if r["split"] == "test"]
            for k, target in [("4", 24.38), ("8", 5.72)]:
                a = [float(r["ae"]) for r in t if r["mode"] == k]
                check(len(a), 50)
                check(sum(a) / 50, target)
            with open("images/out/summary.csv") as f:
                rows = list(csv.DictReader(f))
            for k, n, target in [
                ("021mechanism", 34, 0.5899395743145743),
                ("repeat", 32, 0.6293650793650793),
            ]:
                (row,) = [
                    r
                    for r in rows
                    if r["task"] == k and r["pool"] == "matched" and r["mode"] == "geometry"
                ]
                check(int(row["attempts"]), n)
                check(int(row["eligible"]), 24)
                check(float(row["map"]), target)
    elif mode == "profiles":
        x = load("validation/language/summary.json")
        check(x["eligible"], 584)
        check(x["genes"], 212)
        check(x["function"], 0.08253770120420266)
        y = load("rx/pooled.json")
        check(y["eligible"], 7756)
        check(y["attempted"], 8309)
        check(y["means"]["CP"], 0.010540175479466727)
        check(y["means"]["OP"], 0.007275407759308182)
        z = load("robustness/summary.json")["assignment"]["five_factors"]
        check(z["gap"]["pooled"], -0.0048003873591378554)
    else:
        raise ValueError(mode)
    print(f"PASS {mode}: selected aggregate checks only")


if __name__ == "__main__":
    run(sys.argv[1])
