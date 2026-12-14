import numpy as np
import pandas as pd
import pytest

from perturb_lm.fastpath import api, native, reference
from perturb_lm.modeling.phase3c import score_profile_queries

FILTERS = ["none", "exclude_same_plate", "exclude_same_well", "exclude_same_plate_and_well"]
BACKENDS = ["numpy", *(["cpp"] if native.available() else [])]


def _problem(seed, n_queries=40, n_candidates=90, n_labels=12, tied=False):
    rng = np.random.default_rng(seed)
    labels = rng.choice([f"t{i}" for i in range(n_labels)], size=n_candidates)
    candidates = pd.DataFrame(
        {
            "treatment": labels,
            "plate": rng.choice(["p0", "p1", "p2"], size=n_candidates),
            "well": rng.choice(["A01", "A02", "B01", "B02", "C03"], size=n_candidates),
            "batch": rng.choice(["b0", "b1"], size=n_candidates),
        }
    )
    pick = rng.integers(0, n_candidates, size=n_queries)
    queries = pd.DataFrame(
        {
            "query_id": [f"q{i}" for i in range(n_queries)],
            "target_label": np.where(
                rng.random(n_queries) < 0.85, labels[pick], "absent-treatment"
            ),
            "plate": candidates["plate"].to_numpy()[pick],
            "well": candidates["well"].to_numpy()[pick],
            "batch": candidates["batch"].to_numpy()[pick],
        }
    )
    scores = rng.random((n_queries, n_candidates))
    if tied:
        scores = np.round(scores * 4) / 4  # many exact ties
    return queries, candidates, scores, labels


@pytest.mark.parametrize("backend", BACKENDS)
@pytest.mark.parametrize("retrieval_filter", FILTERS)
@pytest.mark.parametrize("tied", [False, True])
def test_fast_scoring_equals_frozen_scorer(backend, retrieval_filter, tied):
    queries, candidates, scores, labels = _problem(seed=len(retrieval_filter), tied=tied)
    kwargs = dict(
        candidate_labels=labels,
        label_column="treatment",
        top_k=[1, 5, 10],
        mode="m",
        retrieval_filter=retrieval_filter,
    )
    frozen = score_profile_queries(queries, candidates, scores, **kwargs)
    fast = api.score_profile_queries_fast(queries, candidates, scores, backend=backend, **kwargs)
    pd.testing.assert_frame_equal(frozen, fast[frozen.columns], check_exact=False, rtol=1e-12)


def test_fast_scoring_rejects_nonfinite_scores():
    queries, candidates, scores, labels = _problem(seed=0)
    scores[0, 0] = np.nan
    with pytest.raises(ValueError, match="finite"):
        api.score_profile_queries_fast(
            queries, candidates, scores, candidate_labels=labels, label_column="treatment",
            top_k=[1], mode="m", retrieval_filter="none", backend="numpy",
        )  # fmt: skip


@pytest.mark.skipif(not native.available(), reason="C++ kernels not built")
def test_cpp_bootstrap_is_thread_count_invariant_and_matches_numpy_distribution():
    values = np.random.default_rng(0).beta(0.5, 3.0, size=180)
    one = native.bootstrap_means(values, 50_000, seed=11, n_threads=1)
    many = native.bootstrap_means(values, 50_000, seed=11, n_threads=4)
    np.testing.assert_array_equal(one, many)
    numpy_draws = reference.bootstrap_means(values, 50_000, seed=11)
    assert one.mean() == pytest.approx(values.mean(), abs=5e-4)
    assert one.std() == pytest.approx(numpy_draws.std(), rel=0.03)
    assert one.std() == pytest.approx(values.std() / np.sqrt(len(values)), rel=0.03)


@pytest.mark.skipif(not native.available(), reason="C++ kernels not built")
def test_cpp_cluster_bootstrap_matches_numpy_distribution():
    rng = np.random.default_rng(1)
    cluster = np.repeat(np.arange(30), 6)
    values = rng.normal(size=30)[cluster] + 0.3 * rng.normal(size=len(cluster))
    cpp = native.cluster_bootstrap_means(values, cluster, 50_000, seed=3)
    ref = reference.cluster_bootstrap_means(values, cluster, 50_000, seed=3)
    assert cpp.mean() == pytest.approx(ref.mean(), abs=0.01)
    assert cpp.std() == pytest.approx(ref.std(), rel=0.03)


@pytest.mark.parametrize("backend", BACKENDS)
def test_cluster_intervals_are_wider_than_query_intervals_for_clustered_data(backend):
    rng = np.random.default_rng(2)
    cluster = np.repeat(np.arange(30), 6)
    values = rng.normal(size=30)[cluster] + 0.1 * rng.normal(size=len(cluster))
    _, q_low, q_high = api.bootstrap_interval(values, n_draws=20_000, seed=1, backend=backend)
    _, c_low, c_high = api.bootstrap_interval(
        values, n_draws=20_000, seed=1, backend=backend, clusters=cluster.astype(str)
    )
    assert (c_high - c_low) > 1.5 * (q_high - q_low)


