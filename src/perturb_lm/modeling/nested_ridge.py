"""Exploratory grouped ridge tuning using only explicitly provided outer-training rows."""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from numbers import Integral, Real

import numpy as np
import pandas as pd
from sklearn.linear_model import Ridge
from sklearn.metrics.pairwise import cosine_similarity

from perturb_lm.data.jump import CELL_PAINTING_FEATURE_PREFIXES
from perturb_lm.modeling.phase3c import score_profile_queries
from perturb_lm.modeling.preprocessing import MorphologyPreprocessor
from perturb_lm.sklearn_api.contracts import canonical_well

METHOD = "exploratory_grouped_tuned_ridge"
STRICT_FILTER = "exclude_same_plate_and_well"
DEFAULT_ALPHAS = (0.01, 0.1, 1.0, 10.0, 100.0)
MISSING = {"", "none", "null", "nan", "<na>"}
GROUP_FIELDS = {
    "held_out_plate": ("plate",),
    "held_out_treatment": ("treatment",),
    "held_out_gene": ("species", "gene"),
}


@dataclass
class RidgeTuningResult:
    """Private exploratory evidence; fitted objects exist only after successful selection."""

    status: str
    best_alpha: float | None
    assignments: pd.DataFrame
    fold_results: pd.DataFrame
    summary: pd.DataFrame
    preprocessor: MorphologyPreprocessor | None = None
    model: Ridge | None = None


def _normalized(value: str) -> str:
    return unicodedata.normalize("NFKC", value).strip().casefold()


def _required_text(value: object) -> bool:
    return (
        isinstance(value, str)
        and value == value.strip()
        and _normalized(value) not in MISSING
    )


def _check_aliases(values: pd.Series, canonical, field: str) -> None:
    pairs = pd.DataFrame({"raw": values, "key": values.map(canonical)}).drop_duplicates()
    if pairs["key"].duplicated().any():
        raise ValueError(f"Normalize ambiguous {field} aliases before tuning.")


