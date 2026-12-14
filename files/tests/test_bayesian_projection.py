import math

import numpy as np
import pytest
from sklearn.linear_model import Ridge

from perturb_lm.modeling.bayesian_projection import (
    ConjugateNIWProjection,
    _gamma_log_density,
    _gamma_shape_scale,
    _log_marginal_likelihood,
    log_marginal_likelihood_direct,
    multigammaln,
)


def _multivariate_t_logpdf(y, scale, df):
    n = len(y)
    _, logdet = np.linalg.slogdet(scale)
    quad = float(y @ np.linalg.solve(scale, y))
    return (
        math.lgamma((df + n) / 2)
        - math.lgamma(df / 2)
        - 0.5 * n * math.log(df * math.pi)
        - 0.5 * logdet
        - 0.5 * (df + n) * math.log1p(quad / df)
    )


def _toy(seed=0, n=40, k=5, m=3, signal=1.0):
    rng = np.random.default_rng(seed)
    x = rng.normal(size=(n, k)) * rng.uniform(0.5, 2.0, size=k)
    b = rng.normal(size=(k, m)) * signal
    y = x @ b + rng.normal(scale=0.5, size=(n, m))
    return x - x.mean(0), y - y.mean(0)


@pytest.mark.parametrize("lam", [0.05, 0.3, 2.0])
def test_fast_evidence_matches_direct_matrix_t_density(lam):
    x, y = _toy()
    n, m = y.shape
    s = np.sqrt(x.var(axis=0, ddof=1))
    z = x / s
    dof = m + 2
    psi_diag = (dof - m - 1) * y.var(axis=0, ddof=1)
    eigenvalues, eigenvectors = np.linalg.eigh(z.T @ z)
    fast = _log_marginal_likelihood(
        lam,
        eigenvalues=eigenvalues,
        rotated_cross=eigenvectors.T @ (z.T @ y),
        yty=y.T @ y,
        psi_diag=psi_diag,
        dof=dof,
        t_eff=n,
    )
    omega = lam**2 * np.diag(1.0 / s**2)  # prior covariance in original coordinates
    direct = log_marginal_likelihood_direct(x, y, omega, np.diag(psi_diag), dof)
    assert fast == pytest.approx(direct, rel=1e-9, abs=1e-7)


def test_single_output_evidence_is_multivariate_t():
    x, y = _toy(m=1)
    n = len(y)
    lam, dof, psi = 0.7, 3, 0.9
    omega = lam**2 * np.eye(x.shape[1])
    direct = log_marginal_likelihood_direct(x, y, omega, np.array([[psi]]), dof)
    scale = (psi / dof) * (np.eye(n) + x @ omega @ x.T)
    reference = _multivariate_t_logpdf(y[:, 0], scale, dof)
    assert direct == pytest.approx(reference, rel=1e-9)


def test_posterior_mean_equals_generalized_ridge():
    x, y = _toy(seed=1)
    model = ConjugateNIWProjection(lambda_grid=(0.4,)).fit(x, y)
    scale = np.sqrt(x.var(axis=0, ddof=1))
    ridge = Ridge(alpha=0.4**-2).fit(x / scale, y)
    np.testing.assert_allclose(model.predict(x), ridge.predict(x / scale), atol=1e-8)


def test_evidence_prefers_tight_prior_without_signal_and_loose_prior_with_signal():
    x0, y0 = _toy(seed=2, n=200, signal=0.0)
    x1, y1 = _toy(seed=2, n=200, signal=3.0)
    noise = ConjugateNIWProjection().fit(x0, y0)
    signal = ConjugateNIWProjection().fit(x1, y1)
    assert noise.selected_lambda_ < signal.selected_lambda_
    assert noise.fit_metadata_["effective_degrees_of_freedom"] < signal.fit_metadata_[
        "effective_degrees_of_freedom"
    ]


def test_gamma_hyperprior_has_requested_mode_and_sd():
    shape, theta = _gamma_shape_scale(0.2, 0.4)
    assert (shape - 1) * theta == pytest.approx(0.2)
    assert np.sqrt(shape) * theta == pytest.approx(0.4)
    x, y = _toy(seed=3)
    model = ConjugateNIWProjection(hyperprior="gamma").fit(x, y)
    assert model.fit_metadata_["hyperparameter_selection"].endswith("gamma_hyperprior")


def test_edge_of_grid_is_reported():
    x, y = _toy(seed=4, n=200, signal=5.0)
    model = ConjugateNIWProjection(lambda_grid=(1e-4, 2e-4)).fit(x, y)
    assert model.fit_metadata_["warnings"]


def test_multigammaln_reduces_to_lgamma_and_obeys_recursion():
    assert multigammaln(3.7, 1) == pytest.approx(math.lgamma(3.7))
    # Gamma_p(a) = pi^{(p-1)/2} Gamma(a) Gamma_{p-1}(a - 1/2)
    lhs = multigammaln(5.0, 4)
    rhs = 1.5 * math.log(math.pi) + math.lgamma(5.0) + multigammaln(4.5, 3)
    assert lhs == pytest.approx(rhs)


def test_gamma_log_density_integrates_to_one():
    grid = np.linspace(1e-6, 20, 400001)
    density = np.exp(_gamma_log_density(grid, shape=2.5, scale=0.7))
    area = float(np.sum(0.5 * (density[1:] + density[:-1]) * np.diff(grid)))
    assert area == pytest.approx(1.0, abs=1e-4)
