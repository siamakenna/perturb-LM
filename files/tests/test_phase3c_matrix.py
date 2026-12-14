import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from perturb_lm.modeling.phase3c import make_synthetic_phase3c_profiles
from perturb_lm.modeling.phase3c_matrix import (
    CachedTextEncoder,
    MatrixConfig,
    aggregate_across_seeds,
    run_matrix,
)
from perturb_lm.modeling.text_encoder import DeterministicFakeTextEncoder

ROOT = Path(__file__).resolve().parents[1]


def _profiles():
    profiles, features = make_synthetic_phase3c_profiles(
        seed=0, n_treatments=24, replicates_per_treatment=8
    )
    profiles["plate"] = "plate-" + profiles["profile_id"].str.rsplit("-", n=1).str[-1]
    return profiles, features


def _small_config(**overrides):
    base = dict(
        encoders=[{"name": "fake", "embedding_dimension": 12}],
        splits=["held_out_plate", "held_out_gene"],
        seeds=[0, 1],
        bootstrap_samples=300,
        bootstrap_units=["query", "treatment_cluster"],
        tune=True,
        tuning_grids={"pls": {"n_components": [1, 2]}, "cca": {"n_components": [1]},
                      "contrastive": {"epochs": [5], "learning_rate": [0.01],
                                      "temperature": [0.1], "hidden_dim": [8]},
                      "gbm": {"learning_rate": [0.1], "max_iter": [5], "max_leaf_nodes": [7],
                              "components": [2]}},
    )  # fmt: skip
    base.update(overrides)
    config = MatrixConfig(**base)
    config.validate()
    return config


def test_shipped_configs_load_and_expand_environment(monkeypatch):
    monkeypatch.setenv("PLM_CACHE", "/data/someone/cache")
    real = MatrixConfig.from_file(ROOT / "configs/extensions/strict_extensions_v1.json")
    assert real.encoders[1]["model_path"] == "/data/someone/cache/models/medcpt"
    assert len(real.cells()) == 3 * 2 * 5
    smoke = MatrixConfig.from_file(ROOT / "configs/extensions/smoke_fake_encoder.json")
    assert smoke.encoders[0]["name"] == "fake"


def test_config_validation_rejects_bad_inputs(tmp_path):
    with pytest.raises(ValueError, match="model_path"):
        _small_config(encoders=[{"name": "medcpt"}])
    with pytest.raises(ValueError, match="Unknown splits"):
        _small_config(splits=["held_out_moon"])
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"version": "strict_extensions_matrix_v1", "encoders": [],
                               "splits": [], "seeds": [0], "typo_key": 1}))  # fmt: skip
    with pytest.raises(ValueError, match="Unknown matrix config keys"):
        MatrixConfig.from_file(bad)


def test_matrix_runs_resumes_and_aggregates(tmp_path):
    profiles, features = _profiles()
    out = tmp_path / "outputs" / "matrix"
    config = _small_config()
    messages = []
    result = run_matrix(config, profiles, out_dir=out, embedding_cache_dir=tmp_path / "cache",
                        feature_columns=features, log=messages.append)  # fmt: skip
    assert len(list(out.glob("cells/*/*/seed_*/COMPLETE"))) == 4
    aggregated = result["aggregated"]
    assert set(aggregated["bootstrap_unit"]) == {"query", "treatment_cluster"}
    assert (aggregated["n_seeds"] <= 2).all()
    assert (out / "matrix_report.md").read_text().startswith("# Strict extensions run matrix")
    fit = json.loads(
        next(out.glob("cells/fake/held_out_plate/seed_0/fit_metadata.json")).read_text()
    )
    assert "tuning" in fit["frozen_text_embeddings_pls_projection"]

    again = []
    run_matrix(config, profiles, out_dir=out, embedding_cache_dir=tmp_path / "cache",
               feature_columns=features, log=again.append)  # fmt: skip
    assert sum(message.startswith("[skip]") for message in again) == 4


def test_rubin_combination_matches_hand_calculation():
    cells = pd.DataFrame(
        {
            "encoder": "e", "split": "s", "bootstrap_unit": "query", "mode": "m",
            "comparison": "point_estimate", "metric": "average_precision",
            "estimate": [0.10, 0.14, 0.12],
            "ci95_low": [0.10 - 1.96 * 0.02, 0.14 - 1.96 * 0.02, 0.12 - 1.96 * 0.02],
            "ci95_high": [0.10 + 1.96 * 0.02, 0.14 + 1.96 * 0.02, 0.12 + 1.96 * 0.02],
            "n_evaluable_queries": 180, "query_coverage": 0.2, "graded_query_coverage": 0.4,
        }
    )  # fmt: skip
    row = aggregate_across_seeds(cells).iloc[0]
    within = 0.02**2
    between = np.var([0.10, 0.14, 0.12], ddof=1)
    total = within + (1 + 1 / 3) * between
    assert row.mean_estimate == pytest.approx(0.12)
    assert row.between_seed_sd == pytest.approx(np.sqrt(between))
    assert row.within_seed_sd == pytest.approx(0.02)
    assert row.combined_ci95_high - row.combined_ci95_low == pytest.approx(
        2 * 1.96 * np.sqrt(total)
    )


def test_embedding_cache_reuses_vectors_and_checks_identity(tmp_path):
    encoder = DeterministicFakeTextEncoder(seed=0, embedding_dimension_value=6)
    cached = CachedTextEncoder(encoder, tmp_path, {"model_name": "fake", "seed": 0})
    first = cached.encode(["PSMA1 crispr", "TP53 orf", "PSMA1 crispr"])
    assert cached.misses == 2 and cached.hits == 1
    reloaded = CachedTextEncoder(encoder, tmp_path, {"model_name": "fake", "seed": 0})
    second = reloaded.encode(["TP53 orf", "PSMA1 crispr"])
    assert reloaded.misses == 0
    np.testing.assert_allclose(second, first[[1, 0]])
    np.testing.assert_allclose(first[0], encoder.encode(["PSMA1 crispr"])[0])
    reloaded.path.rename(tmp_path / "moved.npz")
    (tmp_path / "moved.npz").rename(
        CachedTextEncoder(encoder, tmp_path, {"model_name": "other"}).path
    )
    with pytest.raises(ValueError, match="identity mismatch"):
        CachedTextEncoder(encoder, tmp_path, {"model_name": "other"})
