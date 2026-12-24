"""Exploratory train-only morphology references; not frozen Benchmark V2 methods."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from perturb_lm.data.jump import CELL_PAINTING_FEATURE_PREFIXES
from perturb_lm.modeling.phase3c import (
    ALLOWED_IDENTIFIER_STRIPPED_QUERY_FIELDS,
    PHASE3C_QUERY_CONDITION_VERSION,
    _aggregate_checksum,
    _detect_feature_columns,
    _is_nonempty,
    _public_hash,
    _query_inventory_checksum,
    _tfidf_scores,
    build_identifier_stripped_query_table,
    filter_phase3c_labeled_profiles,
    make_phase3c_split,
    score_profile_queries,
    validate_identifier_stripped_text,
)
from perturb_lm.modeling.preprocessing import MorphologyPreprocessor

TFIDF_REFERENCE = "identifier_stripped_tfidf"
TREATMENT_REFERENCE = "train_treatment_centroid_morphology"
TEXT_REFERENCE = "train_query_text_centroid_morphology"
MIN_CENTROID_NORM = 1e-12
TOP_K = [1, 5, 10]


@dataclass(frozen=True)
class CentroidScores:
    """Unavailable score rows are NaN, not rankings of tied zero scores."""

    scores: np.ndarray
    availability_reason: tuple[str, ...]
    n_train_profiles: np.ndarray


def _mean_center(rows: np.ndarray) -> np.ndarray:
    """Preserve the ordinary mean; rescale if finite inputs overflow the sum."""

    with np.errstate(over="ignore", invalid="ignore"):
        center = rows.mean(axis=0)
    if np.isfinite(center).all():
        return center
    scale = np.max(np.abs(rows))
    # An overflowing sum requires nonzero finite inputs.
    return (rows / scale).mean(axis=0) * scale


def _unit_candidates(rows: np.ndarray) -> np.ndarray:
    """Normalize finite rows without overflow or underflow in their norms."""

    scale = np.max(np.abs(rows), axis=1, keepdims=True)
    scaled = np.divide(rows, scale, out=np.zeros_like(rows), where=scale > 0)
    norms = np.linalg.norm(scaled, axis=1, keepdims=True)
    # Exactly zero candidate vectors retain the cosine-zero convention.
    return np.divide(scaled, norms, out=np.zeros_like(rows), where=norms > 0)


def centroid_scores(
    train_keys: list[str],
    train_morphology: np.ndarray,
    query_keys: list[str],
    candidate_morphology: np.ndarray,
) -> CentroidScores:
    """Mean training profiles per exact key, then cosine-score eligible queries.

    Inputs are already transformed by a preprocessor fitted on training data.
    Candidate morphology is used only for scoring, never for fitting centroids.
    """

    train = np.asarray(train_morphology, dtype=float)
    candidates = np.asarray(candidate_morphology, dtype=float)
    if (
        train.ndim != 2
        or candidates.ndim != 2
        or train.shape[1] == 0
        or train.shape[1] != candidates.shape[1]
        or len(train) != len(train_keys)
        or len(train) == 0
        or len(candidates) == 0
        or not np.isfinite(train).all()
        or not np.isfinite(candidates).all()
    ):
        raise ValueError("Centroid inputs must be aligned, nonempty, finite morphology matrices.")
    if any(not isinstance(key, str) or not key.strip() for key in [*train_keys, *query_keys]):
        raise ValueError("Centroid keys must be nonempty exact strings.")

    groups: dict[str, list[int]] = {}
    for index, key in enumerate(train_keys):
        groups.setdefault(key, []).append(index)
    centers = {key: _mean_center(train[indices]) for key, indices in groups.items()}
    scores = np.full((len(query_keys), len(candidates)), np.nan)
    reasons: list[str] = []
    counts = np.zeros(len(query_keys), dtype=int)
    available_indices = []
    available_centers = []
    for index, key in enumerate(query_keys):
        if key not in centers:
            reasons.append("missing_training_key")
            continue
        counts[index] = len(groups[key])
        center = centers[key]
        if not np.isfinite(center).all():
            raise ValueError("Nonfinite training centroid.")
        scale = np.max(np.abs(center))
        if scale == 0:
            reasons.append("zero_norm_training_centroid")
            continue
        scaled = center / scale
        norm = np.linalg.norm(scaled)
        # Compare the actual norm without multiplying large magnitudes.
        if scale <= MIN_CENTROID_NORM / norm:
            reasons.append("zero_norm_training_centroid")
            continue
        reasons.append("available")
        available_indices.append(index)
        available_centers.append(scaled / norm)
    if available_indices:
        scores[available_indices] = np.clip(
            np.asarray(available_centers) @ _unit_candidates(candidates).T, -1.0, 1.0
        )
        if not np.isfinite(scores[available_indices]).all():
            raise ValueError("Nonfinite centroid similarity.")
    return CentroidScores(scores, tuple(reasons), counts)


def _check_consistent_text_metadata(profiles: pd.DataFrame) -> None:
    """Fail closed rather than choose a treatment's text by profile row order."""

    signatures = pd.DataFrame({"treatment": profiles["treatment"]})
    for field in ALLOWED_IDENTIFIER_STRIPPED_QUERY_FIELDS:
        if field in profiles:
            signatures[field] = profiles[field].map(
                lambda value: str(value).strip() if _is_nonempty(value) else ""
            )
    if len(signatures.drop_duplicates()) != profiles["treatment"].nunique():
        raise ValueError("Conflicting permitted text metadata within a treatment.")


