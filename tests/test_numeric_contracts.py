"""Tiny cross-version numeric oracles. No research inputs, downloads or model assets."""

import numpy as np
import pandas as pd
import pytest
from scipy import sparse
from scipy.special import log_softmax
from sklearn.exceptions import NotFittedError
from sklearn.utils.estimator_checks import check_estimator
from sklearn.utils.validation import check_is_fitted

from perturb_lm.sklearn_api import (
    AlignmentEstimator,
    BenchmarkPipeline,
    BM25Retriever,
    GallerySimilarityTransformer,
    MetricEvaluator,
    MorphologyEmbedder,
    NeuralProjection,
    QueryBootstrap,
    QueryPolicyTransformer,
    RetrievalEstimator,
    SplitSpec,
    TfidfTextEmbedder,
    aggregate_results,
)


@pytest.mark.parametrize("model", [MorphologyEmbedder(), GallerySimilarityTransformer()])
def test_numeric_transformer_upstream_estimator_suite(model):
    check_estimator(model)


@pytest.mark.parametrize(
    "kind", [sparse.coo_matrix, sparse.coo_array, sparse.csc_matrix, sparse.csr_array]
)
@pytest.mark.parametrize("method", ["cosine", "shuffled_query"])
def test_sparse_gallery_returns_every_score(kind, method):
    # sklearn's generic sparse prediction check assumes a vector of labels.
    # Gallery retrieval has a rectangular scores contract, including zero rows.
    gallery = np.array([[3.0, 4.0], [0.0, 0.0], [1.0, 0.0]])
    queries = np.array([[0.0, 2.0], [0.0, 0.0], [1.0, 0.0], [-1.0, 0.0]])
    expected = np.array([[0.8, 0.0, 0.0], [0.0, 0.0, 0.0], [0.6, 0.0, 1.0], [-0.6, 0.0, -1.0]])
    if method == "shuffled_query":
        expected = expected[np.random.default_rng(7).permutation(len(queries))]
    model = RetrievalEstimator(method, random_state=7).fit(kind(gallery))
    assert model.n_features_in_ == 2
    adapter = GallerySimilarityTransformer(method, random_state=7).fit(kind(gallery))
    np.testing.assert_allclose(adapter.transform(kind(queries)), expected, atol=1e-15)
    np.testing.assert_allclose(model.predict(kind(queries)), expected, atol=1e-15)


@pytest.mark.parametrize(
    "model",
    [MorphologyEmbedder(), AlignmentEstimator(), RetrievalEstimator(), NeuralProjection(epochs=1)],
)
def test_columns_pairing_and_failed_refits(model):
    frame = pd.DataFrame({"area": [1.0, 2.0, 3.0], "radius": [1.0, 0.0, 2.0]})
    model.fit(frame, frame)
    np.testing.assert_array_equal(model.feature_names_in_, frame.columns)
    apply = getattr(model, "predict", None) or model.transform
    with pytest.raises(ValueError, match="column order"):
        apply(frame[["radius", "area"]])
    with pytest.raises(ValueError, match="dimension"):
        apply(frame[["radius"]])
    with pytest.raises(ValueError, match="Duplicate"):
        model.fit(frame.set_axis(["x", "x"], axis=1), frame)
    with pytest.raises(NotFittedError):
        check_is_fitted(model)
    with pytest.raises(NotFittedError):
        apply(frame)
    if isinstance(model, (AlignmentEstimator, NeuralProjection)):
        with pytest.raises(ValueError, match="indices"):
            model.fit(frame, frame.iloc[::-1])
        with pytest.raises(NotFittedError):
            check_is_fitted(model)


@pytest.mark.parametrize("method", ["ridge", "cca", "pls", "mlp_projection"])
def test_single_morphology_coordinate_is_a_matrix(method):
    x = np.array([[1.0, 0.0], [0.0, 1.0], [2.0, 1.0], [1.0, 2.0]])
    y = np.array([[1.0], [0.5], [0.75], [1.5]])
    result = AlignmentEstimator(method, n_components=1, epochs=2).fit(x, y).predict(x[:2])
    assert result.shape == (2, 1)
    assert np.isfinite(result).all()
    if method == "ridge":
        centered = x - x.mean(axis=0)
        coef = np.linalg.solve(centered.T @ centered + np.eye(2), centered.T @ (y - y.mean(axis=0)))
        np.testing.assert_allclose(result, centered[:2] @ coef + y.mean(axis=0), atol=1e-12)


