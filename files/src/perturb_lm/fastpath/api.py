"""Backend-selecting wrappers around the scoring and bootstrap kernels.

``backend`` is ``"auto"`` (C++ if built, else NumPy), ``"cpp"``, or ``"numpy"``.
``score_profile_queries_fast`` returns the same table as the frozen
``perturb_lm.modeling.phase3c.score_profile_queries`` (checked in tests).
"""

from __future__ import annotations

import hashlib

import numpy as np
import pandas as pd

from perturb_lm.fastpath import native, reference

BACKENDS = ("auto", "cpp", "numpy")
_FILTER_MODES = {
    "none": 0,
    "exclude_same_plate": 1,
    "exclude_same_well": 2,
    "exclude_same_plate_and_well": 3,
}


def resolve_backend(backend: str) -> str:
    if backend not in BACKENDS:
        raise ValueError(f"backend must be one of {BACKENDS}")
    if backend == "auto":
        return "cpp" if native.available() else "numpy"
    if backend == "cpp" and not native.available():
        raise RuntimeError(f"C++ backend requested but unavailable: {native.load_error()}")
    return backend


def stable_seed(*parts: object) -> int:
    """Order-independent 63-bit seed from labels such as (mode, comparison, metric)."""

    digest = hashlib.sha256("\x1f".join(map(str, parts)).encode()).digest()
    return int.from_bytes(digest[:8], "little") & (2**63 - 1)


def bootstrap_interval(
    values: np.ndarray,
    *,
    n_draws: int,
    seed: int,
    backend: str = "auto",
    clusters: np.ndarray | None = None,
    confidence: float = 0.95,
    n_threads: int | None = None,
    return_p_value: bool = False,
):
    """Mean and percentile bootstrap interval of finite ``values``.

    ``clusters`` (same length as ``values``) switches to whole-cluster resampling.
    With ``return_p_value`` a fourth element is the two-sided bootstrap p-value
    for a zero mean, 2 * min(P*(mean <= 0), P*(mean >= 0)), capped at 1.
    """

    values = np.asarray(values, dtype=float)
    keep = np.isfinite(values)
    values = values[keep]
    if len(values) == 0:
        return (np.nan, np.nan, np.nan, np.nan) if return_p_value else (np.nan, np.nan, np.nan)
    resolved = resolve_backend(backend)
    draws = max(int(n_draws), 1)
    if clusters is None:
        means = (
            native.bootstrap_means(values, draws, seed, n_threads)
            if resolved == "cpp"
            else reference.bootstrap_means(values, draws, seed)
        )
    else:
        _, codes = np.unique(np.asarray(clusters)[keep].astype(str), return_inverse=True)
        means = (
            native.cluster_bootstrap_means(values, codes, draws, seed, n_threads)
            if resolved == "cpp"
            else reference.cluster_bootstrap_means(values, codes, draws, seed)
        )
    tail = (1.0 - confidence) / 2.0
    low, high = np.quantile(means, [tail, 1.0 - tail])
    if not return_p_value:
        return float(values.mean()), float(low), float(high)
    p_value = min(1.0, 2.0 * min(np.mean(means <= 0.0), np.mean(means >= 0.0)))
    return float(values.mean()), float(low), float(high), float(p_value)


def score_profile_queries_fast(
    queries: pd.DataFrame,
    candidates: pd.DataFrame,
    scores: np.ndarray,
    *,
    candidate_labels: np.ndarray,
    label_column: str,
    top_k: list[int],
    mode: str,
    retrieval_filter: str,
    backend: str = "auto",
    n_threads: int | None = None,
) -> pd.DataFrame:
    """Drop-in replacement for the frozen ``score_profile_queries``."""

    if retrieval_filter not in _FILTER_MODES:
        raise ValueError(f"Unsupported retrieval_filter: {retrieval_filter}")
    scores = np.asarray(scores, dtype=float)
    if not np.isfinite(scores).all():
        raise ValueError("Fast scoring requires finite scores; use the frozen scorer instead.")
    queries = queries.reset_index(drop=True)
    candidates = candidates.reset_index(drop=True)
    candidate_labels = np.asarray(candidate_labels, dtype=str)
    target = queries["target_label"].astype(str).to_numpy()
    label_codes, label_values = _codes(candidate_labels, target)
    plate_codes, plate_values = _codes(
        candidates["plate"].astype(str).to_numpy(), queries["plate"].astype(str).to_numpy()
    )
    well_codes, well_values = _codes(
        candidates["well"].astype(str).to_numpy(), queries["well"].astype(str).to_numpy()
    )
    kernel_args = (
        scores,
        label_codes[: len(candidate_labels)],
        plate_codes[: len(candidates)],
        well_codes[: len(candidates)],
        label_codes[len(candidate_labels) :],
        plate_codes[len(candidates) :],
        well_codes[len(candidates) :],
    )
    kwargs = {"filter_mode": _FILTER_MODES[retrieval_filter], "n_labels": len(label_values)}
    if resolve_backend(backend) == "cpp":
        out = native.score_queries(*kernel_args, **kwargs, n_threads=n_threads)
    else:
        out = reference.score_queries(*kernel_args, **kwargs)

    has_candidates = out["n_cand"] > 0
    top = np.where(has_candidates, out["top"], 0)
    evaluable = out["n_pos"] > 0

    def same_at_1(candidate_values: np.ndarray, query_values: np.ndarray) -> np.ndarray:
        if len(candidates) == 0:
            return np.full(len(queries), np.nan)
        match = (candidate_values[top] == query_values).astype(float)
        return np.where(has_candidates, match, np.nan)

    batch_candidates = (
        candidates["batch"].astype(str).to_numpy()
        if "batch" in candidates
        else np.full(len(candidates), "")
    )
    label_candidates = (
        candidates[label_column].astype(str).to_numpy()
        if label_column in candidates
        else np.full(len(candidates), "")
    )
    frame = pd.DataFrame(
        {
            "mode": mode,
            "query_id": queries["query_id"].to_numpy(),
            "n_positives": out["n_pos"].astype(np.int64),
            "average_precision": np.where(evaluable, out["ap"], np.nan),
            "same_plate_at_1": same_at_1(
                candidates["plate"].astype(str).to_numpy(), queries["plate"].astype(str).to_numpy()
            ),
            "same_well_at_1": same_at_1(
                candidates["well"].astype(str).to_numpy(), queries["well"].astype(str).to_numpy()
            ),
            "same_batch_at_1": same_at_1(batch_candidates, queries["batch"].astype(str).to_numpy()),
            "same_treatment_at_1": same_at_1(label_candidates, target),
        }
    )
    for k in top_k:
        hit = np.where(evaluable, (out["rank"] <= k).astype(float), np.nan)
        frame[f"hit_at_{k}"] = hit
        frame[f"recall_at_{k}"] = hit
    _ = plate_values, well_values
    return frame