def _prepare_inputs(outer_train, embeddings, feature_columns, split_kind):
    if split_kind not in GROUP_FIELDS:
        raise ValueError("Choose a supported outer split kind.")
    required = {"profile_id", "treatment", "batch", "plate", "well", "split"}
    required.update(GROUP_FIELDS[split_kind])
    if not isinstance(outer_train, pd.DataFrame) or not outer_train.columns.is_unique:
        raise ValueError("Outer training must be a DataFrame with unique columns.")
    if outer_train.empty or not required.issubset(outer_train.columns):
        raise ValueError("Outer training requires nonempty rows and complete metadata columns.")
    if not outer_train["split"].eq("train").fillna(False).all():
        raise ValueError("Only explicitly marked outer-training rows may enter tuning.")
    for field in sorted(required):
        if not outer_train[field].map(_required_text).all():
            raise ValueError(f"Missing or noncanonical text metadata: {field}.")
    if not outer_train["profile_id"].is_unique:
        raise ValueError("Profile IDs must be unique.")
    if not feature_columns or len(set(feature_columns)) != len(feature_columns):
        raise ValueError("Provide an explicit, unique morphology feature schema.")
    if any(
        not isinstance(name, str)
        or not name.startswith(CELL_PAINTING_FEATURE_PREFIXES)
        or name not in outer_train.columns
        for name in feature_columns
    ):
        raise ValueError("Feature schema must contain only existing morphology feature columns.")

    frame = outer_train.sort_values("profile_id", kind="stable").reset_index(drop=True)
    if (
        not isinstance(embeddings, pd.DataFrame)
        or not embeddings.index.is_unique
        or not embeddings.columns.is_unique
        or embeddings.shape[1] == 0
        or set(embeddings.index) != set(frame["profile_id"])
    ):
        raise ValueError("Frozen embeddings must be indexed by exactly the outer-training IDs.")
    if any(not pd.api.types.is_numeric_dtype(dtype) for dtype in embeddings.dtypes):
        raise ValueError("Frozen embeddings must be real numeric values.")
    aligned = embeddings.loc[frame["profile_id"].tolist()].to_numpy()
    if not np.isrealobj(aligned):
        raise ValueError("Frozen embeddings must be real numeric values.")
    try:
        x = np.asarray(aligned, dtype=float)
    except (TypeError, ValueError) as exc:
        raise ValueError("Frozen embeddings must be finite real numeric values.") from exc
    if not np.isfinite(x).all():
        raise ValueError("Frozen embeddings must be finite.")

    # Do not silently change the frozen scorer's raw equality rules. Reject
    # ambiguous layout aliases instead of letting them bypass its exclusions.
    _check_aliases(frame["plate"], _normalized, "plate")
    _check_aliases(frame["batch"], _normalized, "batch")
    _check_aliases(frame["well"], canonical_well, "well")
    _check_aliases(
        frame["treatment"], lambda value: unicodedata.normalize("NFKC", value), "treatment"
    )
    if split_kind == "held_out_gene":
        if not frame["species"].str.fullmatch(r"[1-9][0-9]*").all():
            raise ValueError("Use canonical species taxon IDs from Package 02.")
        if (
            not frame["gene"].str.fullmatch(r"[a-z0-9][a-z0-9_.:-]*").all()
            or frame["gene"].str.endswith(":").any()
        ):
            raise ValueError("Use canonical gene IDs from Package 02, not raw gene names.")
        mappings = frame[["treatment", "species", "gene"]].drop_duplicates()
        if not mappings["treatment"].is_unique:
            raise ValueError("A treatment cannot map to multiple canonical gene groups.")
    groups = list(
        frame[list(GROUP_FIELDS[split_kind])].itertuples(index=False, name=None)
    )
    identity = frame[["batch", "plate", "well"]].copy()
    identity["well"] = identity["well"].map(canonical_well)
    # A physical well may not be shared between groups even if this seed
    # happens to assign both groups to one fold.
    identity["group"] = groups
    if identity.drop_duplicates()[["batch", "plate", "well"]].duplicated().any():
        raise ValueError("A physical well spans incompatible tuning groups.")
    return frame, x, groups


def _fold_assignment(groups, folds, seed):
    unique = sorted(set(groups))
    if len(unique) < folds:
        raise ValueError("Insufficient independent groups for the requested fold count.")
    order = np.random.default_rng(seed).permutation(len(unique))
    lookup = {unique[int(index)]: i % folds for i, index in enumerate(order)}
    return np.asarray([lookup[group] for group in groups], dtype=int)


def _fit_preprocessor(raw, feature_columns, *, fit_split):
    processor = MorphologyPreprocessor().fit(
        raw, feature_columns=list(feature_columns), fit_split=fit_split
    )
    y = processor.transform(raw)
    if not np.isfinite(y).all():
        raise ValueError("Nonfinite preprocessed morphology.")
    return processor, y


