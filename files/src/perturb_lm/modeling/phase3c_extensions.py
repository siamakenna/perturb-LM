"""Extensions to the strict Phase 3C text-to-morphology benchmark.

``perturb_lm.modeling.phase3c`` and ``scripts/run_phase3c_alignment.py`` are
checksum-frozen Benchmark V2 references (``tests/fixtures/benchmark_v2/
frozen_reference.json``). This module therefore does not edit them. It imports
their building blocks and calls them in the same order, so the five historical
modes produce identical per-query results (checked in
``tests/test_phase3c_extensions.py``), and adds:

* morphology-only reference modes (training centroids),
* a conjugate Normal-Inverse-Wishart projection with evidence-selected tightness,
* the existing PLS, CCA, and contrastive ``AlignmentEstimator`` methods,
* a ``held_out_gene`` split,
* paired differences against a morphology reference and per-mode availability.

The mathematics is documented in ``docs/tex/strict_path_extensions.tex``.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from sklearn.linear_model import Ridge
from sklearn.metrics.pairwise import cosine_similarity

from perturb_lm.engineering.artifacts import git_metadata
from perturb_lm.fastpath import api as fastpath
from perturb_lm.modeling.bayesian_projection import DEFAULT_LAMBDA_GRID
from perturb_lm.modeling.phase3c import (
    ALLOWED_IDENTIFIER_STRIPPED_QUERY_FIELDS,
    PHASE3C_QUERY_CONDITION_VERSION,
    Phase3CSplit,
    _aggregate_checksum,
    _detect_feature_columns,
    _fixed_random_projection,
    _is_nonempty,
    _public_hash,
    _query_inventory_checksum,
    _tfidf_scores,
    build_identifier_stripped_query_table,
    filter_phase3c_labeled_profiles,
    make_phase3c_split,
    score_profile_queries,
    validate_identifier_stripped_text,
    write_phase3c_public_safe_summary,
)
from perturb_lm.modeling.phase3c_tuning import (
    BRIDGE_MODES,
    DEFAULT_TUNING_GRIDS,
    fit_predict,
    tune_bridge,
)
from perturb_lm.modeling.preprocessing import MorphologyPreprocessor, _validate_ignored_output_path
from perturb_lm.modeling.text_encoder import TextEncoder, validate_embedding_matrix

HISTORICAL_METHODS = (
    "random",
    "shuffled_label",
    "identifier_stripped_tfidf",
    "frozen_text_embeddings_unaligned",
    "frozen_text_embeddings_linear_projection",
)
CENTROID_METHODS = (
    "train_treatment_centroid_morphology",
    "train_query_text_centroid_morphology",
)
ALIGNMENT_METHODS = (
    "frozen_text_embeddings_bayesian_niw_projection",
    "frozen_text_embeddings_pls_projection",
    "frozen_text_embeddings_cca_projection",
    "frozen_text_embeddings_contrastive_projection",
    "frozen_text_embeddings_gradient_boosting_projection",
)
EXTENDED_METHODS = (*HISTORICAL_METHODS, *CENTROID_METHODS, *ALIGNMENT_METHODS)
REFERENCE_MODES = ("identifier_stripped_tfidf", "train_treatment_centroid_morphology")
EXTENDED_SPLIT_TYPES = (
    "held_out_plate",
    "held_out_well",
    "held_out_treatment",
    "held_out_batch",
    "held_out_gene",
)
DEFAULT_TOP_K = [1, 5, 10]
# 1,000 times the frozen runner's 200 draws. More draws reduce Monte Carlo error in
# the percentile endpoints; they do not narrow the interval itself.
DEFAULT_BOOTSTRAP_SAMPLES = 200_000
BOOTSTRAP_CHUNK_SIZE = 20_000


def make_extended_split(
    profiles: pd.DataFrame,
    *,
    split_type: str,
    seed: int = 0,
    treatment_column: str = "treatment",
    gene_column: str = "Metadata_gene",
) -> Phase3CSplit:
    """Frozen splits plus ``held_out_gene``.

    ``held_out_gene`` assigns whole genes (case-folded ``Metadata_gene``) to the
    test partition with the same 25% fraction and seeded shuffle as the frozen
    splits, so no CRISPR guide, ORF, or compound annotated to a test gene
    contributes training rows. Profiles without a gene annotation (for example
    negative controls) always stay in training and are reported in warnings.
    """

    if split_type != "held_out_gene":
        return make_phase3c_split(
            profiles, split_type=split_type, seed=seed, treatment_column=treatment_column
        )
    frame = profiles.copy()
    if gene_column not in frame.columns:
        raise ValueError(f"Missing split column for {split_type}: {gene_column}")
    gene_key = frame[gene_column].map(
        lambda value: str(value).strip().casefold() if _is_nonempty(value) else ""
    )
    annotated = gene_key != ""
    values = sorted(gene_key[annotated].unique())
    if len(values) < 2:
        frame["split"] = "unavailable"
        return Phase3CSplit(
            name=split_type,
            frame=frame,
            warnings=(f"{split_type} is unavailable because fewer than two genes exist.",),
        )
    rng = np.random.default_rng(seed)
    ordered = list(values)
    rng.shuffle(ordered)
    n_test = max(1, int(round(len(ordered) * 0.25)))
    test_genes = set(ordered[:n_test])
    frame["split"] = np.where(gene_key.isin(test_genes), "test", "train")
    warnings: list[str] = []
    n_unannotated = int((~annotated).sum())
    if n_unannotated:
        warnings.append(
            f"held_out_gene kept {n_unannotated} profiles without a {gene_column} "
            "annotation in training; they never appear as test queries."
        )
    train_genes = set(gene_key[(frame["split"] == "train") & annotated])
    if train_genes.intersection(test_genes):
        raise ValueError("Held-out gene split has train/test gene overlap.")
    train_treatments = set(frame.loc[frame["split"] == "train", treatment_column].astype(str))
    test_treatments = set(frame.loc[frame["split"] == "test", treatment_column].astype(str))
    if train_treatments.intersection(test_treatments):
        raise ValueError(
            "Held-out gene split places one treatment label in both partitions; "
            "check gene annotations for treatments with inconsistent genes."
        )
    return Phase3CSplit(name=split_type, frame=frame, warnings=tuple(warnings))


def run_phase3c_extended_alignment(
    profiles: pd.DataFrame,
    *,
    encoder: TextEncoder,
    split_type: str = "held_out_plate",
    retrieval_filter: str = "none",
    seed: int = 0,
    label_column: str = "treatment",
    feature_columns: list[str] | None = None,
    top_k: list[int] | None = None,
    alpha: float = 1.0,
    bootstrap_samples: int = DEFAULT_BOOTSTRAP_SAMPLES,
    methods: list[str] | None = None,
    gene_column: str = "Metadata_gene",
    pls_components: int = 16,
    cca_components: int = 8,
    contrastive_epochs: int = 100,
    contrastive_hidden_dim: int = 32,
    contrastive_learning_rate: float = 0.01,
    contrastive_temperature: float = 0.1,
    niw_lambda_grid: tuple[float, ...] = DEFAULT_LAMBDA_GRID,
    niw_hyperprior: str = "flat",
    gbm_components: int = 32,
    gbm_max_iter: int = 200,
    gbm_learning_rate: float = 0.05,
    gbm_max_leaf_nodes: int = 15,
    gbm_l2_regularization: float = 1.0,
    scoring_backend: str = "auto",
    bootstrap_backend: str = "auto",
    bootstrap_unit: str = "query",
    n_threads: int | None = None,
    tune: bool = False,
    tuning_folds: int = 3,
    tuning_grids: dict[str, dict[str, list[Any]]] | None = None,
    gene_gain: float = 0.5,
    ndcg_k: int = 10,
) -> dict[str, Any]:
    """Run the frozen strict comparison plus the extension modes.

    Every mode shares the split, train-only preprocessing, query inventory,
    candidate filter, relevance rule, and evaluability rule of
    ``run_phase3c_alignment``. ``alpha`` is the historical fixed ridge penalty.

    ``scoring_backend`` is ``"auto"``/``"cpp"``/``"numpy"`` for the fast scorer
    (tested equal to the frozen one) or ``"frozen"`` for the frozen scorer itself.
    ``bootstrap_unit`` is ``"query"`` (the frozen estimand) or
    ``"treatment_cluster"`` (resample whole treatments).

    ``tune=True`` runs nested grouped K-fold tuning inside the training partition,
    grouped like the outer split (see ``phase3c_tuning``). Graded relevance gives
    the target treatment gain 1 and other treatments of the same gene
    ``gene_gain``; graded metrics are reported next to the exact-treatment ones.
    """

    if scoring_backend not in {"frozen", *fastpath.BACKENDS}:
        raise ValueError("scoring_backend must be 'frozen', 'auto', 'cpp', or 'numpy'.")
    if bootstrap_unit not in {"query", "treatment_cluster"}:
        raise ValueError("bootstrap_unit must be 'query' or 'treatment_cluster'.")

    top_k = sorted(set(top_k or DEFAULT_TOP_K))
    methods = list(methods or EXTENDED_METHODS)
    unknown = sorted(set(methods) - set(EXTENDED_METHODS))
    if unknown:
        raise ValueError(f"Unknown Phase 3C methods: {unknown}")
    if "identifier_stripped_tfidf" not in methods:
        methods.insert(0, "identifier_stripped_tfidf")
    if split_type not in EXTENDED_SPLIT_TYPES:
        raise ValueError(f"Unsupported split_type: {split_type}")

    git = git_metadata(repo_root=Path(__file__).resolve().parents[3])
    labeled_profiles, population = filter_phase3c_labeled_profiles(
        profiles, label_column=label_column
    )
    if labeled_profiles.empty:
        raise ValueError("No profiles have non-missing treatment labels.")
    split = make_extended_split(
        labeled_profiles,
        split_type=split_type,
        seed=seed,
        treatment_column=label_column,
        gene_column=gene_column,
    )
    if "test" not in set(split.frame["split"].astype(str)):
        return {
            "split": split_type,
            "retrieval_filter": retrieval_filter,
            "status": "unavailable",
            **git,
            **{key: value for key, value in population.items() if key != "warnings"},
            "warnings": [*population["warnings"], *split.warnings],
        }

    # --- Identical to the frozen runner from here to the historical score matrices ---
    feature_columns = feature_columns or _detect_feature_columns(split.frame)
    if not feature_columns:
        raise ValueError("No morphology feature columns are available.")
    train = split.frame[split.frame["split"] == "train"].reset_index(drop=True)
    test = split.frame[split.frame["split"] == "test"].reset_index(drop=True)
    preprocessor = MorphologyPreprocessor().fit(
        train, feature_columns=feature_columns, fit_split="train"
    )
    train_y = preprocessor.transform(train)
    test_y = preprocessor.transform(test)
    all_queries = build_identifier_stripped_query_table(split.frame, label_column=label_column)
    query_lookup = all_queries.set_index("target_label")["query_text"].astype(str).to_dict()
    train_texts = [query_lookup[str(label)] for label in train[label_column].astype(str)]
    test_queries = test[["profile_id", label_column, "plate", "well", "batch"]].copy()
    test_queries["query_id"] = test_queries["profile_id"].map(
        lambda value: f"profile::{_public_hash(value)}"
    )
    test_queries["query_text"] = [
        query_lookup[str(label)] for label in test[label_column].astype(str)
    ]
    test_queries["target_label"] = test[label_column].astype(str).to_numpy()
    validate_identifier_stripped_text(test_queries, split.frame)

    train_x = encoder.encode(train_texts)
    test_x = encoder.encode(test_queries["query_text"].astype(str).tolist())
    validate_embedding_matrix(train_x, expected_dim=encoder.embedding_dimension)
    validate_embedding_matrix(test_x, expected_dim=encoder.embedding_dimension)

    candidate_texts = [query_lookup[str(label)] for label in test[label_column].astype(str)]
    tfidf_scores = _tfidf_scores(test_queries["query_text"].astype(str).tolist(), candidate_texts)
    rng = np.random.default_rng(seed)
    random_scores = rng.random((len(test_queries), len(test)))
    shuffled_labels = rng.permutation(test[label_column].astype(str).to_numpy())
    unaligned_scores = cosine_similarity(
        _fixed_random_projection(test_x, test_y.shape[1], seed=seed), test_y
    )
    projection = Ridge(alpha=alpha, fit_intercept=True)
    projection.fit(train_x, train_y)
    projected_scores = cosine_similarity(projection.predict(test_x), test_y)
    test_labels = test[label_column].astype(str).to_numpy()
    historical = {
        "random": (random_scores, test_labels),
        "shuffled_label": (tfidf_scores, shuffled_labels),
        "identifier_stripped_tfidf": (tfidf_scores, test_labels),
        "frozen_text_embeddings_unaligned": (unaligned_scores, test_labels),
        "frozen_text_embeddings_linear_projection": (projected_scores, test_labels),
    }
    # --- End of the frozen sequence ---

    split_column = {
        "held_out_plate": "plate",
        "held_out_well": "well",
        "held_out_treatment": label_column,
        "held_out_batch": "batch",
        "held_out_gene": gene_column,
    }[split_type]
    inner_groups = (
        train[split_column].map(lambda v: str(v).strip().casefold() if _is_nonempty(v) else "")
        if split_column in train
        else pd.Series(["all"] * len(train))
    )
    tuning_context = {
        "train_plates": train["plate"].astype(str).to_numpy(),
        "train_wells": train["well"].astype(str).to_numpy(),
        "inner_groups": inner_groups.astype(str).to_numpy(),
        "retrieval_filter": retrieval_filter,
        "folds": tuning_folds,
        "backend": "numpy" if scoring_backend == "frozen" else scoring_backend,
        "n_threads": n_threads,
    }
    bridge_params = {
        "niw": {"lambda_grid": tuple(niw_lambda_grid), "hyperprior": niw_hyperprior},
        "pls": {"n_components": pls_components},
        "cca": {"n_components": cca_components},
        "contrastive": {
            "epochs": contrastive_epochs,
            "hidden_dim": contrastive_hidden_dim,
            "learning_rate": contrastive_learning_rate,
            "temperature": contrastive_temperature,
        },
        "gbm": {
            "components": gbm_components,
            "max_iter": gbm_max_iter,
            "learning_rate": gbm_learning_rate,
            "max_leaf_nodes": gbm_max_leaf_nodes,
            "l2_regularization": gbm_l2_regularization,
        },
    }
    extra_scores, unavailable, fit_metadata, method_warnings = _extension_scores(
        methods,
        train_x=train_x,
        test_x=test_x,
        train_y=train_y,
        test_y=test_y,
        train_labels=train[label_column].astype(str).to_numpy(),
        train_texts=np.asarray(train_texts, dtype=str),
        query_labels=test_queries["target_label"].astype(str).to_numpy(),
        query_texts=test_queries["query_text"].astype(str).to_numpy(),
        seed=seed,
        bridge_params=bridge_params,
        tune=tune,
        tuning_grids=tuning_grids,
        tuning_context=tuning_context,
    )
    modes = {mode: value for mode, value in historical.items() if mode in methods}
    modes.update({mode: (scores, test_labels) for mode, scores in extra_scores.items()})

    label_to_gene = _treatment_gene_map(split.frame, label_column, gene_column)
    frames = []
    for mode, (scores, labels) in modes.items():
        score_kwargs = dict(
            candidate_labels=labels,
            label_column=label_column,
            top_k=top_k,
            mode=mode,
            retrieval_filter=retrieval_filter,
        )
        if scoring_backend == "frozen":
            frame = score_profile_queries(test_queries, test, scores, **score_kwargs)
        else:
            frame = fastpath.score_profile_queries_fast(
                test_queries,
                test,
                scores,
                backend=scoring_backend,
                n_threads=n_threads,
                **score_kwargs,
            )
        graded = fastpath.graded_profile_metrics(
            test_queries,
            test,
            scores,
            candidate_labels=labels,
            label_to_gene=label_to_gene,
            retrieval_filter=retrieval_filter,
            gene_gain=gene_gain,
            ndcg_k=ndcg_k,
            top_k=top_k,
            backend="numpy" if scoring_backend == "frozen" else scoring_backend,
            n_threads=n_threads,
        )
        frame = pd.concat([frame.reset_index(drop=True), graded], axis=1)
        frames.append(_mask_unavailable_queries(frame, unavailable.get(mode)))
    per_query = pd.concat(frames, ignore_index=True)
    query_treatment = dict(
        zip(test_queries["query_id"], test_queries["target_label"].astype(str), strict=True)
    )
    summary = summarize_extended_per_query(
        per_query,
        top_k=top_k,
        ndcg_k=ndcg_k,
        bootstrap_samples=bootstrap_samples,
        backend=bootstrap_backend,
        bootstrap_unit=bootstrap_unit,
        query_treatment=query_treatment,
        n_threads=n_threads,
    )

    reference = per_query[per_query["mode"] == "identifier_stripped_tfidf"]
    positive_counts = reference["n_positives"].astype(int)
    query_count = int(len(reference))
    evaluable = int((positive_counts > 0).sum())
    return {
        "split": split_type,
        "retrieval_filter": retrieval_filter,
        "status": "completed",
        **git,
        **{key: value for key, value in population.items() if key != "warnings"},
        "seed": seed,
        "train_profiles": int(len(train)),
        "test_profiles": int(len(test)),
        "train_treatments": int(train[label_column].nunique(dropna=True)),
        "test_treatments": int(test[label_column].nunique(dropna=True)),
        "feature_count": int(len(preprocessor.feature_columns_)),
        "text_embedding_dimension": int(encoder.embedding_dimension),
        "projection_type": "ridge_regression",
        "regularization_alpha": float(alpha),
        "preprocessing_fit_scope": preprocessor.fit_metadata_["fit_split"],
        "query_condition_version": PHASE3C_QUERY_CONDITION_VERSION,
        "query_model_visible_fields": list(ALLOWED_IDENTIFIER_STRIPPED_QUERY_FIELDS),
        "query_inventory_sha256": _query_inventory_checksum(test_queries),
        "query_count": query_count,
        "evaluable_query_count": evaluable,
        "nonevaluable_query_count": query_count - evaluable,
        "query_coverage": float(evaluable / query_count) if query_count else 0.0,
        "positive_count_histogram": {
            str(int(count)): int(frequency)
            for count, frequency in positive_counts.value_counts().sort_index().items()
        },
        "max_positive_count": int(positive_counts.max()) if len(positive_counts) else 0,
        "graded_relevance": {"same_treatment_gain": 1.0, "same_gene_gain": float(gene_gain)},
        "graded_evaluable_query_count": int((reference["n_relevant_treatments"] > 0).sum()),
        "graded_query_coverage": (
            float((reference["n_relevant_treatments"] > 0).mean()) if query_count else 0.0
        ),
        "tuning": {"enabled": bool(tune), "inner_folds": int(tuning_folds)},
        "per_query": per_query,
        "summary": summary,
        "methods": list(modes),
        "mode_query_availability": {
            mode: float(1.0 - unavailable[mode].mean()) if mode in unavailable else 1.0
            for mode in modes
        },
        "alignment_fit_metadata": fit_metadata,
        "query_treatment": query_treatment,
        "query_metadata": pd.DataFrame(
            {
                "query_id": test_queries["query_id"].to_numpy(),
                "target_label": test_queries["target_label"].astype(str).to_numpy(),
                "gene": [label_to_gene.get(str(t), "") for t in test_queries["target_label"]],
                "pert_type": (
                    test["Metadata_pert_type"].astype(str).to_numpy()
                    if "Metadata_pert_type" in test
                    else ""
                ),
                "plate": test_queries["plate"].astype(str).to_numpy(),
                "well": test_queries["well"].astype(str).to_numpy(),
            }
        ),
        "computation": {
            "scoring_backend": (
                "frozen"
                if scoring_backend == "frozen"
                else fastpath.resolve_backend(scoring_backend)
            ),
            "bootstrap_backend": fastpath.resolve_backend(bootstrap_backend),
            "bootstrap_unit": bootstrap_unit,
            "bootstrap_samples": int(bootstrap_samples),
        },
        "split_checksum": _aggregate_checksum(split.frame, split_column="split"),
        "warnings": [*population["warnings"], *split.warnings, *method_warnings],
    }


def summarize_extended_per_query(
    per_query: pd.DataFrame,
    *,
    top_k: list[int],
    ndcg_k: int = 10,
    bootstrap_samples: int = DEFAULT_BOOTSTRAP_SAMPLES,
    backend: str = "auto",
    bootstrap_unit: str = "query",
    query_treatment: dict[str, str] | None = None,
    n_threads: int | None = None,
) -> pd.DataFrame:
    """Point estimates plus paired differences against each reference mode.

    Percentile bootstrap of the mean, as in the frozen summary, with an added
    ``n_scored_queries`` column (evaluable queries the mode could actually score).
    Each row gets its own seed derived from (mode, comparison, metric), so rows
    do not depend on evaluation order. ``bootstrap_unit="treatment_cluster"``
    resamples whole treatments using ``query_treatment``.
    """

    if bootstrap_unit == "treatment_cluster" and query_treatment is None:
        raise ValueError("treatment_cluster bootstrap needs the query-to-treatment map.")

    def interval(frame: pd.DataFrame, values: np.ndarray, *labels: str, p_value: bool = False):
        keep = np.isfinite(values)
        clusters = None
        if bootstrap_unit == "treatment_cluster":
            clusters = frame["query_id"].map(query_treatment).to_numpy()[keep]
        return fastpath.bootstrap_interval(
            values[keep],
            n_draws=bootstrap_samples,
            seed=fastpath.stable_seed(*labels),
            backend=backend,
            clusters=clusters,
            n_threads=n_threads,
            return_p_value=p_value,
        )

    metric_columns = [
        "average_precision",
        *[f"hit_at_{k}" for k in top_k],
        *[f"recall_at_{k}" for k in top_k],
        "same_plate_at_1",
        "same_well_at_1",
        "same_batch_at_1",
        "same_treatment_at_1",
        f"ndcg_at_{ndcg_k}",
        "ndcg",
        *[f"gene_hit_at_{k}" for k in top_k],
    ]

    def evaluable_mask(frame: pd.DataFrame, metric: str, suffix: str = "") -> pd.Series:
        column = (
            "n_relevant_treatments"
            if metric.startswith(fastpath.GRADED_METRIC_PREFIXES)
            else "n_positives"
        )
        if f"{column}{suffix}" not in frame:
            return pd.Series(False, index=frame.index)
        return frame[f"{column}{suffix}"] > 0

    rows: list[dict[str, object]] = []
    for mode, group in per_query.groupby("mode", sort=False):
        for metric in metric_columns:
            if metric not in group:
                continue
            evaluable = group[evaluable_mask(group, metric)]
            values = evaluable[metric].to_numpy(dtype=float)
            finite = values[np.isfinite(values)]
            estimate, ci_low, ci_high = interval(evaluable, values, mode, "point", metric)
            rows.append(
                {
                    "mode": mode,
                    "comparison": "point_estimate",
                    "metric": metric,
                    "n_total_queries": int(len(group)),
                    "n_evaluable_queries": int(len(evaluable)),
                    "n_scored_queries": int(len(finite)),
                    "estimate": estimate,
                    "ci95_low": ci_low,
                    "ci95_high": ci_high,
                }
            )
    for reference_mode in REFERENCE_MODES:
        reference = per_query[per_query["mode"] == reference_mode]
        if reference.empty:
            continue
        for mode, group in per_query.groupby("mode", sort=False):
            if mode == reference_mode:
                continue
            merged = group.merge(reference, on="query_id", suffixes=("", "_reference"))
            for metric in metric_columns:
                ref_metric = f"{metric}_reference"
                if metric not in merged or ref_metric not in merged:
                    continue
                evaluable = merged[
                    evaluable_mask(merged, metric) & evaluable_mask(merged, metric, "_reference")
                ]
                values = evaluable[metric].to_numpy(dtype=float) - evaluable[
                    ref_metric
                ].to_numpy(dtype=float)
                finite = values[np.isfinite(values)]
                estimate, ci_low, ci_high, p_value = interval(
                    evaluable, values, mode, reference_mode, metric, p_value=True
                )
                rows.append(
                    {
                        "mode": mode,
                        "comparison": f"paired_difference_vs_{reference_mode}",
                        "metric": metric,
                        "n_total_queries": int(len(merged)),
                        "n_evaluable_queries": int(len(evaluable)),
                        "n_scored_queries": int(len(finite)),
                        "estimate": estimate,
                        "ci95_low": ci_low,
                        "ci95_high": ci_high,
                        "p_value_bootstrap": p_value,
                    }
                )
    summary = pd.DataFrame(rows)
    if "p_value_bootstrap" in summary:
        summary["p_value_holm"] = np.nan
        paired = summary["comparison"] != "point_estimate"
        for _, family in summary[paired].groupby(["comparison", "metric"]):
            summary.loc[family.index, "p_value_holm"] = holm_adjust(
                family["p_value_bootstrap"].to_numpy(dtype=float)
            )
    return summary


def holm_adjust(p_values: np.ndarray) -> np.ndarray:
    """Holm step-down adjusted p-values; NaN entries are ignored and kept NaN."""

    p_values = np.asarray(p_values, dtype=float)
    adjusted = np.full_like(p_values, np.nan)
    finite = np.flatnonzero(np.isfinite(p_values))
    if len(finite) == 0:
        return adjusted
    order = finite[np.argsort(p_values[finite], kind="mergesort")]
    m = len(order)
    running = 0.0
    for rank, index in enumerate(order):
        running = max(running, min(1.0, (m - rank) * p_values[index]))
        adjusted[index] = running
    return adjusted


def write_phase3c_extended_summary(result: dict[str, Any], out: Path | str) -> None:
    """Write the frozen aggregate outputs plus an extension manifest (ignored paths only)."""

    path = Path(out)
    _validate_ignored_output_path(path)
    write_phase3c_public_safe_summary(result, path)
    payload = {
        "methods": result.get("methods", []),
        "mode_query_availability": result.get("mode_query_availability", {}),
        "alignment_fit_metadata": result.get("alignment_fit_metadata", {}),
        "reference_modes": list(REFERENCE_MODES),
        "computation": result.get("computation", {}),
        "warnings": result.get("warnings", []),
        "scientific_caution": (
            "Extension modes are proposed benchmark controls. Synthetic outputs are "
            "not biological retrieval evidence."
        ),
    }
    (path / "phase3c_extensions_manifest.json").write_text(
        json.dumps(payload, indent=2, sort_keys=True, default=str) + "\n"
    )


def _extension_scores(
    methods: list[str],
    *,
    train_x: np.ndarray,
    test_x: np.ndarray,
    train_y: np.ndarray,
    test_y: np.ndarray,
    train_labels: np.ndarray,
    train_texts: np.ndarray,
    query_labels: np.ndarray,
    query_texts: np.ndarray,
    seed: int,
    bridge_params: dict[str, dict[str, Any]],
    tune: bool = False,
    tuning_grids: dict[str, dict[str, list[Any]]] | None = None,
    tuning_context: dict[str, Any] | None = None,
) -> tuple[dict[str, np.ndarray], dict[str, np.ndarray], dict[str, Any], list[str]]:
    """Score centroid references and the bridges using training rows only."""

    tuning_grids = tuning_grids if tuning_grids is not None else DEFAULT_TUNING_GRIDS

    scores: dict[str, np.ndarray] = {}
    unavailable: dict[str, np.ndarray] = {}
    metadata: dict[str, Any] = {}
    warnings: list[str] = []

    centroid_keys = {
        "train_treatment_centroid_morphology": (train_labels, query_labels, "treatment"),
        "train_query_text_centroid_morphology": (
            train_texts,
            query_texts,
            "permitted_query_text",
        ),
    }
    for mode, (train_keys, query_keys, key_name) in centroid_keys.items():
        if mode not in methods:
            continue
        mode_scores, missing = train_centroid_scores(train_y, train_keys, query_keys, test_y)
        if missing.all():
            warnings.append(
                f"{mode} was skipped: no test query has training profiles with the same "
                f"{key_name} under this split."
            )
            continue
        scores[mode] = mode_scores
        unavailable[mode] = missing
        metadata[mode] = {"lookup_key": key_name, "query_availability": float(1 - missing.mean())}

    for mode, method in BRIDGE_MODES.items():
        if mode not in methods:
            continue
        params = dict(bridge_params.get(method, {}))
        tuning_record = None
        if tune and method in tuning_grids and tuning_context is not None:
            best, table = tune_bridge(
                method,
                tuning_grids[method],
                train_x=train_x,
                train_y=train_y,
                train_labels=train_labels,
                seed=seed,
                **tuning_context,
            )
            if best:
                params.update(best)
            else:
                warnings.append(f"{mode}: tuning found no evaluable inner fold; defaults kept.")
            tuning_record = {
                "selected": best,
                "grid": table.to_dict(orient="records"),
            }
        predictions, fit_meta, fit_warnings = fit_predict(
            method, params, train_x, train_y, test_x, train_labels=train_labels, seed=seed
        )
        scores[mode] = cosine_similarity(predictions, test_y)
        metadata[mode] = {**fit_meta, "params": _json_safe(params)}
        if tuning_record is not None:
            metadata[mode]["tuning"] = _json_safe(tuning_record)
        warnings.extend(f"{mode}: {w}" for w in fit_warnings)
    return scores, unavailable, metadata, warnings


def vectorized_bootstrap_mean(
    values: np.ndarray,
    rng: np.random.Generator,
    bootstrap_samples: int,
    *,
    chunk_size: int = BOOTSTRAP_CHUNK_SIZE,
) -> tuple[float, float, float]:
    """Percentile bootstrap of a mean, drawn in blocks.

    Same estimand as the frozen ``_bootstrap_mean`` (sample mean, 2.5th and
    97.5th percentiles of B resampled means) without a Python loop per draw.
    """

    finite = np.asarray(values, dtype=float)
    finite = finite[np.isfinite(finite)]
    if len(finite) == 0:
        return np.nan, np.nan, np.nan
    draws = max(int(bootstrap_samples), 1)
    means = np.empty(draws)
    for start in range(0, draws, chunk_size):
        stop = min(start + chunk_size, draws)
        index = rng.integers(0, len(finite), size=(stop - start, len(finite)))
        means[start:stop] = finite[index].mean(axis=1)
    low, high = np.quantile(means, [0.025, 0.975])
    return float(finite.mean()), float(low), float(high)


def train_centroid_scores(
    train_y: np.ndarray,
    train_keys: np.ndarray,
    query_keys: np.ndarray,
    test_y: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    """Cosine similarity between each query's training centroid and every test profile.

    The centroid for key g is the mean of preprocessed training morphology rows
    whose key equals g. Queries whose key has no training rows are flagged.
    """

    train_keys = np.asarray(train_keys, dtype=str)
    query_keys = np.asarray(query_keys, dtype=str)
    unique_keys, inverse = np.unique(train_keys, return_inverse=True)
    sums = np.zeros((len(unique_keys), train_y.shape[1]))
    np.add.at(sums, inverse, train_y)
    counts = np.bincount(inverse, minlength=len(unique_keys)).astype(float)
    centroids = sums / counts[:, None]
    position = {key: index for index, key in enumerate(unique_keys)}
    missing = np.array([key not in position for key in query_keys], dtype=bool)
    query_centroids = np.zeros((len(query_keys), train_y.shape[1]))
    for row, key in enumerate(query_keys):
        if key in position:
            query_centroids[row] = centroids[position[key]]
    scores = np.zeros((len(query_keys), test_y.shape[0]))
    if (~missing).any():
        scores[~missing] = cosine_similarity(query_centroids[~missing], test_y)
    return scores, missing


def _mask_unavailable_queries(frame: pd.DataFrame, missing: np.ndarray | None) -> pd.DataFrame:
    """Set metrics to NaN for queries a mode cannot score, instead of scoring ties."""

    frame = frame.copy()
    frame["mode_available"] = True
    if missing is None or not np.asarray(missing).any():
        return frame
    missing = np.asarray(missing, dtype=bool)
    frame.loc[missing, "mode_available"] = False
    metric_columns = [
        column
        for column in frame.columns
        if column == "average_precision"
        or column.startswith(("hit_at_", "recall_at_", "same_", "ndcg", "gene_hit_at_"))
    ]
    frame.loc[missing, metric_columns] = np.nan
    return frame


def _treatment_gene_map(frame: pd.DataFrame, label_column: str, gene_column: str) -> dict[str, str]:
    """Treatment label -> case-folded gene (first non-empty annotation)."""

    if gene_column not in frame:
        return {}
    mapping: dict[str, str] = {}
    for label, gene in zip(frame[label_column].astype(str), frame[gene_column], strict=True):
        if label not in mapping and _is_nonempty(gene):
            mapping[label] = str(gene).strip().casefold()
    return mapping


def _json_safe(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    if isinstance(value, np.generic):
        return value.item()
    if isinstance(value, float) and not np.isfinite(value):
        return None
    return value