GRADED_METRIC_PREFIXES = ("ndcg", "gene_hit_at_")


def graded_profile_metrics(
    queries: pd.DataFrame,
    candidates: pd.DataFrame,
    scores: np.ndarray,
    *,
    candidate_labels: np.ndarray,
    label_to_gene: dict[str, str],
    retrieval_filter: str,
    gene_gain: float = 0.5,
    ndcg_k: int = 10,
    top_k: list[int] | None = None,
    backend: str = "auto",
    n_threads: int | None = None,
) -> pd.DataFrame:
    """Graded-relevance metrics per query, in the same row order as ``queries``.

    Relevance: target treatment 1, another treatment of the same gene
    ``gene_gain``, anything else 0. Columns: ``n_relevant_treatments``,
    ``ndcg_at_{ndcg_k}``, ``ndcg``, and ``gene_hit_at_{k}`` (a relevant treatment
    within the top k). A query is graded-evaluable when ``n_relevant_treatments > 0``.
    """

    if retrieval_filter not in _FILTER_MODES:
        raise ValueError(f"Unsupported retrieval_filter: {retrieval_filter}")
    if not 0.0 <= gene_gain <= 1.0:
        raise ValueError("gene_gain must be between 0 and 1.")
    scores = np.asarray(scores, dtype=float)
    if not np.isfinite(scores).all():
        raise ValueError("Graded scoring requires finite scores.")
    queries = queries.reset_index(drop=True)
    candidates = candidates.reset_index(drop=True)
    candidate_labels = np.asarray(candidate_labels, dtype=str)
    target = queries["target_label"].astype(str).to_numpy()
    label_codes, label_values = _codes(candidate_labels, target)
    plate_codes, _ = _codes(
        candidates["plate"].astype(str).to_numpy(), queries["plate"].astype(str).to_numpy()
    )
    well_codes, _ = _codes(
        candidates["well"].astype(str).to_numpy(), queries["well"].astype(str).to_numpy()
    )
    genes = [label_to_gene.get(str(label), "") for label in label_values]
    gene_values = sorted({gene for gene in genes if gene})
    gene_index = {gene: index for index, gene in enumerate(gene_values)}
    label_gene = np.array([gene_index.get(gene, -1) for gene in genes], dtype=np.int32)
    n_c = len(candidates)
    kernel_args = (
        scores,
        label_codes[: len(candidate_labels)],
        plate_codes[:n_c],
        well_codes[:n_c],
        label_codes[len(candidate_labels) :],
        plate_codes[n_c:],
        well_codes[n_c:],
    )
    kwargs = {
        "filter_mode": _FILTER_MODES[retrieval_filter],
        "n_labels": len(label_values),
        "label_gene": label_gene,
        "gene_gain": float(gene_gain),
        "ndcg_k": int(ndcg_k),
    }
    if resolve_backend(backend) == "cpp":
        out = native.graded_scores(*kernel_args, **kwargs, n_threads=n_threads)
    else:
        out = reference.graded_scores(*kernel_args, **kwargs)
    evaluable = out["n_rel"] > 0
    frame = pd.DataFrame(
        {
            "n_relevant_treatments": out["n_rel"].astype(np.int64),
            f"ndcg_at_{ndcg_k}": np.where(evaluable, out["ndcg_k"], np.nan),
            "ndcg": np.where(evaluable, out["ndcg"], np.nan),
        }
    )
    for k in top_k or [1, 5, 10]:
        frame[f"gene_hit_at_{k}"] = np.where(
            evaluable, ((out["first_rel"] > 0) & (out["first_rel"] <= k)).astype(float), np.nan
        )
    return frame


def _codes(*arrays: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    combined = np.concatenate([np.asarray(a, dtype=str) for a in arrays])
    values, codes = np.unique(combined, return_inverse=True)
    return codes.astype(np.int32), values