def tune_ridge(
    outer_train: pd.DataFrame,
    embeddings: pd.DataFrame,
    *,
    feature_columns: tuple[str, ...],
    split_kind: str,
    alphas: tuple[float, ...] = DEFAULT_ALPHAS,
    folds: int = 3,
    seed: int = 0,
) -> RidgeTuningResult:
    """Select ridge alpha by pooled strict inner-validation mAP, then refit.

    The caller must supply only raw outer-training morphology and frozen,
    identifier-audited embeddings keyed by profile_id. This helper cannot
    establish upstream embedding or outer-split provenance. No outer-test
    argument, model download, Slurm execution or artifact persistence exists.
    """
    if (
        isinstance(folds, bool)
        or not isinstance(folds, Integral)
        or folds < 2
        or isinstance(seed, bool)
        or not isinstance(seed, Integral)
        or seed < 0
    ):
        raise ValueError("folds must be an integer >= 2 and seed a nonnegative integer.")
    if not alphas or any(
        isinstance(a, bool) or not isinstance(a, Real) or not np.isfinite(a) or a <= 0
        for a in alphas
    ):
        raise ValueError("Provide a nonempty grid of positive finite ridge penalties.")
    alphas = tuple(float(a) for a in alphas)
    if len(set(alphas)) != len(alphas):
        raise ValueError("Ridge penalties must be unique.")
    frame, x, groups = _prepare_inputs(outer_train, embeddings, feature_columns, split_kind)
    fold_of = _fold_assignment(groups, int(folds), int(seed))
    assignments = pd.DataFrame({"profile_id": frame["profile_id"], "inner_fold": fold_of})

    rows = []
    for fold in range(folds):
        validating = fold_of == fold
        training = ~validating
        raw_train = frame.loc[training].reset_index(drop=True)
        raw_valid = frame.loc[validating].reset_index(drop=True)
        processor, y_train = _fit_preprocessor(
            raw_train, feature_columns, fit_split="inner_train"
        )
        y_valid = processor.transform(raw_valid)
        if not np.isfinite(y_valid).all():
            raise ValueError("Nonfinite transformed validation morphology.")

        queries = raw_valid[["profile_id", "treatment", "plate", "well", "batch"]].rename(
            columns={"profile_id": "query_id", "treatment": "target_label"}
        )
        labels = raw_valid["treatment"].to_numpy(dtype=str)
        for index, alpha in enumerate(alphas):
            model = Ridge(alpha=alpha, fit_intercept=True).fit(x[training], y_train)
            predictions = model.predict(x[validating])
            if not np.isfinite(predictions).all():
                raise ValueError("Nonfinite inner-validation predictions.")
            scored = score_profile_queries(
                queries,
                raw_valid,
                cosine_similarity(predictions, y_valid),
                candidate_labels=labels,
                label_column="treatment",
                top_k=[1],
                mode=METHOD,
                retrieval_filter=STRICT_FILTER,
            )
            values = scored.loc[scored["n_positives"] > 0, "average_precision"].to_numpy()
            if len(scored) != len(raw_valid) or not np.isfinite(values).all():
                raise ValueError("Invalid inner-validation scorer output.")
            rows.append(
                {
                    "grid_index": index,
                    "alpha": alpha,
                    "inner_fold": fold,
                    "n_training": len(raw_train),
                    "n_queries": len(raw_valid),
                    "n_evaluable": len(values),
                    "n_nonevaluable": len(raw_valid) - len(values),
                    "n_features": len(processor.feature_columns_),
                    "ap_sum": float(values.sum()),
                    "map": float(values.mean()) if len(values) else np.nan,
                }
            )
    fold_results = pd.DataFrame(rows)
    summary = fold_results.groupby(["grid_index", "alpha"], sort=True, as_index=False).agg(
        n_queries=("n_queries", "sum"),
        n_evaluable=("n_evaluable", "sum"),
        n_nonevaluable=("n_nonevaluable", "sum"),
        ap_sum=("ap_sum", "sum"),
        folds_with_positives=("n_evaluable", lambda counts: int((counts > 0).sum())),
    )
    summary["map"] = summary["ap_sum"].div(summary["n_evaluable"].replace(0, np.nan))
    if summary["n_evaluable"].nunique() != 1:
        raise ValueError("Tuning configurations must share an evaluable cohort.")
    if not summary["n_evaluable"].iloc[0]:
        return RidgeTuningResult("unavailable", None, assignments, fold_results, summary)

    # Stable grid order breaks exact ties. No fallback penalty is silently used.
    best = summary.sort_values(["map", "grid_index"], ascending=[False, True]).iloc[0]
    alpha = float(best["alpha"])
    processor, y = _fit_preprocessor(frame, feature_columns, fit_split="outer_train")
    model = Ridge(alpha=alpha, fit_intercept=True).fit(x, y)
    return RidgeTuningResult(
        "completed", alpha, assignments, fold_results, summary, processor, model
    )