@pytest.mark.parametrize("model", [AlignmentEstimator(), NeuralProjection(epochs=1)])
def test_constant_float32_targets_cannot_gain_variance_from_summation(model):
    x = np.arange(200, dtype=np.float32).reshape(100, 2)
    y = np.full_like(x, 1111.01)
    with pytest.raises(ValueError, match="Degenerate"):
        model.fit(x, y)
    with pytest.raises(NotFittedError):
        check_is_fitted(model)


def test_missing_identity_is_never_an_exact_match():
    symbols = [None, np.nan, pd.NA, " ", "<NA>", "null", pd.NaT, "GENE"]
    expected = np.zeros((len(symbols),) * 2)
    expected[-1, -1] = 1
    np.testing.assert_array_equal(
        RetrievalEstimator("exact_gene").fit(symbols).predict(symbols), expected
    )


def test_bm25_short_documents_and_empty_corpus():
    model = BM25Retriever(k1=1.5, b=1.0).fit(["", "cell"])
    np.testing.assert_allclose(model.predict(["cell"]), [[0.0, np.log(2.0) * 2.5 / 4.0]])
    np.testing.assert_array_equal(
        BM25Retriever(b=1.0).fit(["", ""]).predict(["cell"]), [[0.0, 0.0]]
    )
    model.set_params(b=0.5)
    with pytest.raises(ValueError, match="Parameters changed"):
        model.predict(["cell"])
    for estimator in [model, TfidfTextEmbedder().fit(["word"])]:
        with pytest.raises(ValueError):
            estimator.fit([])
        with pytest.raises(NotFittedError):
            check_is_fitted(estimator)


def test_nullable_labels_and_unobserved_treatments_do_not_change_gallery():
    queries = pd.DataFrame(
        {
            "query_id": ["q", "missing"],
            "record_id": [pd.NA, "other"],
            "treatment": pd.array(["a", pd.NA], dtype="string"),
        }
    )
    candidates = pd.DataFrame(
        {
            "record_id": ["w1", "w2", "w3"],
            "treatment": pd.Categorical(["a", "a", "b"], categories=["a", "b", "absent"]),
        }
    )
    result = MetricEvaluator((1,), "treatment").evaluate(
        [[1.0, 0.5, 0.75], [0.0, 0.0, 0.0]], queries, candidates, SplitSpec(exclude=())
    )
    assert result.per_query.n_candidates.tolist() == [2, 2]
    assert result.per_query.n_positives.tolist() == [1, 0]
    assert result.summary["mAP"] == 0.5  # tied treatment scores, threshold-based AP
    assert result.per_query.exclusion_reason.iloc[1] == "missing_query_treatment"


@pytest.mark.parametrize("value", [np.inf, np.nan, -0.1, 1.1])
def test_bootstrap_rejects_contradictory_evaluable_rows(value):
    frame = pd.DataFrame(
        {"query_id": ["q", "x"], "average_precision": [0.2, value], "evaluable": [True, True]}
    )
    with pytest.raises(ValueError):
        QueryBootstrap(n_resamples=2).evaluate(frame)


@pytest.mark.parametrize("estimand,expected", [("query_weighted", 0.75), ("equal_treatment", 0.5)])
def test_paired_difference_and_interval_target_same_estimand(tmp_path, estimand, expected):
    a = pd.DataFrame(
        {
            "query_id": list("abcd"),
            "treatment": list("AAAB"),
            "average_precision": [1.0, 1.0, 1.0, 0.0],
            "evaluable": [True] * 4,
        }
    )
    b = a.assign(average_precision=0.0).iloc[::-1]
    result = aggregate_results(
        a,
        exclusions=pd.DataFrame(columns=["query_id", "reason"]),
        provenance={},
        output=tmp_path / "summary",
        baseline=b,
        bootstrap=QueryBootstrap(n_resamples=10, estimand=estimand),
    )
    assert result["paired_estimand"] == estimand
    assert result["paired_difference"] == result["paired_bootstrap"]["estimate"] == expected


