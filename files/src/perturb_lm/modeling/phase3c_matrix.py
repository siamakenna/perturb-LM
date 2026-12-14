"""Run matrix for the strict extensions: encoders x splits x seeds, with aggregation.

One configuration file describes a full real run. Each cell (encoder, split,
seed) writes its outputs to its own directory and a completion marker, so a
preempted Slurm job resumes where it stopped. After all cells finish, results
are aggregated across seeds:

* within-seed uncertainty: the bootstrap interval of each cell (query sampling);
* between-seed uncertainty: the spread of estimates across seeds (which plates or
  genes were held out, and training randomness);
* a combined interval using Rubin's rules: total variance
  T = W_bar + (1 + 1/S) B, where W_bar is the mean within-seed variance
  (recovered from each 95% interval as ((high - low) / 3.92)^2) and B is the
  between-seed variance of the point estimates.

Text embeddings are cached on disk per encoder identity (model name and
revision), so each distinct text is encoded once across all cells.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from perturb_lm.data.jump import (
    EXPECTED_BATCH,
    add_jump_profile_ids,
    detect_jump_profile_schema,
    load_jump_profile_tables,
)
from perturb_lm.modeling.phase3c import validate_phase3c_qc_population
from perturb_lm.modeling.phase3c_extensions import (
    DEFAULT_BOOTSTRAP_SAMPLES,
    EXTENDED_METHODS,
    EXTENDED_SPLIT_TYPES,
    run_phase3c_extended_alignment,
    summarize_extended_per_query,
    write_phase3c_extended_summary,
)
from perturb_lm.modeling.preprocessing import _validate_ignored_output_path

MATRIX_CONFIG_VERSION = "strict_extensions_matrix_v1"
HEADLINE_METRICS = ("average_precision", "hit_at_10", "ndcg_at_10", "gene_hit_at_10")


@dataclass
class MatrixConfig:
    """Validated run-matrix configuration (see ``configs/extensions``)."""

    encoders: list[dict[str, Any]]
    splits: list[str]
    seeds: list[int]
    retrieval_filter: str = "exclude_same_plate_and_well"
    methods: list[str] | None = None
    bootstrap_samples: int = DEFAULT_BOOTSTRAP_SAMPLES
    bootstrap_units: list[str] = field(default_factory=lambda: ["query", "treatment_cluster"])
    tune: bool = True
    tuning_folds: int = 3
    tuning_grids: dict[str, dict[str, list[Any]]] | None = None
    gene_gain: float = 0.5
    ndcg_k: int = 10
    threads: int | None = None
    scoring_backend: str = "auto"
    bootstrap_backend: str = "auto"
    tracking: dict[str, Any] | None = None
    report: bool = True
    watermark: str | None = None
    version: str = MATRIX_CONFIG_VERSION

    @classmethod
    def from_file(cls, path: Path | str) -> MatrixConfig:
        raw = json.loads(Path(path).read_text())
        raw = _expand_env(raw)
        version = raw.get("version", MATRIX_CONFIG_VERSION)
        if version != MATRIX_CONFIG_VERSION:
            raise ValueError(f"Unsupported matrix config version: {version}")
        known = set(cls.__dataclass_fields__)
        unknown = sorted(set(raw) - known - {"description"})
        if unknown:
            raise ValueError(f"Unknown matrix config keys: {unknown}")
        config = cls(**{key: value for key, value in raw.items() if key in known})
        config.validate()
        return config

    def validate(self) -> None:
        if not self.encoders:
            raise ValueError("At least one encoder is required.")
        for encoder in self.encoders:
            if encoder.get("name") not in {"fake", "biomedbert", "medcpt", "biolord"}:
                raise ValueError(f"Unknown encoder: {encoder.get('name')}")
            if encoder["name"] in {"medcpt", "biolord"} and not encoder.get("model_path"):
                raise ValueError(f"{encoder['name']} requires model_path (a pinned snapshot).")
        bad_splits = sorted(set(self.splits) - set(EXTENDED_SPLIT_TYPES))
        if bad_splits:
            raise ValueError(f"Unknown splits: {bad_splits}")
        if not self.seeds or len(set(self.seeds)) != len(self.seeds):
            raise ValueError("Seeds must be a non-empty list of distinct integers.")
        if self.methods is not None:
            bad = sorted(set(self.methods) - set(EXTENDED_METHODS))
            if bad:
                raise ValueError(f"Unknown methods: {bad}")
        bad_units = sorted(set(self.bootstrap_units) - {"query", "treatment_cluster"})
        if bad_units or not self.bootstrap_units:
            raise ValueError("bootstrap_units must be drawn from query and treatment_cluster.")

    def cells(self) -> list[tuple[dict[str, Any], str, int]]:
        return [
            (encoder, split, seed)
            for encoder in self.encoders
            for split in self.splits
            for seed in self.seeds
        ]


class CachedTextEncoder:
    """Wrap a text encoder with an on-disk cache keyed by encoder identity and text."""

    def __init__(self, encoder: Any, cache_dir: Path | str, identity: dict[str, Any]) -> None:
        self.encoder = encoder
        self.identity = json.dumps(identity, sort_keys=True, default=str)
        digest = hashlib.sha256(self.identity.encode()).hexdigest()[:20]
        self.path = Path(cache_dir) / f"text_embeddings_{digest}.npz"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._cache: dict[str, np.ndarray] = {}
        if self.path.exists():
            with np.load(self.path, allow_pickle=False) as stored:
                if str(stored["identity"].item()) != self.identity:
                    raise ValueError(f"Embedding cache identity mismatch: {self.path}")
                for key, vector in zip(stored["keys"], stored["vectors"], strict=True):
                    self._cache[str(key)] = vector
        self.hits = 0
        self.misses = 0

    @property
    def embedding_dimension(self) -> int:
        return int(self.encoder.embedding_dimension)

    def encode(self, texts: list[str]) -> np.ndarray:
        keys = [hashlib.sha256(text.encode()).hexdigest() for text in texts]
        pending = {k: t for k, t in zip(keys, texts, strict=True) if k not in self._cache}
        missing = sorted(pending.items())
        if missing:
            vectors = np.asarray(self.encoder.encode([text for _, text in missing]), dtype=float)
            for (key, _), vector in zip(missing, vectors, strict=True):
                self._cache[key] = vector
            self._save()
        self.misses += len(missing)
        self.hits += len(texts) - len(missing)
        return np.stack([self._cache[key] for key in keys]) if keys else np.zeros((0, 0))

    def _save(self) -> None:
        keys = np.array(sorted(self._cache))
        vectors = np.stack([self._cache[key] for key in keys])
        temporary = self.path.with_name(self.path.stem + ".working.npz")
        np.savez(temporary, keys=keys, vectors=vectors, identity=np.array(self.identity))
        temporary.replace(self.path)


def build_encoder(spec: dict[str, Any], *, seed: int, batch_size: int = 16, device: str = "auto"):
    """Create an encoder and its identity payload (model name and pinned revision)."""

    name = spec["name"]
    if name == "fake":
        from perturb_lm.modeling.text_encoder import DeterministicFakeTextEncoder

        dimension = int(spec.get("embedding_dimension", 16))
        return (
            DeterministicFakeTextEncoder(seed=seed, embedding_dimension_value=dimension),
            {"model_name": "deterministic_fake_text_encoder", "seed": seed, "dim": dimension},
        )
    if name == "biomedbert":
        from perturb_lm.modeling.text_encoder import BIOMEDBERT_SPEC, FrozenBiomedicalTextEncoder

        cache_dir = spec.get("hf_cache_dir")
        return (
            FrozenBiomedicalTextEncoder(
                batch_size=batch_size,
                device=device,
                cache_dir=Path(cache_dir) if cache_dir else None,
            ),
            dict(BIOMEDBERT_SPEC.__dict__),
        )
    from perturb_lm.modeling.comparator_text_encoder import (
        BIOLORD_SPEC,
        MEDCPT_SPEC,
        BioLORDTextEncoder,
        MedCPTTextEncoder,
    )

    model_path = Path(spec["model_path"])
    if name == "medcpt":
        return (
            MedCPTTextEncoder(model_path, batch_size=batch_size, device=device),
            dict(MEDCPT_SPEC.__dict__),
        )
    return (
        BioLORDTextEncoder(model_path, batch_size=batch_size, device=device),
        dict(BIOLORD_SPEC.__dict__),
    )


def load_strict_profiles(
    data_root: Path | str,
    *,
    profile_files: list[Path] | None = None,
    label_column: str | None = None,
    max_rows: int | None = None,
    validate_population: bool = True,
) -> tuple[pd.DataFrame, dict[str, Any], list[str]]:
    """Load CPJUMP1 profiles exactly as the frozen runner does and normalize column names."""

    profiles, loaded_paths, warnings = load_jump_profile_tables(
        data_root, profile_files=profile_files, max_rows=max_rows
    )
    population = (
        validate_phase3c_qc_population(profiles, loaded_paths) if validate_population else {}
    )
    schema = detect_jump_profile_schema(profiles)
    indexed = add_jump_profile_ids(profiles, schema)
    label = label_column or (
        schema["likely_perturbation_treatment_columns"][0]
        if schema["likely_perturbation_treatment_columns"]
        else None
    )
    if not label:
        raise ValueError("No treatment label column was detected.")
    rename = {
        label: "treatment",
        schema["likely_plate_column"]: "plate",
        schema["likely_well_column"]: "well",
        schema["likely_batch_column"]: "batch",
    }
    normalized = indexed.rename(
        columns={source: target for source, target in rename.items() if source}
    )
    if "batch" not in normalized.columns:
        normalized["batch"] = "unavailable"
    return normalized, population, warnings


def run_matrix(
    config: MatrixConfig,
    profiles: pd.DataFrame,
    *,
    out_dir: Path | str,
    embedding_cache_dir: Path | str,
    feature_columns: list[str] | None = None,
    batch_size: int = 16,
    device: str = "auto",
    resume: bool = True,
    log=print,
    encoder_factory=None,
    data_manifest: dict[str, Any] | None = None,
    report_kwargs: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run every cell of the matrix, aggregate across seeds, then run the report stage.

    Stages: (1) cells, each tracked as one experiment run; (2) seed aggregation;
    (3) validation report (plots + HTML) when ``config.report`` is true.
    ``encoder_factory(spec, seed) -> (encoder, identity)`` overrides ``build_encoder``
    (used by the synthetic demo). ``data_manifest`` is the content-hash manifest of
    the input files; it is written next to the outputs and its hash tags every run.
    """

    from perturb_lm.ops.tracking import make_tracker
    from perturb_lm.ops.versioning import directory_manifest, environment_fingerprint

    out = Path(out_dir)
    _validate_ignored_output_path(out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "matrix_config.json").write_text(
        json.dumps(config.__dict__, indent=2, sort_keys=True, default=str) + "\n"
    )
    environment = environment_fingerprint()
    (out / "environment.json").write_text(json.dumps(environment, indent=2, sort_keys=True) + "\n")
    if data_manifest is not None:
        (out / "data_manifest.json").write_text(json.dumps(data_manifest, indent=2) + "\n")
    model_manifests = {}
    for spec in config.encoders:
        if spec.get("model_path") and Path(spec["model_path"]).is_dir():
            manifest = directory_manifest(spec["model_path"])
            model_manifests[spec["name"]] = {k: v for k, v in manifest.items() if k != "entries"}
    (out / "model_manifests.json").write_text(json.dumps(model_manifests, indent=2) + "\n")
    tracker = make_tracker(config.tracking)
    base_tags = {
        "git_commit": str(environment.get("git_commit")),
        "lockfiles": json.dumps(environment.get("lockfiles", {}), sort_keys=True)[:250],
        "data_manifest_sha256": str((data_manifest or {}).get("aggregate_sha256")),
        "config_version": config.version,
    }
    summaries = []
    encoders: dict[str, CachedTextEncoder] = {}
    for encoder_spec, split, seed in config.cells():
        name = encoder_spec["name"]
        cell = out / "cells" / name / split / f"seed_{seed}"
        done = cell / "COMPLETE"
        if resume and done.exists():
            log(f"[skip] {name} {split} seed={seed} (complete)")
            summaries.append(pd.read_csv(cell / "summary_all_units.csv"))
            continue
        log(f"[run ] {name} {split} seed={seed}")
        cache_key = name if name != "fake" else f"fake-{seed}"
        if cache_key not in encoders:
            factory = encoder_factory or (
                lambda spec, seed: build_encoder(
                    spec, seed=seed, batch_size=batch_size, device=device
                )
            )
            encoder, identity = factory(encoder_spec, seed)
            encoders[cache_key] = CachedTextEncoder(encoder, embedding_cache_dir, identity)
        result = run_phase3c_extended_alignment(
            profiles,
            encoder=encoders[cache_key],
            split_type=split,
            retrieval_filter=config.retrieval_filter,
            seed=seed,
            feature_columns=feature_columns,
            bootstrap_samples=config.bootstrap_samples,
            methods=config.methods,
            scoring_backend=config.scoring_backend,
            bootstrap_backend=config.bootstrap_backend,
            bootstrap_unit=config.bootstrap_units[0],
            n_threads=config.threads,
            tune=config.tune,
            tuning_folds=config.tuning_folds,
            tuning_grids=config.tuning_grids,
            gene_gain=config.gene_gain,
            ndcg_k=config.ndcg_k,
        )
        cell.mkdir(parents=True, exist_ok=True)
        if result["status"] != "completed":
            status = {"status": result["status"], "warnings": result["warnings"]}
            (cell / "status.json").write_text(json.dumps(status))
            done.write_text("unavailable\n")
            continue
        write_phase3c_extended_summary(result, cell)
        frames = [result["summary"].assign(bootstrap_unit=config.bootstrap_units[0])]
        for unit in config.bootstrap_units[1:]:
            frames.append(
                summarize_extended_per_query(
                    result["per_query"],
                    top_k=[1, 5, 10],
                    ndcg_k=config.ndcg_k,
                    bootstrap_samples=config.bootstrap_samples,
                    backend=config.bootstrap_backend,
                    bootstrap_unit=unit,
                    query_treatment=result["query_treatment"],
                    n_threads=config.threads,
                ).assign(bootstrap_unit=unit)
            )
        cell_summary = pd.concat(frames, ignore_index=True).assign(
            encoder=name,
            split=split,
            seed=seed,
            query_coverage=result["query_coverage"],
            graded_query_coverage=result["graded_query_coverage"],
        )
        cell_summary.to_csv(cell / "summary_all_units.csv", index=False)
        (cell / "fit_metadata.json").write_text(
            json.dumps(result["alignment_fit_metadata"], indent=2, sort_keys=True, default=str)
        )
        result["per_query"].to_csv(cell / "per_query.csv.gz", index=False)
        result["query_metadata"].to_csv(cell / "query_metadata.csv.gz", index=False)
        _track_cell(tracker, base_tags, name, split, seed, config, result, cell, model_manifests)
        done.write_text("complete\n")
        summaries.append(cell_summary)
    if not summaries:
        raise ValueError("No matrix cell produced results.")
    combined = pd.concat(summaries, ignore_index=True)
    combined.to_csv(out / "matrix_cells_summary.csv", index=False)
    aggregated = aggregate_across_seeds(combined)
    aggregated.to_csv(out / "matrix_aggregated_summary.csv", index=False)
    (out / "matrix_report.md").write_text(render_report(aggregated, config))
    if config.report:
        from perturb_lm.ops.report import run_report_stage

        report_path = run_report_stage(
            out, config=config, watermark=config.watermark, log=log, **(report_kwargs or {})
        )
        log(f"Validation report: {report_path}")
    cache_stats = {key: {"hits": enc.hits, "misses": enc.misses} for key, enc in encoders.items()}
    log(f"Embedding cache: {cache_stats}")
    return {"cells": combined, "aggregated": aggregated}


