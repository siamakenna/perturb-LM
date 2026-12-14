"""Text-to-morphology bridges and nested, grouped hyperparameter tuning.

Every bridge is fit through ``fit_predict`` so tuning and the final fit use
identical code. Tuning is nested inside the outer training partition: training
rows are split into K folds *by the same grouping as the outer split* (plate,
gene, treatment, well, or batch), each candidate configuration is fit on K-1
folds, and retrieval on the held-out fold is scored with the strict scorer
(same candidate filter and relevance rule as the outer evaluation). The
configuration with the best pooled inner mean average precision is refit on the
whole training partition. Test rows are never touched during tuning.
"""

from __future__ import annotations

import itertools
import warnings as warnings_module
from typing import Any

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.exceptions import ConvergenceWarning

from perturb_lm.fastpath import api as fastpath
from perturb_lm.modeling.bayesian_projection import DEFAULT_LAMBDA_GRID, ConjugateNIWProjection
from perturb_lm.sklearn_api.estimators import AlignmentEstimator

BRIDGE_MODES = {
    "frozen_text_embeddings_bayesian_niw_projection": "niw",
    "frozen_text_embeddings_pls_projection": "pls",
    "frozen_text_embeddings_cca_projection": "cca",
    "frozen_text_embeddings_contrastive_projection": "contrastive",
    "frozen_text_embeddings_gradient_boosting_projection": "gbm",
}

DEFAULT_PARAMS: dict[str, dict[str, Any]] = {
    "niw": {"lambda_grid": DEFAULT_LAMBDA_GRID, "hyperprior": "flat"},
    "pls": {"n_components": 16},
    "cca": {"n_components": 8},
    "contrastive": {"epochs": 100, "hidden_dim": 32, "learning_rate": 0.01, "temperature": 0.1},
    "gbm": {
        "components": 32,
        "max_iter": 200,
        "learning_rate": 0.05,
        "max_leaf_nodes": 15,
        "l2_regularization": 1.0,
    },
}

# Kept deliberately small: every configuration is refit K times. The Bayesian
# projection is not grid-tuned because its tightness is already chosen by
# marginal likelihood on the training data.
DEFAULT_TUNING_GRIDS: dict[str, dict[str, list[Any]]] = {
    "pls": {"n_components": [4, 8, 16, 32, 64]},
    "cca": {"n_components": [2, 4, 8, 16]},
    "contrastive": {
        "epochs": [100, 400],
        "learning_rate": [0.01, 0.05],
        "temperature": [0.05, 0.1, 0.2],
        "hidden_dim": [64],
    },
    "gbm": {
        "learning_rate": [0.05, 0.1],
        "max_iter": [200, 400],
        "max_leaf_nodes": [15, 31],
        "components": [32],
    },
}


def expand_grid(grid: dict[str, list[Any]]) -> list[dict[str, Any]]:
    """Cartesian product of a parameter grid, in a deterministic order."""

    keys = sorted(grid)
    combos = itertools.product(*(grid[key] for key in keys))
    return [dict(zip(keys, values, strict=True)) for values in combos]


