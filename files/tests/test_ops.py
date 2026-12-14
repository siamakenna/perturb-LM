import json

import numpy as np
import pandas as pd
import pytest

from perturb_lm.ops import drift, tracking, versioning


def test_local_tracker_records_runs_and_loads_them(tmp_path):
    tracker = tracking.LocalTracker(tmp_path, "exp")
    artifact = tmp_path / "summary.csv"
    artifact.write_text("a,b\n1,2\n")
    run_id = tracker.start_run("cell-1", tags={"git_commit": "abc"})
    tracker.log_params({"encoder": "fake", "selected": {"pls": {"n_components": 4}}})
    tracker.log_metrics({"pls.average_precision": 0.25, "bad": float("nan")})
    tracker.log_artifact(artifact)
    tracker.end_run()
    runs = tracking.load_runs(tmp_path, "exp")
    assert runs.loc[0, "run_id"] == run_id
    assert runs.loc[0, "param.selected.pls.n_components"] == 4
    assert runs.loc[0, "metric.pls.average_precision"] == 0.25
    assert "metric.bad" not in runs
    assert (tmp_path / "exp" / "runs" / run_id / "artifacts" / "summary.csv").exists()
    with pytest.raises(RuntimeError):
        tracker.log_metrics({"x": 1.0})


def test_make_tracker_backends(tmp_path):
    assert isinstance(tracking.make_tracker(None), tracking.NullTracker)
    local = tracking.make_tracker({"backend": "local", "root": str(tmp_path)})
    assert isinstance(local, tracking.LocalTracker)
    with pytest.raises(ValueError):
        tracking.make_tracker({"backend": "spreadsheet"})


def test_mlflow_adapter_logs_a_run(tmp_path):
    pytest.importorskip("mlflow")
    tracker = tracking.MLflowTracker(f"sqlite:///{tmp_path / 'mlflow.db'}", "exp")
    tracker.start_run("cell", tags={"split": "held_out_plate"})
    tracker.log_params({"encoder": "fake", "nested": {"k": 3}})
    tracker.log_metrics({"m": 0.5})
    tracker.end_run()
    import mlflow

    runs = mlflow.search_runs(experiment_names=["exp"])
    assert float(runs.loc[0, "metrics.m"]) == 0.5
    assert runs.loc[0, "params.nested.k"] == "3"


def test_manifests_detect_changes(tmp_path):
    data = tmp_path / "data"
    (data / "plate1").mkdir(parents=True)
    (data / "plate1" / "a.csv").write_text("x\n1\n")
    (data / "b.csv").write_text("y\n2\n")
    manifest = versioning.directory_manifest(data, kind="data")
    assert manifest["file_count"] == 2
    assert versioning.verify_manifest(manifest, data) == []
    again = versioning.directory_manifest(data, kind="data")
    assert again["aggregate_sha256"] == manifest["aggregate_sha256"]
    (data / "b.csv").write_text("y\n3\n")
    assert versioning.verify_manifest(manifest, data) == ["changed: b.csv"]
    (data / "plate1" / "a.csv").unlink()
    assert "missing: plate1/a.csv" in versioning.verify_manifest(manifest, data)
    path = tmp_path / "m.json"
    versioning.write_manifest(manifest, path)
    assert json.loads(path.read_text())["version"] == versioning.MANIFEST_VERSION


def test_environment_fingerprint_has_lockfiles_and_packages():
    env = versioning.environment_fingerprint()
    assert env["packages"]["numpy"]
    assert "core.txt" in env["lockfiles"]
    assert env["python"].count(".") == 2


def test_drift_flags_shifted_plates():
    rng = np.random.default_rng(0)
    features = [f"f{i}" for i in range(20)]
    reference = pd.DataFrame(rng.normal(size=(400, 20)), columns=features)
    stable = pd.DataFrame(rng.normal(size=(100, 20)), columns=features).assign(plate="P1")
    shifted = pd.DataFrame(rng.normal(loc=1.0, size=(100, 20)), columns=features).assign(plate="P2")
    report = drift.plate_drift_report(reference, pd.concat([stable, shifted]), features)
    flags = dict(zip(report["plate"], report["plate_flagged"], strict=True))
    assert flags == {"P1": False, "P2": True}