def _track_cell(tracker, base_tags, name, split, seed, config, result, cell, model_manifests):
    """Log one cell as one tracked run: params, headline metrics, tags, artifacts."""

    tracker.start_run(
        f"{name}/{split}/seed_{seed}",
        tags={**base_tags, "encoder": name, "split": split, "seed": str(seed)},
    )
    selections = {
        mode: (meta.get("tuning") or {}).get("selected") or meta.get("params", {})
        for mode, meta in result["alignment_fit_metadata"].items()
        if isinstance(meta, dict)
    }
    tracker.log_params(
        {
            "encoder": name,
            "split": split,
            "seed": seed,
            "retrieval_filter": config.retrieval_filter,
            "bootstrap_samples": config.bootstrap_samples,
            "tune": config.tune,
            "gene_gain": config.gene_gain,
            "selected": selections,
            "model_manifest_sha256": model_manifests.get(name, {}).get("aggregate_sha256"),
        }
    )
    point = result["summary"][result["summary"]["comparison"] == "point_estimate"]
    metrics = {"query_coverage": result["query_coverage"],
               "graded_query_coverage": result["graded_query_coverage"]}  # fmt: skip
    for _, row in point[point["metric"].isin(HEADLINE_METRICS)].iterrows():
        metrics[f"{row['mode']}.{row['metric']}"] = row["estimate"]
    tracker.log_metrics(metrics)
    for artifact in (
        "summary_all_units.csv",
        "fit_metadata.json",
        "phase3c_extensions_manifest.json",
    ):
        tracker.log_artifact(cell / artifact)
    tracker.end_run("FINISHED")