def _text_lookup(profiles: pd.DataFrame) -> dict[str, str]:
    return (
        build_identifier_stripped_query_table(profiles)
        .set_index("target_label")["query_text"]
        .astype(str)
        .to_dict()
    )


def _score_centroid_reference(
    centroid: CentroidScores,
    queries: pd.DataFrame,
    candidates: pd.DataFrame,
    reference: pd.DataFrame,
    *,
    mode: str,
    retrieval_filter: str,
) -> pd.DataFrame:
    available = np.asarray(centroid.availability_reason) == "available"
    # The lexical control defines the same candidate eligibility for every mode.
    # Only score rows backed by real centroids; never pass NaN or placeholders.
    if available.any():
        scored = score_profile_queries(
            queries.loc[available],
            candidates,
            centroid.scores[available],
            candidate_labels=candidates["treatment"].astype(str).to_numpy(),
            label_column="treatment",
            top_k=TOP_K,
            mode=mode,
            retrieval_filter=retrieval_filter,
        )
        expected = reference.set_index("query_id").loc[scored["query_id"], "n_positives"]
        if not np.array_equal(scored["n_positives"].to_numpy(), expected.to_numpy()):
            raise ValueError("Centroid and lexical candidate eligibility differ.")
    else:
        scored = reference.iloc[:0]
    result = reference[["query_id", "n_positives"]].merge(
        scored.drop(columns=["mode", "n_positives"]),
        on="query_id",
        how="left",
        sort=False,
        validate="one_to_one",
    )
    result["mode"] = mode
    result["available"] = available
    result["availability_reason"] = centroid.availability_reason
    result["n_train_profiles"] = centroid.n_train_profiles
    return result


def _summarize(per_query: pd.DataFrame) -> pd.DataFrame:
    """Point estimates on each scored cohort and paired mAP on common queries."""

    reference = per_query[per_query["mode"] == TFIDF_REFERENCE].set_index("query_id")
    metric_columns = [
        "average_precision",
        *[f"hit_at_{k}" for k in TOP_K],
        *[f"recall_at_{k}" for k in TOP_K],
        "same_plate_at_1",
        "same_well_at_1",
        "same_batch_at_1",
        "same_treatment_at_1",
    ]
    rows = []
    for mode, group in per_query.groupby("mode", sort=False):
        scored = group[group["scored"]].set_index("query_id")
        common = scored.merge(
            reference.loc[reference["scored"], ["average_precision"]],
            how="inner",
            left_index=True,
            right_index=True,
            suffixes=("", "_tfidf"),
            validate="one_to_one",
        )
        rows.append({
            "mode": mode,
            "n_total_queries": len(group),
            "n_evaluable_queries": int(group["evaluable"].sum()),
            "n_available_queries": int(group["available"].sum()),
            "n_scored_queries": len(scored),
            "n_common_scored_queries_vs_tfidf": len(common),
            **{metric: scored[metric].mean() for metric in metric_columns},
            "tfidf_map_on_common_queries": common["average_precision_tfidf"].mean(),
            "paired_map_delta_vs_tfidf": (
                common["average_precision"] - common["average_precision_tfidf"]
            ).mean(),
        })
    return pd.DataFrame(rows)


