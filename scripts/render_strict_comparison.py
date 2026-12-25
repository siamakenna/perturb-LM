"""Render the public historical CPJUMP1 estimates. Run with --check to detect drift."""

import argparse
import csv
import math
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import NamedTuple

DOCS = Path(__file__).resolve().parents[1] / "docs"
SOURCE = DOCS / "data/strict_comparator_primary_2026-09-12.csv"
OUTPUT = DOCS / "benchmark/strict-comparison.svg"

# Group by candidate representation and alignment. Keep encoder order fixed across groups.
GROUPS = (
    (
        "Candidate metadata",
        "Lexical matching",
        "#0F766E",
        (("TF-IDF", "TF-IDF"),),
    ),
    (
        "Measured morphology profiles",
        "Projection fitted on training data",
        "#365F8D",
        (
            ("BiomedBERT", "Projected BiomedBERT"),
            ("BioLORD-2023", "BioLORD-2023, train-only projection"),
            ("MedCPT", "MedCPT, train-only projection"),
        ),
    ),
    (
        "Measured morphology profiles",
        "Unaligned text embeddings",
        "#365F8D",
        (
            ("BiomedBERT", "BiomedBERT"),
            ("BioLORD-2023", "BioLORD-2023, unaligned"),
            ("MedCPT", "MedCPT, unaligned"),
        ),
    ),
    (
        "Image embeddings",
        "Pooling within each well",
        "#5647B5",
        (
            ("CellCLIP · mean", "CellCLIP M0, WELL_MEAN"),
            ("CellCLIP · attention", "CellCLIP M0, WELL_ATTENTION"),
        ),
    ),
)
INK, MUTED = "#142136", "#47566B"
LEFT, RIGHT, LIMIT = 264, 706, 0.20
COLUMNS = [
    "method",
    "condition",
    "mAP",
    "ci95_low",
    "ci95_high",
    "n_total_queries",
    "n_evaluable_queries",
]


class Estimate(NamedTuple):
    mean: float
    low: float
    high: float


def read_estimates(path: Path) -> dict[str, Estimate]:
    """Reject a changed condition, query population, method set or off-scale interval."""
    estimates = {}
    with path.open(newline="", encoding="utf-8") as file:
        rows = csv.DictReader(file, strict=True)
        if rows.fieldnames != COLUMNS:
            raise ValueError("Unexpected strict comparison schema")
        for row in rows:
            if None in row or None in row.values():
                raise ValueError("Incomplete or extra fields")
            name = row["method"]
            support = row["condition"], row["n_total_queries"], row["n_evaluable_queries"]
            if name in estimates or support != ("M0", "1079", "180"):
                raise ValueError("Duplicate method or inconsistent strict M0 population")
            result = Estimate(float(row["mAP"]), float(row["ci95_low"]), float(row["ci95_high"]))
            if not all(map(math.isfinite, result)) or not (
                0 <= result.low <= result.mean <= result.high <= LIMIT
            ):
                raise ValueError("Invalid or off-scale estimate or interval")
            estimates[name] = result
    if estimates.keys() != {key for *_, methods in GROUPS for _, key in methods}:
        raise ValueError("Expected all nine historical methods exactly once")
    return estimates


def point(value: float) -> str:
    return f"{LEFT + value * (RIGHT - LEFT) / LIMIT:.3f}"


def label(parent, x, y, value, size=18, color=INK, *, bold=False, anchor="start", numeric=False):
    node = ET.SubElement(
        parent,
        "text",
        x=str(x),
        y=str(y),
        fill=color,
        **{"text-anchor": anchor, "font-size": str(size)},
    )
    if bold:
        node.set("font-weight", "700")
    if numeric:
        node.set("font-family", "Menlo, Consolas, 'Liberation Mono', monospace")
    node.text = value


def draw_row(panel, y, name, key, value, color):
    row = ET.SubElement(panel, "g", {"class": "estimate"})
    mean, low, high = value
    ET.SubElement(row, "title").text = f"{key} — mAP {mean:.6f}, 95% CI {low:.6f} to {high:.6f}"
    label(row, 36, y + 6, name, 19)
    line = ET.SubElement(row, "g", stroke=color, **{"stroke-width": "2.5"})
    ET.SubElement(line, "line", x1=point(low), x2=point(high), y1=str(y), y2=str(y))
    for bound in (low, high):
        ET.SubElement(line, "line", x1=point(bound), x2=point(bound), y1=str(y - 5), y2=str(y + 5))
    ET.SubElement(row, "circle", cx=point(mean), cy=str(y), r="4.8", fill=color)
    label(row, 822, y + 6, f"{mean:.6f}", 18, bold=True, numeric=True, anchor="end")
    label(row, 1068, y + 6, f"[{low:.6f}, {high:.6f}]", 18, numeric=True, anchor="end")


