"""Exercise the diagnostic report with synthetic pooled data only."""

import importlib.util
import json
from pathlib import Path
from xml.etree import ElementTree

import pytest

spec = importlib.util.spec_from_file_location(
    "sensitivity_report", Path(__file__).with_name("report.py")
)
report = importlib.util.module_from_spec(spec)
spec.loader.exec_module(report)


@pytest.fixture
def tables(tmp_path, monkeypatch):
    tmp_path.chmod(0o700)
    monkeypatch.chdir(tmp_path.resolve())
    monkeypatch.setenv("PERTURBLM_WORKSPACE", "cwd")
    root = tmp_path / "inputs"
    root.mkdir()
    marker = {
        "matching_only": False,
        "refits_completed": True,
        "scored": 10,
        "queries_with_wording_partner": 4,
        "unused": "never-echo-this",
    }
    (root / "completed.json").write_text(json.dumps(marker))
    rows = ["arm\tfold\tstatus\tn\tremoved_training_genes\tfunction\tlength\tconstant"]
    for status, n in (("all", 10), ("affected", 4)):
        rows.append(f"full\tall\t{status}\t{n}\t0\t0.7123456789123456\t0.2\t0.3")
        for kind, k in (("group", 8), ("text", 5)):
            rows.append(f"{kind}_removed\tall\t{status}\t{n}\t{k}\t0.4\t0.2\t0.3")
            for seed, score in zip(report.SEEDS, [0.3, 0.6, 0.9], strict=True):
                rows.append(f"{kind}_size_{seed}\tall\t{status}\t{n}\t{k}\t{score}\t0.2\t0.3")
    (root / "deletions.tsv").write_text("\n".join(rows) + "\n")
    (root / "designs.tsv").write_text(
        "mask\tfactors\tfold\tpopulation\tmethod\tn\tswappable\tobserved\texact_expectation\tgap\n"
        f"15\t{report.FACTORS}\tall\tstrict\tfunction\t6\t6\t0.4\t0.3\t0.1\n"
        f"31\t{report.FACTORS}+experiment_set\tall\tstrict\tfunction\t6\t6\t0.4\t0.5\t-0.1\n"
    )
    with (root / "designs.tsv").open("a") as handle:
        for method, score, gap in (
            ("function", 0.7123456789123456, -0.06),
            ("length", 0.2, 0),
            ("constant", 0.3, 0),
        ):
            handle.write(
                f"31\t{report.FACTORS}+experiment_set\tall\tall\t{method}\t10\t6\t"
                f"{score}\t{score - gap}\t{gap}\n"
            )
    return root


def test_report_is_deterministic_aggregate_only(tables, tmp_path):
    paths = [tmp_path / "first", tmp_path / "second"]
    for out in paths:
        report.main(["--root", str(tables), "--out", str(out)])
        assert {f.name for f in out.iterdir()} == {"summary.json", "sensitivity.svg"}
    for file in paths[0].iterdir():
        assert file.read_bytes() == (paths[1] / file.name).read_bytes()
        assert "never-echo-this" not in file.read_text()
    summary = json.loads((paths[0] / "summary.json").read_text())
    assert summary["all"]["full"]["function"] == 0.7123456789123456
    assert summary["wording_overlap"]["text"]["control_mean"]["function"] == pytest.approx(0.6)
    assert summary["all"]["group"]["function_minus_control"] == pytest.approx(-0.2)
    assert summary["assignment"]["outside_subset"] == 4
    labels = list(ElementTree.parse(paths[0] / "sensitivity.svg").getroot().itertext())
    assert "+0.10000" in labels and "-0.10000" in labels
    with pytest.raises(FileExistsError):
        report.main(["--root", str(tables), "--out", str(paths[0])])
    with pytest.raises(ValueError, match="inside"):
        report.main(["--root", str(tables), "--out", str(tables / "report")])


@pytest.mark.parametrize(
    "name,old,new",
    [
        ("completed.json", '"matching_only": false', '"matching_only": true'),
        ("completed.json", '"refits_completed": true', '"refits_completed": false'),
        ("deletions.tsv", "0.7123456789123456", "nan"),
        ("deletions.tsv", "group_removed", "text_removed"),
        ("deletions.tsv", "\t8\t0.4", "\t7\t0.4"),
        ("designs.tsv", "6\t6\t0.4\t0.5", "5\t5\t0.4\t0.5"),
        ("designs.tsv", "-0.1", "0.1"),
        ("designs.tsv", "constant\t10\t6", "constant\t10\t5"),
        ("designs.tsv", "length\t10\t6\t0.2", "length\t10\t6\t0.7"),
        ("designs.tsv", "0.5\t-0.1", "0.6\t-0.2"),
    ],
)
def test_inconsistent_inputs_fail_before_writing(tables, name, old, new):
    path = tables / name
    path.write_text(path.read_text().replace(old, new))
    out = tables.parent / "invalid"
    with pytest.raises(ValueError):
        report.main(["--root", str(tables), "--out", str(out)])
    assert not out.exists()


def test_missing_marker_and_duplicate_results(tables):
    designs = tables / "designs.tsv"
    with designs.open("a") as handle:
        handle.write(designs.read_text().splitlines()[1] + "\n")
    with pytest.raises(ValueError, match="duplicate"):
        report.collect(tables)
    (tables / "completed.json").unlink()
    with pytest.raises(FileNotFoundError):
        report.collect(tables)
    with pytest.raises(SystemExit):
        report.main(["--root", str(tables), "--out", str(Path(__file__).parent)])
