"""NumPy reference implementations of the native kernels in ``cpp/perturb_fast.cpp``.

Each function has the same inputs and outputs as its C++ twin. The scoring
kernel is exact; the bootstrap kernels use NumPy's generator, so their draws
differ from the C++ generator but have the same distribution.
"""

from __future__ import annotations

import numpy as np

BOOTSTRAP_CHUNK_SIZE = 20_000


def score_queries(
    scores: np.ndarray,
    cand_label: np.ndarray,
    cand_plate: np.ndarray,
    cand_well: np.ndarray,
    q_label: np.ndarray,
    q_plate: np.ndarray,
    q_well: np.ndarray,
    *,
    filter_mode: int,
    n_labels: int,
) -> dict[str, np.ndarray]:
    """Per-query candidate filter, max-aggregation, average precision, and stable rank.

    With one relevant treatment per query, average precision equals
    1 / #{treatments whose aggregated score is >= the target's}, which is what
    ``sklearn.metrics.average_precision_score`` returns for that case.
    """

    n_queries = scores.shape[0]
    out = {
        "n_pos": np.zeros(n_queries, dtype=np.int32),
        "ap": np.full(n_queries, np.nan),
        "rank": np.zeros(n_queries, dtype=np.int32),
        "top": np.full(n_queries, -1, dtype=np.int32),
        "n_cand": np.zeros(n_queries, dtype=np.int32),
    }
    for q in range(n_queries):
        mask = np.ones(scores.shape[1], dtype=bool)
        if filter_mode & 1:
            mask &= cand_plate != q_plate[q]
        if filter_mode & 2:
            mask &= cand_well != q_well[q]
        index = np.flatnonzero(mask)
        out["n_cand"][q] = len(index)
        if len(index) == 0:
            continue
        row = scores[q, index]
        labels = cand_label[index]
        out["top"][q] = int(index[int(np.argmax(row))])
        target = q_label[q]
        n_pos = int(np.sum(labels == target))
        out["n_pos"][q] = n_pos
        if n_pos == 0:
            continue
        best = np.full(n_labels, -np.inf)
        np.maximum.at(best, labels, row)
        present, first_position = np.unique(labels, return_index=True)
        present_best = best[present]
        target_best = best[target]
        target_first = first_position[np.searchsorted(present, target)]
        at_least = int(np.sum(present_best >= target_best))
        greater = int(np.sum(present_best > target_best))
        ties_before = int(np.sum((present_best == target_best) & (first_position < target_first)))
        out["ap"][q] = 1.0 / at_least
        out["rank"][q] = greater + ties_before + 1
    return out


def bootstrap_means(values: np.ndarray, n_draws: int, seed: int) -> np.ndarray:
    """Means of ``n_draws`` i.i.d. resamples of ``values`` (drawn in blocks)."""

    values = np.asarray(values, dtype=float)
    rng = np.random.default_rng(seed)
    means = np.empty(n_draws)
    for start in range(0, n_draws, BOOTSTRAP_CHUNK_SIZE):
        stop = min(start + BOOTSTRAP_CHUNK_SIZE, n_draws)
        index = rng.integers(0, len(values), size=(stop - start, len(values)))
        means[start:stop] = values[index].mean(axis=1)
    return means


def cluster_bootstrap_means(
    values: np.ndarray, cluster: np.ndarray, n_draws: int, seed: int
) -> np.ndarray:
    """Query-weighted means after resampling whole clusters with replacement."""

    values = np.asarray(values, dtype=float)
    cluster = np.asarray(cluster, dtype=np.int64)
    n_clusters = int(cluster.max()) + 1
    sums = np.bincount(cluster, weights=values, minlength=n_clusters)
    counts = np.bincount(cluster, minlength=n_clusters).astype(float)
    rng = np.random.default_rng(seed)
    means = np.empty(n_draws)
    for start in range(0, n_draws, BOOTSTRAP_CHUNK_SIZE):
        stop = min(start + BOOTSTRAP_CHUNK_SIZE, n_draws)
        index = rng.integers(0, n_clusters, size=(stop - start, n_clusters))
        means[start:stop] = sums[index].sum(axis=1) / counts[index].sum(axis=1)
    return means


def graded_scores(
    scores: np.ndarray,
    cand_label: np.ndarray,
    cand_plate: np.ndarray,
    cand_well: np.ndarray,
    q_label: np.ndarray,
    q_plate: np.ndarray,
    q_well: np.ndarray,
    *,
    filter_mode: int,
    n_labels: int,
    label_gene: np.ndarray,
    gene_gain: float,
    ndcg_k: int,
) -> dict[str, np.ndarray]:
    """Graded relevance: target treatment 1, same-gene treatment ``gene_gain``, else 0.

    Ranking is by max-aggregated treatment score, descending, ties broken by
    first appearance (the frozen scorer's stable order). Linear-gain nDCG.
    """

    n_queries = scores.shape[0]
    out = {
        "n_rel": np.zeros(n_queries, dtype=np.int32),
        "ndcg_k": np.full(n_queries, np.nan),
        "ndcg": np.full(n_queries, np.nan),
        "first_rel": np.zeros(n_queries, dtype=np.int32),
    }
    for q in range(n_queries):
        mask = np.ones(scores.shape[1], dtype=bool)
        if filter_mode & 1:
            mask &= cand_plate != q_plate[q]
        if filter_mode & 2:
            mask &= cand_well != q_well[q]
        index = np.flatnonzero(mask)
        if len(index) == 0:
            continue
        labels = cand_label[index]
        best = np.full(n_labels, -np.inf)
        np.maximum.at(best, labels, scores[q, index])
        present, first_position = np.unique(labels, return_index=True)
        order = np.lexsort((first_position, -best[present]))
        ranked = present[order]
        target = q_label[q]
        target_gene = label_gene[target]
        gains = np.where(
            ranked == target,
            1.0,
            np.where((target_gene >= 0) & (label_gene[ranked] == target_gene), gene_gain, 0.0),
        )
        relevant = gains > 0
        out["n_rel"][q] = int(relevant.sum())
        if not relevant.any():
            continue
        discount = 1.0 / np.log2(np.arange(len(ranked)) + 2.0)
        ideal = np.sort(gains[relevant])[::-1]
        ideal_discount = discount[: len(ideal)]
        out["ndcg"][q] = float(np.sum(gains * discount) / np.sum(ideal * ideal_discount))
        out["ndcg_k"][q] = float(
            np.sum((gains * discount)[:ndcg_k]) / np.sum((ideal * ideal_discount)[:ndcg_k])
        )
        out["first_rel"][q] = int(np.flatnonzero(relevant)[0]) + 1
    return out