def fit_predict(
    method: str,
    params: dict[str, Any],
    train_x: np.ndarray,
    train_y: np.ndarray,
    test_x: np.ndarray,
    *,
    train_labels: np.ndarray,
    seed: int,
) -> tuple[np.ndarray, dict[str, Any], list[str]]:
    """Fit one bridge on training rows and predict morphology for ``test_x``."""

    params = {**DEFAULT_PARAMS[method], **params}
    warnings: list[str] = []
    if method == "niw":
        model = ConjugateNIWProjection(
            lambda_grid=tuple(params["lambda_grid"]), hyperprior=params["hyperprior"]
        ).fit(train_x, train_y)
        warnings.extend(model.fit_metadata_["warnings"])
        return model.predict(test_x), dict(model.fit_metadata_), warnings
    if method in {"pls", "cca"}:
        bound = int(min(train_x.shape[0] - 1, train_x.shape[1], train_y.shape[1]))
        n_components = max(1, min(int(params["n_components"]), bound))
        if n_components != int(params["n_components"]):
            warnings.append(
                f"{method}: n_components reduced from {params['n_components']} to "
                f"{n_components} to respect training-matrix rank bounds."
            )
        estimator = AlignmentEstimator(method=method, n_components=n_components, random_state=seed)
        with warnings_module.catch_warnings(record=True) as caught:
            warnings_module.simplefilter("always", ConvergenceWarning)
            estimator.fit(train_x, train_y)
        if any(issubclass(item.category, ConvergenceWarning) for item in caught):
            warnings.append(
                f"{method}: the iterative solver hit its iteration limit; treat as provisional."
            )
        return (
            estimator.predict(test_x),
            {**estimator.state_metadata_, "n_components": n_components},
            warnings,
        )
    if method == "contrastive":
        estimator = AlignmentEstimator(
            method="contrastive_projection",
            random_state=seed,
            epochs=int(params["epochs"]),
            hidden_dim=int(params["hidden_dim"]),
            learning_rate=float(params["learning_rate"]),
            temperature=float(params["temperature"]),
        )
        estimator.fit(train_x, train_y, group_ids=train_labels)
        neural_state = estimator.state_metadata_.get("neural_state") or {}
        return (
            estimator.predict(test_x),
            {
                "method": "contrastive_projection",
                "positives": "training profiles sharing a treatment label",
                **{key: params[key] for key in DEFAULT_PARAMS["contrastive"]},
                "final_loss": neural_state.get("final_loss"),
            },
            warnings,
        )
    if method == "gbm":
        predictions, metadata = gradient_boosting_projection(
            train_x, train_y, test_x, random_state=seed, **params
        )
        return predictions, metadata, warnings
    raise ValueError(f"Unknown bridge method: {method}")


def tune_bridge(
    method: str,
    grid: dict[str, list[Any]],
    *,
    train_x: np.ndarray,
    train_y: np.ndarray,
    train_labels: np.ndarray,
    train_plates: np.ndarray,
    train_wells: np.ndarray,
    inner_groups: np.ndarray,
    retrieval_filter: str,
    folds: int = 3,
    seed: int = 0,
    backend: str = "auto",
    n_threads: int | None = None,
) -> tuple[dict[str, Any], pd.DataFrame]:
    """Nested grouped K-fold search; returns the best parameters and the full table.

    Objective: pooled mean average precision over inner-validation queries that
    have at least one positive after the candidate filter. Ties keep the first
    configuration in grid order. Morphology is re-standardized with each inner
    training fold's mean and standard deviation.
    """

    configs = expand_grid(grid)
    if not configs:
        return {}, pd.DataFrame()
    fold_of = _group_folds(inner_groups, folds=folds, seed=seed)
    rows = []
    for config_index, config in enumerate(configs):
        ap_values: list[np.ndarray] = []
        for fold in range(folds):
            validation = fold_of == fold
            training = ~validation
            if validation.sum() < 2 or training.sum() < 3:
                continue
            if len(np.unique(train_labels[training])) < 2:
                continue
            mean = train_y[training].mean(axis=0)
            scale = train_y[training].std(axis=0)
            scale[scale < 1e-12] = 1.0
            y_train = (train_y[training] - mean) / scale
            y_valid = (train_y[validation] - mean) / scale
            predictions, _, _ = fit_predict(
                method,
                config,
                train_x[training],
                y_train,
                train_x[validation],
                train_labels=train_labels[training],
                seed=seed,
            )
            scores = _cosine(predictions, y_valid)
            frame = pd.DataFrame(
                {
                    "query_id": np.arange(int(validation.sum())).astype(str),
                    "target_label": train_labels[validation],
                    "plate": train_plates[validation],
                    "well": train_wells[validation],
                    "batch": "",
                }
            )
            candidates = frame.rename(columns={"target_label": "treatment"})
            scored = fastpath.score_profile_queries_fast(
                frame,
                candidates,
                scores,
                candidate_labels=train_labels[validation],
                label_column="treatment",
                top_k=[1],
                mode=method,
                retrieval_filter=retrieval_filter,
                backend=backend,
                n_threads=n_threads,
            )
            values = scored.loc[scored["n_positives"] > 0, "average_precision"].to_numpy()
            ap_values.append(values[np.isfinite(values)])
        pooled = np.concatenate(ap_values) if ap_values else np.array([])
        rows.append(
            {
                "config_index": config_index,
                **{f"param_{key}": value for key, value in config.items()},
                "inner_folds_used": len(ap_values),
                "inner_evaluable_queries": int(len(pooled)),
                "inner_mean_average_precision": float(pooled.mean()) if len(pooled) else np.nan,
            }
        )
    table = pd.DataFrame(rows)
    scored_rows = table.dropna(subset=["inner_mean_average_precision"])
    if scored_rows.empty:
        return {}, table
    best = int(scored_rows.sort_values(
        ["inner_mean_average_precision", "config_index"], ascending=[False, True]
    ).iloc[0]["config_index"])  # fmt: skip
    return configs[best], table