def render(source: Path = SOURCE) -> bytes:
    estimates = read_estimates(source)
    svg = ET.Element(
        "svg",
        xmlns="http://www.w3.org/2000/svg",
        width="1100",
        height="748",
        viewBox="0 0 1100 748",
        role="img",
        **{"aria-labelledby": "title desc", "font-family": "Arial, Helvetica, sans-serif"},
    )
    ET.SubElement(svg, "title", id="title").text = "Strict retrieval on CPJUMP1, gene-aware M0"
    description = ET.SubElement(svg, "desc", id="desc")
    summary = [
        "Historical mean average precision with reported 95% confidence intervals.",
        "180 of 1,079 queries were evaluable after same-plate and same-well exclusions.",
        "Each dot shows the mean on a linear axis from zero to 0.20.",
    ]
    ET.SubElement(svg, "rect", width="1100", height="748", fill="white")
    label(svg, 30, 48, "Strict retrieval on CPJUMP1", 33, bold=True)
    label(
        svg,
        30,
        81,
        "Gene-aware M0 queries   ·   Held-out plates   ·   Exact treatment match",
        20,
        MUTED,
    )
    label(svg, 36, 124, "Method", 17, MUTED, bold=True)
    label(
        svg,
        (LEFT + RIGHT) // 2,
        124,
        "Mean average precision",
        17,
        MUTED,
        bold=True,
        anchor="middle",
    )
    label(svg, 822, 124, "mAP", 17, MUTED, bold=True, anchor="end")
    label(svg, 1068, 124, "95% confidence interval", 17, MUTED, bold=True, anchor="end")

    y = 140
    for candidate, detail, color, methods in GROUPS:
        panel = ET.SubElement(svg, "g", {"class": "panel"})
        summary.append(f"{candidate}. {detail}.")
        ET.SubElement(panel, "rect", x="24", y=str(y), width="1052", height="34", fill="#F7F4EE")
        ET.SubElement(panel, "rect", x="24", y=str(y), width="5", height="34", fill=color)
        label(panel, 39, y + 23, candidate, 18, color, bold=True)
        label(panel, 1068, y + 23, detail, 17, MUTED, anchor="end")
        y += 34
        for tick in range(5):
            x = point(tick * LIMIT / 4)
            ET.SubElement(
                panel,
                "line",
                x1=x,
                x2=x,
                y1=str(y),
                y2=str(y + 38 * len(methods)),
                stroke="#8B9EAE" if tick == 0 else "#DFE1E4",
            )
        for name, key in methods:
            result = estimates[key]
            draw_row(panel, y + 19, name, key, result, color)
            summary.append(f"{name} {result.mean:.6f} ({result.low:.6f} to {result.high:.6f}).")
            y += 38
        y += 6

    description.text = " ".join(summary)
    for tick in range(5):
        value = tick * LIMIT / 4
        label(svg, point(value), y + 15, f"{value:.2f}", 17, MUTED, anchor="middle")
    ET.SubElement(svg, "line", x1="24", x2="1076", y1="677", y2="677", stroke="#C5D2DD")
    label(
        svg,
        30,
        705,
        "180/1,079 queries were evaluable after same-plate and same-well exclusions.",
        18,
        bold=True,
    )
    label(
        svg,
        30,
        731,
        "The candidate representations differ across groups. Intervals describe "
        "individual estimates.",
        17,
        MUTED,
    )
    ET.indent(svg)
    return ET.tostring(svg, encoding="utf-8", xml_declaration=True) + b"\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Fail if the SVG is absent or stale")
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    data = render()
    if args.check:
        if not args.output.is_file() or args.output.read_bytes() != data:
            parser.error(
                "Missing or stale figure. Regenerate with scripts/render_strict_comparison.py"
            )
    else:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_bytes(data)


if __name__ == "__main__":
    main()
