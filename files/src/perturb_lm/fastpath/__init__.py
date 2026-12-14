"""Fast scoring and bootstrap kernels with NumPy and optional C++ backends."""

from perturb_lm.fastpath.api import (
    BACKENDS,
    bootstrap_interval,
    resolve_backend,
    score_profile_queries_fast,
)

__all__ = ["BACKENDS", "bootstrap_interval", "resolve_backend", "score_profile_queries_fast"]