def aggregate_across_seeds(cells: pd.DataFrame) -> pd.DataFrame:
    """Combine per-seed estimates with Rubin's rules.

    For S seeds with point estimates q_s and within-seed variances W_s:
    q_bar = mean(q_s); W_bar = mean(W_s); B = var(q_s, ddof=1);
    T = W_bar + (1 + 1/S) B; combined interval q_bar +/- 1.96 sqrt(T).
    W_s is recovered from each cell's 95% percentile interval as ((hi - lo) / 3.92)^2,
    a normal approximation.
    """

    keys = ["encoder", "split", "bootstrap_unit", "mode", "comparison", "metric"]
    rows = []
    for key, group in cells.dropna(subset=["estimate"]).groupby(keys, sort=False):
        estimates = group["estimate"].to_numpy(dtype=float)
        within = ((group["ci95_high"] - group["ci95_low"]).to_numpy(dtype=float) / 3.92) ** 2
        s = len(estimates)
        q_bar = float(estimates.mean())
        w_bar = float(np.nanmean(within)) if np.isfinite(within).any() else np.nan
        b = float(estimates.var(ddof=1)) if s > 1 else 0.0
        total = w_bar + (1.0 + 1.0 / s) * b if np.isfinite(w_bar) else np.nan
        row = dict(zip(keys, key, strict=True))
        row.update(
            n_seeds=s,
            mean_estimate=q_bar,
            between_seed_sd=float(np.sqrt(b)),
            within_seed_sd=float(np.sqrt(w_bar)) if np.isfinite(w_bar) else np.nan,
            min_estimate=float(estimates.min()),
            max_estimate=float(estimates.max()),
            combined_ci95_low=q_bar - 1.96 * np.sqrt(total) if np.isfinite(total) else np.nan,
            combined_ci95_high=q_bar + 1.96 * np.sqrt(total) if np.isfinite(total) else np.nan,
            mean_n_evaluable=float(group["n_evaluable_queries"].mean()),
            mean_query_coverage=float(group["query_coverage"].mean()),
            mean_graded_query_coverage=float(group["graded_query_coverage"].mean()),
        )
        if "p_value_holm" in group and group["p_value_holm"].notna().any():
            row["seeds_with_holm_p_below_0_05"] = int((group["p_value_holm"] < 0.05).sum())
        rows.append(row)
    return pd.DataFrame(rows)