@pytest.mark.parametrize("objective", ["mse", "contrastive"])
def test_final_loss_including_noop_resume(tmp_path, objective):
    x, y = np.random.default_rng(42).normal(size=(2, 6, 3))
    groups = np.repeat(np.arange(3), 2)
    checkpoint = tmp_path / "projection.npz"

    def run():
        return NeuralProjection(objective, epochs=2, temperature=0.02).fit(
            x, y, group_ids=groups, checkpoint=checkpoint
        )

    model = run()
    predicted = model.predict(x)
    if objective == "mse":
        expected = np.mean((predicted - y) ** 2)
    else:

        def unit(a):
            return a / np.maximum(np.linalg.norm(a, axis=1, keepdims=True), 1e-12)

        logp = log_softmax(unit(predicted) @ unit(y).T / 0.02, axis=1)
        expected = -logp[groups[:, None] == groups[None, :]].mean()
    assert model.state_metadata_["final_loss"] == pytest.approx(expected, abs=1e-12)
    assert run().state_metadata_ == model.state_metadata_


def test_pipeline_rejects_missing_membership_and_nested_parameter_drift():
    train = pd.DataFrame(
        {
            "record_id": ["record11", "record12", "record13"],
            "dataset": "synthetic",
            "source": "src1",
            "batch": "batch1",
            "plate": "plate1",
            "well": ["A01", "A02", "A03"],
            "treatment": ["drug11", "drug12", "drug13"],
            "split": pd.array(["train"] * 3, dtype="string"),
            "Metadata_pert_type": ["first", "second", "third"],
        }
    )
    gallery = train.assign(
        record_id=["record21", "record22", "record23"], plate="plate2", split="test"
    )
    model = BenchmarkPipeline(synthetic=True, alignment=AlignmentEstimator())
    model.fit(train, np.eye(3), gallery=gallery, gallery_y=np.eye(3))
    model.set_params(alignment__alpha=3.0)
    with pytest.raises(ValueError, match="Parameters changed"):
        model.predict(gallery)
    train.loc[0, "split"] = pd.NA
    with pytest.raises(ValueError, match="membership"):
        model.fit(train, np.eye(3), gallery=gallery, gallery_y=np.eye(3))
    with pytest.raises(NotFittedError):
        check_is_fitted(model)
    policy = QueryPolicyTransformer().fit(train).set_params(policy="M0_GENE_AWARE_V1")
    with pytest.raises(ValueError, match="Parameters changed"):
        policy.transform(train)


@pytest.mark.parametrize(
    "kind,field",
    [
        ("held_out_gene", "gene"),
        ("held_out_compound", "compound"),
        ("held_out_treatment", "treatment"),
    ],
)
def test_split_uses_contract_normalization(kind, field):
    base = pd.DataFrame({field: ["G01"], "species": ["human"]})
    split = SplitSpec(kind)
    with pytest.raises(ValueError, match="leakage"):
        split.validate(base, base.assign(**{field: [" Ｇ01 "]}))
    for other in ("g01", "G1"):
        split.validate(base, base.assign(**{field: [other]}))


def test_same_treatment_filter_cannot_be_bypassed_by_unicode():
    from perturb_lm.sklearn_api.splits import candidate_exclusions

    query = pd.Series({"treatment": "T"})
    candidates = pd.DataFrame({"treatment": [" Ｔ ", "t"]})
    assert candidate_exclusions(query, candidates, SplitSpec(exclude=("same_treatment",))) == [
        ("same_treatment",),
        (),
    ]


@pytest.mark.parametrize("invalid", [np.nan, np.inf, -0.1, 1.01])
def test_invalid_baseline_cannot_hide_outside_evaluable_intersection(tmp_path, invalid):
    values = pd.DataFrame({"query_id": ["q"], "evaluable": [False], "average_precision": [np.nan]})
    with pytest.raises(ValueError, match="aseline"):
        aggregate_results(
            values,
            exclusions=pd.DataFrame({"query_id": ["q"], "reason": ["excluded"]}),
            provenance={},
            output=tmp_path / "output",
            baseline=values.assign(evaluable=True, average_precision=invalid),
        )
    assert not (tmp_path / "output").exists()
