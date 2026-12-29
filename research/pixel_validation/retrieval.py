"""Offline, shared comparison functions. The ranker never takes an answer key."""

import numpy as np
from scipy.stats import rankdata
from sklearn.metrics import average_precision_score
from sklearn.preprocessing import StandardScaler

PHRASES = {
    "many nuclei": (0, 1),
    "few nuclei": (0, -1),
    "large nuclei": (1, 1),
    "small nuclei": (1, -1),
    "elongated nuclei": (2, 1),
    "round nuclei": (2, -1),
    "high solidity nuclei": (3, 1),
    "low solidity nuclei": (3, -1),
}


def distances(ref, q):
    """Gallery-standardized Euclidean distance for like features only."""
    ref, q = np.asarray(ref), np.asarray(q)
    if ref.ndim != 2 or q.shape != (ref.shape[1],) or len(ref) < 2:
        raise ValueError("Provide a compatible query and at least two reference rows")
    if not np.isfinite(ref).all() or not np.isfinite(q).all():
        raise ValueError("Nonfinite measurement")
    s = StandardScaler().fit(ref)
    return np.linalg.norm(s.transform(ref) - s.transform(q[None]), axis=1)


def visual_scores(phrase, fields, reference, calibration):
    """Use count and median area, eccentricity and solidity, in that order."""
    if phrase not in PHRASES:
        raise ValueError("Unrecognized visual phrase")
    fields, reference, calibration = map(np.asarray, (fields, reference, calibration))
    if (
        fields.ndim != 2
        or fields.shape[1] != 4
        or reference.shape != (4,)
        or calibration.ndim != 2
        or calibration.shape[1] != 4
    ):
        raise ValueError("Expected four traits")
    scale = calibration.std(0)
    if not all(np.isfinite(x).all() for x in [fields, reference, scale]) or np.any(scale <= 0):
        raise ValueError("Invalid calibration or measurements")
    axis, sign = PHRASES[phrase]
    text = sign * fields[:, axis]
    image = -np.linalg.norm((fields - reference) / scale, axis=1)
    return {"descriptor": text, "image": image, "mean_rank": rankdata(text) + rankdata(image)}


def evaluate(y, s):
    """Binary relevance and distances on a prefiltered pool. Smaller distance wins."""
    y, s = np.asarray(y), np.asarray(s)
    if (
        y.shape != s.shape
        or y.ndim != 1
        or not np.isin(y, [0, 1]).all()
        or not np.isfinite(s).all()
    ):
        raise ValueError("Provide aligned binary relevance and finite distances")
    y = y.astype(bool)
    if not y.any():
        return [np.nan] * 4
    ap = average_precision_score(y, -s)
    np.testing.assert_allclose(ap, np.mean([y[s <= t].mean() for t in s[y]]), rtol=0, atol=1e-12)
    n = len(y)
    p = int(y.sum())
    h = np.sum(1 / np.arange(1, n + 1))
    rand = (h + (n - h) * (p - 1) / (n - 1)) / n if n > 1 else 1
    return ap, y[s == s.min()].mean(), rand, 1 + sum(s < s[y].min())
