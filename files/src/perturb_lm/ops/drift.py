"""Drift and QC monitoring for new plates against a reference set of profiles.

For each morphology feature, compare a new batch with the reference using
(i) the standardized mean difference, SMD = (mean_new - mean_ref) / sd_ref, and
(ii) the population stability index over reference deciles,
PSI = sum_b (p_new,b - p_ref,b) * ln(p_new,b / p_ref,b).
Rule-of-thumb flags: |SMD| > 0.5 or PSI > 0.25 for a feature; a plate is
flagged when more than ``max_flagged_share`` of its features are flagged.
These thresholds are conventions to tune on historical plates, not statistical tests.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def feature_drift(
    reference: pd.DataFrame,
    new: pd.DataFrame,
    features: list[str],
    *,
    bins: int = 10,
    smd_threshold: float = 0.5,
    psi_threshold: float = 0.25,
) -> pd.DataFrame:
    rows = []
    for feature in features:
        ref = pd.to_numeric(reference[feature], errors="coerce").dropna().to_numpy()
        cur = pd.to_numeric(new[feature], errors="coerce").dropna().to_numpy()
        if len(ref) < bins or len(cur) == 0:
            continue
        sd = ref.std(ddof=1) or 1.0
        smd = (cur.mean() - ref.mean()) / sd
        edges = np.unique(np.quantile(ref, np.linspace(0, 1, bins + 1)))
        edges[0], edges[-1] = -np.inf, np.inf
        p_ref = np.histogram(ref, edges)[0] / len(ref)
        p_cur = np.histogram(cur, edges)[0] / len(cur)
        p_ref, p_cur = np.clip(p_ref, 1e-6, None), np.clip(p_cur, 1e-6, None)
        psi = float(np.sum((p_cur - p_ref) * np.log(p_cur / p_ref)))
        rows.append(
            {
                "feature": feature,
                "smd": float(smd),
                "psi": psi,
                "flagged": bool(abs(smd) > smd_threshold or psi > psi_threshold),
            }
        )
    return pd.DataFrame(rows)


def plate_drift_report(
    reference: pd.DataFrame,
    new: pd.DataFrame,
    features: list[str],
    *,
    plate_column: str = "plate",
    max_flagged_share: float = 0.10,
) -> pd.DataFrame:
    """One row per new plate: share of drifted features and an overall flag."""

    rows = []
    for plate, group in new.groupby(plate_column):
        drift = feature_drift(reference, group, features)
        share = float(drift["flagged"].mean()) if len(drift) else 0.0
        rows.append(
            {
                "plate": plate,
                "n_profiles": int(len(group)),
                "flagged_feature_share": share,
                "median_abs_smd": float(drift["smd"].abs().median()) if len(drift) else 0.0,
                "max_psi": float(drift["psi"].max()) if len(drift) else 0.0,
                "plate_flagged": share > max_flagged_share,
            }
        )
    return pd.DataFrame(rows)
