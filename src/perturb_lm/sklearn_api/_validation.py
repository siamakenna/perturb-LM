"""Shared estimator guards across the supported NumPy and scikit-learn versions."""

from __future__ import annotations

from copy import deepcopy
from functools import wraps

import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator
from sklearn.utils.validation import check_array


def _clear_fit(model):
    for name in tuple(vars(model)):
        if name.endswith("_") and not name.startswith("__"):
            delattr(model, name)


def fresh_fit(fit):
    """A failed refit must leave no usable state or spurious sklearn fitted flag."""

    @wraps(fit)
    def wrapped(self, *args, **kwargs):
        _clear_fit(self)
        try:
            result = fit(self, *args, **kwargs)
            self.fitted_params_ = _parameters(self)
            return result
        except Exception:
            _clear_fit(self)
            raise

    return wrapped


def _parameters(model):
    # Capture nested constructor parameters, never the fitted gallery or model weights.
    return {
        name: (type(value), _parameters(value))
        if isinstance(value, BaseEstimator)
        else deepcopy(value)
        for name, value in model.get_params(deep=False).items()
    }


def check_parameters(model):
    if _parameters(model) != model.fitted_params_:
        raise ValueError("Parameters changed after fit; refit on training/reference data")


def numeric_features(model, X, *, reset, sparse=False):
    """Use the public array API available before sklearn 1.6 and preserve column identities."""
    columns = X.columns if isinstance(X, pd.DataFrame) else None
    if columns is not None and not columns.is_unique:
        raise ValueError("Duplicate feature names are ambiguous")
    values = check_array(X, accept_sparse="csr" if sparse else False)
    if reset:
        model.n_features_in_ = values.shape[1]
        if columns is not None:
            model.columns_in_ = columns.copy(deep=True)
            if all(isinstance(key, str) for key in columns):
                model.feature_names_in_ = columns.to_numpy(dtype=object, copy=True)
    elif values.shape[1] != model.n_features_in_:
        raise ValueError(
            f"X has {values.shape[1]} features, but {type(model).__name__} is expecting "
            f"{model.n_features_in_} features as input (feature dimension mismatch)"
        )
    elif (
        columns is not None
        and hasattr(model, "columns_in_")
        and not model.columns_in_.equals(columns)
    ):
        raise ValueError("Feature column order differs from fit")
    return values


def check_pairing(X, y):
    if isinstance(X, pd.DataFrame) and isinstance(y, (pd.Series, pd.DataFrame)):
        if not X.index.equals(y.index) or not X.index.is_unique:
            raise ValueError("Paired indices must be unique and match in order")


def has_variation(values):
    # Float32 summation can invent a nonzero standard deviation for a constant column.
    varying = np.min(values, axis=0) != np.max(values, axis=0)
    return bool(np.any(varying & (np.std(values, axis=0, dtype=np.float64) > 1e-12)))