def run_phase3c_centroid_references(
    profiles: pd.DataFrame,
    *,
    seed: int = 0,
    retrieval_filter: str = "exclude_same_plate_and_well",
    feature_columns: list[str] | None = None,
) -> dict[str, Any]:
    """Run separate held-out-plate references on caller-provided local profiles.

    Never changes the historical method registry or writes artifacts. Results are
    exploratory point estimates, not evidence of biological generalization.
    """

    if retrieval_filter not in {
        "none", "exclude_same_plate", "exclude_same_well", "exclude_same_plate_and_well"
    }:
        raise ValueError("Unsupported retrieval filter.")
    labeled, population = filter_phase3c_labeled_profiles(profiles)
    if labeled.empty:
        raise ValueError("No profiles have non-missing treatment labels.")
    for field in ("profile_id", "plate", "well", "batch"):
        if field not in labeled or not labeled[field].map(_is_nonempty).all():
            raise ValueError(f"Missing required profile metadata: {field}")
    if not labeled["profile_id"].astype(str).is_unique:
        raise ValueError("Profile IDs must be unique.")
    _check_consistent_text_metadata(labeled)
    split = make_phase3c_split(labeled, split_type="held_out_plate", seed=seed)
    metadata = {
        **{key: value for key, value in population.items() if key != "warnings"},
        "scope": "exploratory_centroid_references",
        "split": split.name,
        "seed": seed,
        "retrieval_filter": retrieval_filter,
        "query_condition_version": PHASE3C_QUERY_CONDITION_VERSION,
        "warnings": [*population["warnings"], *split.warnings],
    }
    if "test" not in set(split.frame["split"]):
        return {**metadata, "status": "unavailable"}

    train = split.frame[split.frame["split"] == "train"].reset_index(drop=True)
    test = split.frame[split.frame["split"] == "test"].reset_index(drop=True)
    if train.empty or test.empty:
        raise ValueError("Both held-out-plate partitions must be nonempty.")
    features = _detect_feature_columns(train) if feature_columns is None else feature_columns
    if (
        not features
        or len(set(features)) != len(features)
        or any(not name.startswith(CELL_PAINTING_FEATURE_PREFIXES) for name in features)
    ):
        raise ValueError("Only unique morphology feature columns are permitted.")

    # Construct the lookup from training metadata alone and validate all text
    # against the same prohibited-value policy as historical Phase 3C.
    train_lookup = _text_lookup(train)
    test_lookup = _text_lookup(test)
    all_lookup = _text_lookup(split.frame)
    if any(
        all_lookup[key] != text
        for lookup in (train_lookup, test_lookup)
        for key, text in lookup.items()
    ):
        raise ValueError("Partition query text disagrees with the historical query inventory.")

    train_labels = train["treatment"].tolist()
    test_labels = test["treatment"].tolist()
    train_texts = [train_lookup[label] for label in train_labels]
    test_texts = [test_lookup[label] for label in test_labels]
    queries = test[["profile_id", "treatment", "plate", "well", "batch"]].copy()
    queries["query_id"] = queries["profile_id"].map(lambda value: f"profile::{_public_hash(value)}")
    if not queries["query_id"].is_unique:
        raise ValueError("Query IDs must be unique.")
    queries["target_label"] = test_labels
    queries["query_text"] = test_texts
    validate_identifier_stripped_text(queries, split.frame)

    preprocessor = MorphologyPreprocessor().fit(train, feature_columns=features, fit_split="train")
    train_y = preprocessor.transform(train)
    test_y = preprocessor.transform(test)
    reference = score_profile_queries(
        queries,
        test,
        _tfidf_scores(test_texts, test_texts),
        candidate_labels=np.asarray(test_labels, dtype=str),
        label_column="treatment",
        top_k=TOP_K,
        mode=TFIDF_REFERENCE,
        retrieval_filter=retrieval_filter,
    )
    reference["available"] = True
    reference["availability_reason"] = "available"
    reference["n_train_profiles"] = pd.array([pd.NA] * len(reference), dtype="Int64")
    methods = [
        (TREATMENT_REFERENCE, train_labels, test_labels),
        (TEXT_REFERENCE, train_texts, test_texts),
    ]
    parts = [reference]
    for mode, train_keys, query_keys in methods:
        parts.append(_score_centroid_reference(
            centroid_scores(train_keys, train_y, query_keys, test_y),
            queries,
            test,
            reference,
            mode=mode,
            retrieval_filter=retrieval_filter,
        ))
    per_query = pd.concat(parts, ignore_index=True)
    per_query["evaluable"] = per_query["n_positives"] > 0
    per_query["scored"] = per_query["available"] & per_query["evaluable"]
    if not np.isfinite(per_query.loc[per_query["scored"], "average_precision"]).all():
        raise ValueError("Expected finite AP for all scored queries.")
    return {
        **metadata,
        "status": "completed",
        "train_profiles": len(train),
        "test_profiles": len(test),
        "train_treatments": train["treatment"].nunique(),
        "test_treatments": test["treatment"].nunique(),
        "feature_count": len(preprocessor.feature_columns_),
        "preprocessing_fit_scope": preprocessor.fit_metadata_["fit_split"],
        "query_inventory_sha256": _query_inventory_checksum(queries),
        "split_checksum": _aggregate_checksum(split.frame, split_column="split"),
        "per_query": per_query,
        "summary": _summarize(per_query),
    }
