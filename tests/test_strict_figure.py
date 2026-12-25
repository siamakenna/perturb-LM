"""Protect the historical public intervals, scale and candidate labels."""

import csv
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/render_strict_comparison.py"
CSV = ROOT / "docs/data/strict_comparator_primary_2026-09-12.csv"
SVG = ROOT / "docs/benchmark/strict-comparison.svg"
NS = "{http://www.w3.org/2000/svg}"


def test_reproducible_offline_from_any_directory(tmp_path):
    args = [sys.executable, str(SCRIPT), "--output", str(tmp_path / "plot.svg")]
    subprocess.run(args, cwd=tmp_path, check=True)
    assert (tmp_path / "plot.svg").read_bytes() == SVG.read_bytes()
    subprocess.run([*args, "--check"], cwd=tmp_path, check=True)
    (tmp_path / "plot.svg").write_text("stale", encoding="utf-8")
    assert subprocess.run([*args, "--check"], cwd=tmp_path).returncode != 0


def test_all_public_estimates_and_endpoints_on_one_linear_scale():
    svg = ET.parse(SVG).getroot()
    assert svg.get("role") == "img"
    assert svg.get("aria-labelledby") == "title desc"
    desc = svg.findtext(NS + "desc")
    assert "180 of 1,079 queries" in desc
    assert "180/1,079" in "".join(svg.itertext())
    assert all(node.tag.startswith(NS) for node in svg.iter())
    assert not any(
        node.tag in {NS + "image", NS + "script", NS + "foreignObject"} for node in svg.iter()
    )
    ticks = {t.text: float(t.get("x")) for t in svg.findall(NS + "text")}
    x0, x1 = ticks["0.00"], ticks["0.20"]
    assert x1 > x0
    assert ticks["0.10"] == pytest.approx((x0 + x1) / 2)

    def scaled(value):
        return x0 + float(value) / 0.2 * (x1 - x0)

    with CSV.open(encoding="utf-8", newline="") as file:
        expected = {item["method"]: item for item in csv.DictReader(file)}
    panels = svg.findall(f"{NS}g[@class='panel']")
    assert [p.findtext(NS + "text") for p in panels] == [
        "Candidate metadata",
        "Measured morphology profiles",
        "Measured morphology profiles",
        "Image embeddings",
    ]
    assert [len(p.findall(f"{NS}g[@class='estimate']")) for p in panels] == [1, 3, 3, 2]
    for panel in panels:
        for row in panel.findall(f"{NS}g[@class='estimate']"):
            method = row.findtext(NS + "title").split(" — ")[0]
            entry = expected.pop(method)
            mean, low, high = (float(entry[k]) for k in ("mAP", "ci95_low", "ci95_high"))
            assert [t.text for t in row.findall(NS + "text")][1:] == [
                f"{mean:.6f}",
                f"[{low:.6f}, {high:.6f}]",
            ]
            assert f"{mean:.6f}" in desc
            dot = row.find(NS + "circle")
            line = row.find(f"{NS}g/{NS}line")
            assert float(dot.get("cx")) == pytest.approx(scaled(mean), abs=0.00051)
            assert float(line.get("x1")) == pytest.approx(scaled(low), abs=0.00051)
            assert float(line.get("x2")) == pytest.approx(scaled(high), abs=0.00051)
            assert dot.get("cy") == line.get("y1") == line.get("y2")
    assert not expected


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("M0,", "M1,"),
        ("1079,180", "1079,179"),
        ("TF-IDF,", "BiomedBERT,"),
        ("0.157407407407407", "nan"),
        ("0.179732510288066", "0.21"),
    ],
)
def test_frozen_population_method_set_and_interval_checks(tmp_path, before, after):
    # Exercise the script with a disposable copy of the data, leaving the public CSV untouched.
    script = tmp_path / "scripts" / SCRIPT.name
    source = tmp_path / "docs/data" / CSV.name
    script.parent.mkdir()
    source.parent.mkdir(parents=True)
    script.write_bytes(SCRIPT.read_bytes())
    original = CSV.read_text(encoding="utf-8")
    assert before in original
    source.write_text(original.replace(before, after, 1), encoding="utf-8")
    output = tmp_path / "plot.svg"
    result = subprocess.run(
        [sys.executable, str(script), "--output", str(output)], capture_output=True
    )
    assert result.returncode != 0 and b"ValueError" in result.stderr
    assert not output.exists()