def test_auto_backend_falls_back_to_numpy_without_library(monkeypatch, tmp_path):
    monkeypatch.setattr(native, "_library", None)
    monkeypatch.setattr(native, "_load_error", None)
    monkeypatch.setenv("PERTURB_LM_FAST_LIB", str(tmp_path / "missing.so"))
    assert api.resolve_backend("auto") == "numpy"
    with pytest.raises(RuntimeError, match="unavailable"):
        api.resolve_backend("cpp")
    monkeypatch.setattr(native, "_load_error", None)


def test_stable_seed_is_deterministic_and_label_sensitive():
    assert api.stable_seed("a", "b") == api.stable_seed("a", "b")
    assert api.stable_seed("a", "b") != api.stable_seed("b", "a")


def _brute_graded(queries, candidates, scores, labels, gene_of, retrieval_filter, gain, k):
    rows = []
    for q, query in queries.iterrows():
        mask = np.ones(len(candidates), dtype=bool)
        if retrieval_filter in {"exclude_same_plate", "exclude_same_plate_and_well"}:
            mask &= candidates["plate"].to_numpy() != query["plate"]
        if retrieval_filter in {"exclude_same_well", "exclude_same_plate_and_well"}:
            mask &= candidates["well"].to_numpy() != query["well"]
        best = {}
        for label, score in zip(labels[mask], scores[q, mask], strict=True):
            best[label] = max(score, best.get(label, -np.inf))  # dict keeps first-appearance order
        ranked = sorted(best, key=best.get, reverse=True)  # stable, like the frozen scorer
        target = query["target_label"]
        tg = gene_of.get(target, "")

        def gain_of(label, tg=tg, target=target):
            if label == target:
                return 1.0
            return gain if tg and gene_of.get(label, "") == tg else 0.0

        gains = np.array([gain_of(label) for label in ranked])
        if not (gains > 0).any():
            rows.append((0, np.nan, np.nan, 0))
            continue
        disc = 1 / np.log2(np.arange(len(gains)) + 2)
        ideal = np.sort(gains[gains > 0])[::-1]
        ndcg = np.sum(gains * disc) / np.sum(ideal * disc[: len(ideal)])
        ndcg_k = np.sum((gains * disc)[:k]) / np.sum((ideal * disc[: len(ideal)])[:k])
        rows.append((int((gains > 0).sum()), ndcg, ndcg_k, int(np.flatnonzero(gains > 0)[0]) + 1))
    return rows


@pytest.mark.parametrize("backend", BACKENDS)
@pytest.mark.parametrize("retrieval_filter", FILTERS)
@pytest.mark.parametrize("tied", [False, True])
def test_graded_metrics_match_brute_force(backend, retrieval_filter, tied):
    queries, candidates, scores, labels = _problem(seed=7 + len(retrieval_filter), tied=tied)
    gene_of = {f"t{i}": f"g{i % 4}" for i in range(12) if i != 11}  # t11 has no gene
    frame = api.graded_profile_metrics(
        queries, candidates, scores, candidate_labels=labels, label_to_gene=gene_of,
        retrieval_filter=retrieval_filter, gene_gain=0.5, ndcg_k=5, top_k=[1, 3],
        backend=backend,
    )  # fmt: skip
    expected = _brute_graded(queries, candidates, scores, labels, gene_of, retrieval_filter, 0.5, 5)
    n_rel, ndcg, ndcg_k, first = (np.array(column) for column in zip(*expected, strict=True))
    np.testing.assert_array_equal(frame["n_relevant_treatments"].to_numpy(), n_rel)
    np.testing.assert_allclose(frame["ndcg"].to_numpy(), ndcg, rtol=1e-12, equal_nan=True)
    np.testing.assert_allclose(frame["ndcg_at_5"].to_numpy(), ndcg_k, rtol=1e-12, equal_nan=True)
    hit3 = np.where(n_rel > 0, ((first > 0) & (first <= 3)).astype(float), np.nan)
    np.testing.assert_array_equal(frame["gene_hit_at_3"].to_numpy(), hit3)


def test_graded_with_zero_gene_gain_reduces_to_exact_relevance():
    queries, candidates, scores, labels = _problem(seed=3)
    gene_of = {f"t{i}": "same-gene" for i in range(12)}
    graded = api.graded_profile_metrics(
        queries, candidates, scores, candidate_labels=labels, label_to_gene=gene_of,
        retrieval_filter="none", gene_gain=0.0, top_k=[1], backend="numpy",
    )  # fmt: skip
    exact = api.score_profile_queries_fast(
        queries, candidates, scores, candidate_labels=labels, label_column="treatment",
        top_k=[1], mode="m", retrieval_filter="none", backend="numpy",
    )  # fmt: skip
    np.testing.assert_array_equal(graded["gene_hit_at_1"].to_numpy(), exact["hit_at_1"].to_numpy())
