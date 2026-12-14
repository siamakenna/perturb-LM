"""Experiment tracking with a dependency-free local backend and optional MLflow.

Every run-matrix cell is one tracked run: its parameters (encoder, split, seed,
tuning selections, bootstrap settings), metrics (headline point estimates), tags
(git commit, lockfile hash, data manifest hash), and artifacts (summaries, fit
metadata). The local backend writes plain JSON under ``root/runs/<run_id>/`` and
appends one line per run to ``root/index.jsonl``; ``load_runs`` turns that index
into a table for comparison. ``MLflowTracker`` sends the same calls to MLflow
when the ``tracking`` extra is installed.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import time
from pathlib import Path
from typing import Any, Protocol

import pandas as pd


class Tracker(Protocol):
    def start_run(self, name: str, tags: dict[str, str] | None = None) -> str: ...
    def log_params(self, params: dict[str, Any]) -> None: ...
    def log_metrics(self, metrics: dict[str, float]) -> None: ...
    def log_artifact(self, path: Path | str) -> None: ...
    def end_run(self, status: str = "FINISHED") -> None: ...


class NullTracker:
    """Tracking disabled."""

    def start_run(self, name: str, tags: dict[str, str] | None = None) -> str:
        return ""

    def log_params(self, params: dict[str, Any]) -> None:
        return None

    def log_metrics(self, metrics: dict[str, float]) -> None:
        return None

    def log_artifact(self, path: Path | str) -> None:
        return None

    def end_run(self, status: str = "FINISHED") -> None:
        return None


class LocalTracker:
    """File-based tracker: one directory per run plus an append-only index."""

    def __init__(self, root: Path | str, experiment: str = "default") -> None:
        self.root = Path(root) / experiment
        self.experiment = experiment
        self.root.mkdir(parents=True, exist_ok=True)
        self._run: dict[str, Any] | None = None

    def start_run(self, name: str, tags: dict[str, str] | None = None) -> str:
        if self._run is not None:
            raise RuntimeError("A run is already active; call end_run first.")
        started = time.time()
        run_id = hashlib.sha256(f"{name}|{started}".encode()).hexdigest()[:16]
        directory = self.root / "runs" / run_id
        (directory / "artifacts").mkdir(parents=True, exist_ok=True)
        self._run = {
            "run_id": run_id,
            "name": name,
            "experiment": self.experiment,
            "tags": dict(tags or {}),
            "params": {},
            "metrics": {},
            "artifacts": [],
            "start_time": started,
            "directory": directory,
        }
        return run_id

    def log_params(self, params: dict[str, Any]) -> None:
        self._require().setdefault("params", {}).update(_flatten(params))

    def log_metrics(self, metrics: dict[str, float]) -> None:
        clean = {k: float(v) for k, v in metrics.items() if v is not None and v == v}
        self._require()["metrics"].update(clean)

    def log_artifact(self, path: Path | str) -> None:
        run = self._require()
        source = Path(path)
        if source.is_file():
            shutil.copy2(source, run["directory"] / "artifacts" / source.name)
            run["artifacts"].append(source.name)

    def end_run(self, status: str = "FINISHED") -> None:
        run = self._require()
        record = {key: value for key, value in run.items() if key != "directory"}
        record.update(status=status, end_time=time.time())
        (run["directory"] / "run.json").write_text(json.dumps(record, indent=2, default=str))
        with (self.root / "index.jsonl").open("a") as index:
            index.write(json.dumps(record, default=str) + "\n")
        self._run = None

    def _require(self) -> dict[str, Any]:
        if self._run is None:
            raise RuntimeError("No active run; call start_run first.")
        return self._run


class MLflowTracker:
    """Adapter for MLflow (install with ``pip install -e '.[tracking]'``)."""

    def __init__(self, tracking_uri: str | None = None, experiment: str = "default") -> None:
        import mlflow

        self._mlflow = mlflow
        if tracking_uri:
            mlflow.set_tracking_uri(tracking_uri)
        mlflow.set_experiment(experiment)

    def start_run(self, name: str, tags: dict[str, str] | None = None) -> str:
        run = self._mlflow.start_run(run_name=name, tags=tags or {})
        return run.info.run_id

    def log_params(self, params: dict[str, Any]) -> None:
        flat = _flatten(params)
        self._mlflow.log_params({k: str(v)[:500] for k, v in flat.items()})

    def log_metrics(self, metrics: dict[str, float]) -> None:
        clean = {k: float(v) for k, v in metrics.items() if v is not None and v == v}
        self._mlflow.log_metrics(clean)

    def log_artifact(self, path: Path | str) -> None:
        if Path(path).is_file():
            self._mlflow.log_artifact(str(path))

    def end_run(self, status: str = "FINISHED") -> None:
        self._mlflow.end_run(status=status)


def make_tracker(settings: dict[str, Any] | None) -> Tracker:
    """Build a tracker from config: {"backend": "local"|"mlflow"|"none", ...}."""

    settings = settings or {}
    backend = settings.get("backend", "none")
    experiment = settings.get("experiment", "default")
    if backend == "none":
        return NullTracker()
    if backend == "local":
        return LocalTracker(settings.get("root", "outputs/tracking"), experiment)
    if backend == "mlflow":
        return MLflowTracker(settings.get("tracking_uri"), experiment)
    raise ValueError(f"Unknown tracking backend: {backend}")


def load_runs(root: Path | str, experiment: str = "default") -> pd.DataFrame:
    """One row per tracked run, with params and metrics as columns."""

    index = Path(root) / experiment / "index.jsonl"
    if not index.exists():
        return pd.DataFrame()
    rows = []
    for line in index.read_text().splitlines():
        record = json.loads(line)
        row = {k: record[k] for k in ("run_id", "name", "status", "start_time", "end_time")}
        row.update({f"tag.{k}": v for k, v in record.get("tags", {}).items()})
        row.update({f"param.{k}": v for k, v in record.get("params", {}).items()})
        row.update({f"metric.{k}": v for k, v in record.get("metrics", {}).items()})
        rows.append(row)
    return pd.DataFrame(rows)


def _flatten(values: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    flat: dict[str, Any] = {}
    for key, value in values.items():
        name = f"{prefix}{key}"
        if isinstance(value, dict):
            flat.update(_flatten(value, f"{name}."))
        elif isinstance(value, (list, tuple)):
            flat[name] = json.dumps(value, default=str)
        else:
            flat[name] = value
    return flat
