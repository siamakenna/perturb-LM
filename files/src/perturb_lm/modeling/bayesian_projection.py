"""Conjugate Normal-Inverse-Wishart text-to-morphology projection.

This module replaces a hand-fixed ridge penalty with a Bayesian prior whose
tightness is chosen by maximizing the marginal likelihood (the "evidence"), in
the style of Giannone, Lenza and Primiceri (2015, "Prior Selection for Vector
Autoregressions", Review of Economics and Statistics).

Model (training rows only, after centering text and morphology):

    Y = X B + E,     rows of E ~ N(0, Sigma) independently
    B | Sigma ~ MN(0, Omega, Sigma)      i.e. vec(B) | Sigma ~ N(0, Sigma kron Omega)
    Sigma ~ IW(Psi, d)
    Omega = lambda^2 * diag(1 / s_j^2)   (Minnesota-style scaling by text-dimension variance)

The posterior mean of B is a generalized ridge estimator,
``(X'X + Omega^{-1})^{-1} X'Y``; the difference from the historical fixed-alpha
ridge is that the penalty's strength (lambda) is estimated from the training
data by maximizing log p(Y | X, lambda), which is available in closed form.

There are no lags here: this is the cross-sectional multivariate-regression
version of the conjugate BVAR prior, not a vector autoregression.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np

DEFAULT_LAMBDA_GRID = tuple(float(value) for value in np.logspace(-3, 1, 41))


@dataclass
class ConjugateNIWProjection:
    """Matrix-normal / inverse-Wishart regression with evidence-selected tightness.

    Parameters
    ----------
    lambda_grid:
        Candidate overall-tightness values (prior standard-deviation scale).
    hyperprior:
        ``"flat"`` maximizes the marginal likelihood; ``"gamma"`` maximizes the
        marginal likelihood plus a Gamma log-density on lambda, as in GLP (2015).
    hyperprior_mode, hyperprior_sd:
        Mode and standard deviation of the Gamma hyperprior when it is used.
    variance_floor:
        Lower bound on per-column variances used for scaling, to avoid division
        by zero for constant columns.
    """

    lambda_grid: tuple[float, ...] = DEFAULT_LAMBDA_GRID
    hyperprior: str = "flat"
    hyperprior_mode: float = 0.2
    hyperprior_sd: float = 0.4
    variance_floor: float = 1e-8
    selected_lambda_: float | None = field(default=None, init=False)
    log_evidence_: np.ndarray | None = field(default=None, init=False)
    fit_metadata_: dict[str, Any] | None = field(default=None, init=False)

    def fit(self, text_embeddings: np.ndarray, morphology: np.ndarray) -> ConjugateNIWProjection:
        x = np.asarray(text_embeddings, dtype=float)
        y = np.asarray(morphology, dtype=float)
        if x.ndim != 2 or y.ndim != 2 or x.shape[0] != y.shape[0]:
            raise ValueError("Text and morphology training rows must be paired 2-D arrays.")
        n_rows, n_text = x.shape
        n_morph = y.shape[1]
        if n_rows < 3:
            raise ValueError("Bayesian projection needs at least three training rows.")
        if self.hyperprior not in {"flat", "gamma"}:
            raise ValueError("hyperprior must be 'flat' or 'gamma'.")
        grid = np.asarray(sorted(set(float(v) for v in self.lambda_grid)), dtype=float)
        if grid.size == 0 or np.any(grid <= 0):
            raise ValueError("lambda_grid must contain positive values.")

        # Flat prior on the intercept is handled by centering; it costs one degree
        # of freedom, so the effective sample size is n - 1.
        self.x_mean_ = x.mean(axis=0)
        self.y_mean_ = y.mean(axis=0)
        x_c = x - self.x_mean_
        y_c = y - self.y_mean_
        t_eff = n_rows - 1

        # Minnesota-style scaling: s_j^2 is the variance of text dimension j.
        self.x_scale_ = np.sqrt(np.maximum(x_c.var(axis=0, ddof=1), self.variance_floor))
        z = x_c / self.x_scale_  # In z-coordinates the prior covariance is lambda^2 I.

        # Inverse-Wishart prior: d = m + 2 is the smallest integer giving a finite
        # prior mean, and Psi = (d - m - 1) diag(sigma_hat^2) makes E[Sigma] = diag(sigma_hat^2).
        self.prior_dof_ = n_morph + 2
        sigma2 = np.maximum(y_c.var(axis=0, ddof=1), self.variance_floor)
        psi_diag = (self.prior_dof_ - n_morph - 1) * sigma2

        # One eigendecomposition of Z'Z serves every lambda on the grid.
        gram = z.T @ z
        eigenvalues, eigenvectors = np.linalg.eigh(gram)
        eigenvalues = np.clip(eigenvalues, 0.0, None)
        w = eigenvectors.T @ (z.T @ y_c)  # k x m, rotated cross-moment V'Z'Y
        yty = y_c.T @ y_c

        log_evidence = np.array(
            [
                _log_marginal_likelihood(
                    lam,
                    eigenvalues=eigenvalues,
                    rotated_cross=w,
                    yty=yty,
                    psi_diag=psi_diag,
                    dof=self.prior_dof_,
                    t_eff=t_eff,
                )
                for lam in grid
            ]
        )
        objective = log_evidence.copy()
        if self.hyperprior == "gamma":
            shape, scale = _gamma_shape_scale(self.hyperprior_mode, self.hyperprior_sd)
            objective = objective + _gamma_log_density(grid, shape=shape, scale=scale)
        best = int(np.argmax(objective))
        lam = float(grid[best])

        shrink = 1.0 / (eigenvalues + lam**-2)
        coef_z = eigenvectors @ (shrink[:, None] * w)  # posterior mean in z-coordinates
        self.coef_ = coef_z / self.x_scale_[:, None]  # back to original text coordinates
        self.selected_lambda_ = lam
        self.lambda_grid_ = grid
        self.log_evidence_ = log_evidence
        effective_dof = float(np.sum(eigenvalues * shrink))
        warnings = []
        if best in {0, len(grid) - 1}:
            warnings.append(
                "Selected lambda is on the edge of the grid; widen lambda_grid before "
                "interpreting the selected tightness."
            )
        self.fit_metadata_ = {
            "projection_type": "conjugate_normal_inverse_wishart",
            "hyperparameter_selection": (
                "marginal_likelihood"
                if self.hyperprior == "flat"
                else "marginal_likelihood_plus_gamma_hyperprior"
            ),
            "selected_lambda": lam,
            "equivalent_ridge_penalty_in_z_coordinates": float(lam**-2),
            "effective_degrees_of_freedom": effective_dof,
            "n_fit_rows": int(n_rows),
            "text_dimension": int(n_text),
            "morphology_dimension": int(n_morph),
            "prior_degrees_of_freedom": int(self.prior_dof_),
            "lambda_grid": [float(v) for v in grid],
            "log_evidence": [float(v) if np.isfinite(v) else None for v in log_evidence],
            "lambda_grid_min": float(grid.min()),
            "lambda_grid_max": float(grid.max()),
            "warnings": warnings,
        }
        return self

    def predict(self, text_embeddings: np.ndarray) -> np.ndarray:
        if self.selected_lambda_ is None:
            raise ValueError("ConjugateNIWProjection must be fitted before predict.")
        x = np.asarray(text_embeddings, dtype=float)
        if x.shape[1] != self.coef_.shape[0]:
            raise ValueError("Text dimension differs from the fitted projection.")
        return (x - self.x_mean_) @ self.coef_ + self.y_mean_


def log_marginal_likelihood_direct(
    x: np.ndarray,
    y: np.ndarray,
    omega: np.ndarray,
    psi: np.ndarray,
    dof: int,
) -> float:
    """Reference implementation of log p(Y | X) via the matrix-t density.

    Used by tests to check the fast eigen-decomposition implementation. Assumes
    ``x`` and ``y`` are already centered and ``omega`` and ``psi`` are full matrices.
    """

    t_rows, n_morph = y.shape
    a_matrix = np.eye(t_rows) + x @ omega @ x.T
    _, logdet_a = np.linalg.slogdet(a_matrix)
    _, logdet_psi = np.linalg.slogdet(psi)
    s_matrix = psi + y.T @ np.linalg.solve(a_matrix, y)
    _, logdet_s = np.linalg.slogdet(s_matrix)
    return float(
        -0.5 * t_rows * n_morph * np.log(np.pi)
        + multigammaln(0.5 * (t_rows + dof), n_morph)
        - multigammaln(0.5 * dof, n_morph)
        - 0.5 * n_morph * logdet_a
        + 0.5 * dof * logdet_psi
        - 0.5 * (t_rows + dof) * logdet_s
    )


def _log_marginal_likelihood(
    lam: float,
    *,
    eigenvalues: np.ndarray,
    rotated_cross: np.ndarray,
    yty: np.ndarray,
    psi_diag: np.ndarray,
    dof: int,
    t_eff: int,
) -> float:
    n_morph = yty.shape[0]
    prior_precision = lam**-2
    # log|I + Z Omega_z Z'| = log|Omega_z| + log|Z'Z + Omega_z^{-1}| = sum log(1 + lam^2 e_j)
    logdet_a = float(np.sum(np.log1p(lam**2 * eigenvalues)))
    # Y'(I + Z Omega_z Z')^{-1} Y = Y'Y - W' diag(1/(e + lam^-2)) W   (Woodbury)
    shrink = 1.0 / (eigenvalues + prior_precision)
    quadratic = rotated_cross.T @ (shrink[:, None] * rotated_cross)
    s_matrix = np.diag(psi_diag) + yty - quadratic
    sign, logdet_s = np.linalg.slogdet(s_matrix)
    if sign <= 0:
        return -np.inf
    logdet_psi = float(np.sum(np.log(psi_diag)))
    return float(
        -0.5 * t_eff * n_morph * np.log(np.pi)
        + multigammaln(0.5 * (t_eff + dof), n_morph)
        - multigammaln(0.5 * dof, n_morph)
        - 0.5 * n_morph * logdet_a
        + 0.5 * dof * logdet_psi
        - 0.5 * (t_eff + dof) * logdet_s
    )


def multigammaln(a: float, dimension: int) -> float:
    """Log of the multivariate gamma function Gamma_p(a), with p = ``dimension``.

    log Gamma_p(a) = p(p-1)/4 * log(pi) + sum_{j=1}^{p} log Gamma(a + (1 - j)/2).
    Requires a > (p - 1)/2.
    """

    if a <= 0.5 * (dimension - 1):
        raise ValueError("multigammaln requires a > (dimension - 1) / 2.")
    return 0.25 * dimension * (dimension - 1) * math.log(math.pi) + sum(
        math.lgamma(a + 0.5 * (1 - j)) for j in range(1, dimension + 1)
    )


def _gamma_log_density(values: np.ndarray, *, shape: float, scale: float) -> np.ndarray:
    """Log density of Gamma(shape, scale) evaluated at positive ``values``."""

    values = np.asarray(values, dtype=float)
    return (
        (shape - 1.0) * np.log(values)
        - values / scale
        - math.lgamma(shape)
        - shape * math.log(scale)
    )


def _gamma_shape_scale(mode: float, sd: float) -> tuple[float, float]:
    """Gamma(shape k, scale theta) with the given mode and standard deviation.

    mode = (k - 1) theta and variance = k theta^2, so theta solves
    theta^2 + mode * theta - sd^2 = 0.
    """

    if mode <= 0 or sd <= 0:
        raise ValueError("Gamma hyperprior mode and sd must be positive.")
    theta = (-mode + np.sqrt(mode**2 + 4 * sd**2)) / 2
    shape = mode / theta + 1
    return float(shape), float(theta)