def gradient_boosting_projection(
    train_x: np.ndarray,
    train_y: np.ndarray,
    test_x: np.ndarray,
    *,
    components: int = 32,
    max_iter: int = 200,
    learning_rate: float = 0.05,
    max_leaf_nodes: int = 15,
    l2_regularization: float = 1.0,
    random_state: int = 0,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Reduced-rank gradient boosting from text embeddings to morphology.

    1. Principal components of training morphology: Y_c = U D V', keep R columns of V.
    2. One histogram gradient-boosted regressor per component score.
    3. Predictions mapped back: Y_hat = Theta_hat V_R' + training mean.

    Early stopping is off: its random internal validation split would place
    replicate profiles of one treatment on both sides, which is the leakage the
    benchmark is designed to exclude.
    """

    train_x = np.asarray(train_x, dtype=float)
    train_y = np.asarray(train_y, dtype=float)
    y_mean = train_y.mean(axis=0)
    centered = train_y - y_mean
    _, singular_values, right_vectors = np.linalg.svd(centered, full_matrices=False)
    rank = int(min(components, right_vectors.shape[0], train_y.shape[1]))
    loadings = right_vectors[:rank].T
    component_scores = centered @ loadings
    predicted = np.zeros((len(test_x), rank))
    for column in range(rank):
        model = HistGradientBoostingRegressor(
            loss="squared_error",
            max_iter=int(max_iter),
            learning_rate=float(learning_rate),
            max_leaf_nodes=int(max_leaf_nodes),
            l2_regularization=float(l2_regularization),
            early_stopping=False,
            random_state=random_state + column,
        )
        model.fit(train_x, component_scores[:, column])
        predicted[:, column] = model.predict(test_x)
    variance = singular_values**2
    explained = float(variance[:rank].sum() / variance.sum()) if variance.sum() > 0 else 0.0
    return predicted @ loadings.T + y_mean, {
        "method": "reduced_rank_histogram_gradient_boosting",
        "components": rank,
        "train_morphology_variance_explained": explained,
        "max_iter": int(max_iter),
        "learning_rate": float(learning_rate),
        "max_leaf_nodes": int(max_leaf_nodes),
        "l2_regularization": float(l2_regularization),
        "early_stopping": False,
    }


def _group_folds(groups: np.ndarray, *, folds: int, seed: int) -> np.ndarray:
    """Assign whole groups to folds after a seeded shuffle (round-robin)."""

    if folds < 2:
        raise ValueError("Tuning needs at least two inner folds.")
    groups = np.asarray(groups, dtype=str)
    unique = np.array(sorted(set(groups)))
    order = np.random.default_rng(seed + 7919).permutation(len(unique))
    fold_of_group = {unique[index]: position % folds for position, index in enumerate(order)}
    return np.array([fold_of_group[group] for group in groups], dtype=int)


def _cosine(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    a_norm = np.linalg.norm(a, axis=1, keepdims=True)
    b_norm = np.linalg.norm(b, axis=1, keepdims=True)
    a_norm[a_norm == 0] = 1.0
    b_norm[b_norm == 0] = 1.0
    return (a / a_norm) @ (b / b_norm).T