def render_report(aggregated: pd.DataFrame, config: MatrixConfig) -> str:
    """Markdown summary of headline metrics for the operator."""

    lines = [
        "# Strict extensions run matrix",
        "",
        f"Seeds: {config.seeds}. Bootstrap draws per cell: {config.bootstrap_samples:,}. "
        f"Tuning: {'on' if config.tune else 'off'} ({config.tuning_folds} inner folds). "
        f"Graded relevance: same gene = {config.gene_gain}.",
        "",
        "Combined intervals use Rubin's rules (within-seed bootstrap variance plus "
        "between-seed variance). These are synthetic-free real-data numbers only if the "
        "input was the frozen CPJUMP1 population.",
        "",
    ]
    point = aggregated[aggregated["comparison"] == "point_estimate"]
    for (encoder, split, unit), group in point.groupby(["encoder", "split", "bootstrap_unit"]):
        lines += [f"## {encoder} / {split} / bootstrap unit: {unit}", ""]
        header = "| mode | " + " | ".join(HEADLINE_METRICS) + " |"
        lines += [header, "|" + " --- |" * (len(HEADLINE_METRICS) + 1)]
        for mode, rows in group.groupby("mode", sort=False):
            cells = []
            for metric in HEADLINE_METRICS:
                match = rows[rows["metric"] == metric]
                if match.empty:
                    cells.append("")
                    continue
                r = match.iloc[0]
                cells.append(
                    f"{r.mean_estimate:.4f} [{r.combined_ci95_low:.4f}, {r.combined_ci95_high:.4f}]"
                )
            lines.append(f"| {mode} | " + " | ".join(cells) + " |")
        lines.append("")
    return "\n".join(lines) + "\n"


def _expand_env(value: Any) -> Any:
    if isinstance(value, str):
        return os.path.expandvars(value)
    if isinstance(value, list):
        return [_expand_env(item) for item in value]
    if isinstance(value, dict):
        return {key: _expand_env(item) for key, item in value.items()}
    return value


def default_data_root() -> Path:
    return Path(os.environ.get("PLM_DATA", "data/raw/jump_pilot/profiles")) / EXPECTED_BATCH


def python_version_ok() -> bool:
    return (3, 10) <= sys.version_info[:2] < (3, 13)
