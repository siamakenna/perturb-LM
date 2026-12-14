import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("matplotlib")

from perturb_lm.demo import DemoTextEncoder, make_demo_profiles, make_demo_world  # noqa: E402
from perturb_lm.modeling.phase3c_matrix import MatrixConfig, run_matrix  # noqa: E402
from perturb_lm.ops.tracking import load_runs  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def demo_run(tmp_path_factory):
    world = make_demo_world(n_genes=16, seed=3)
    profiles, features = make_demo_profiles(world, n_features=24, n_plates=8, seed=3)
    encoder = DemoTextEncoder(world)
    base = tmp_path_factory.mktemp("outputs")
    config = MatrixConfig(
        encoders=[{"name": "fake"}],
        splits=["held_out_plate", "held_out_gene"],
        seeds=[0, 1],
        bootstrap_samples=300,
        bootstrap_units=["query"],
        tune=True,
        tuning_grids={
            "pls": {"n_components": [2, 4]},
            "cca": {"n_components": [2]},
            "contrastive": {
                "epochs": [10],
                "learning_rate": [0.05],
                "temperature": [0.1],
                "hidden_dim": [8],
            },
            "gbm": {
                "learning_rate": [0.1],
                "max_iter": [10],
                "max_leaf_nodes": [7],
                "components": [3],
            },
        },
        tracking={"backend": "local", "root": str(base / "tracking"), "experiment": "t"},
        report=True,
        watermark="SYNTHETIC DEMO",
    )
    config.validate()
    out = base / "outputs" / "run"
    gene_text = {g: encoder.encode([f"{g} crispr"])[0] for g in world.genes}
    gene_morph = {
        g: v.to_numpy()
        for g, v in profiles[features].groupby(profiles["Metadata_gene"]).mean().iterrows()
    }
    run_matrix(
        config,
        profiles,
        out_dir=out,
        embedding_cache_dir=base / "cache",
        feature_columns=features,
        encoder_factory=lambda spec, seed: (encoder, {"model_name": "demo"}),
        data_manifest={"aggregate_sha256": "abc", "file_count": 0, "total_bytes": 0},
        report_kwargs={"gene_text": gene_text, "gene_morph": gene_morph},
        log=lambda message: None,
    )
    return out, base


def test_report_stage_writes_html_with_all_sections(demo_run):
    out, _ = demo_run
    html = (out / "validation_report.html").read_text()
    for section in (
        "1. Scope",
        "2. Provenance",
        "3. Results with uncertainty",
        "4. Comparisons",
        "5. Model selection",
        "7. Figures",
        "9. Pre-reporting checklist",
        "10. Sign-off",
    ):
        assert section in html
    assert "SYNTHETIC DEMO" in html
    assert html.count("data:image/png;base64") >= 8


def test_plot_catalog_has_every_folder(demo_run):
    out, _ = demo_run
    folders = {p.name for p in (out / "plots").iterdir() if p.is_dir()}
    for folder in (
        "01_coverage_performance_frontier",
        "02_text_morphology_similarity",
        "03_target_rank_distribution",
        "04_forest_paired_differences",
        "05_per_gene_waterfall",
        "06_plate_map_heatmaps",
        "07_leakage_breakdown",
        "08_model_selection",
    ):
        assert folder in folders
        assert list((out / "plots" / folder).glob("*.png"))


def test_tracking_and_provenance_files(demo_run):
    out, base = demo_run
    runs = load_runs(base / "tracking", "t")
    assert len(runs) == 4
    assert (runs["tag.data_manifest_sha256"] == "abc").all()
    for name in ("environment.json", "data_manifest.json", "model_manifests.json"):
        assert (out / name).exists()


def test_golden_check_passes_on_itself_and_catches_drift(demo_run, tmp_path):
    out, _ = demo_run
    golden = tmp_path / "golden.csv"
    script = ROOT / "scripts" / "check_golden.py"
    subprocess.run(
        [sys.executable, script, out, golden, "--update"], check=True, capture_output=True
    )
    ok = subprocess.run([sys.executable, script, out, golden], capture_output=True, text=True)
    assert ok.returncode == 0, ok.stdout
    text = golden.read_text().splitlines()
    header, first = text[0], text[1].rsplit(",", 1)
    golden.write_text("\n".join([header, f"{first[0]},{float(first[1]) + 0.01}", *text[2:]]) + "\n")
    bad = subprocess.run([sys.executable, script, out, golden], capture_output=True, text=True)
    assert bad.returncode == 1 and "MOVED" in bad.stdout
