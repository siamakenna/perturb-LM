"""Build a search index over treatments.

The index stores, for every treatment: its metadata, its morphology centroid
(standardized with statistics fit on the indexed profiles), and a text-to-
morphology bridge (the conjugate Normal-Inverse-Wishart projection, chosen
because it is closed-form, needs no tuning loop, and saves as plain arrays).
Everything is written as NumPy arrays, CSV, and JSON; no pickles, so loading an
index never executes code.

The index also stores the identifier universe used to reject leaky queries
(treatment IDs, compound IDs, SMILES, target sequences, plates, wells). The
index directory is therefore private data and must not be published.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from perturb_lm.modeling.bayesian_projection import ConjugateNIWProjection
from perturb_lm.modeling.phase3c import (
    PROHIBITED_QUERY_FIELDS,
    build_identifier_stripped_query_table,
    filter_phase3c_labeled_profiles,
)
from perturb_lm.modeling.preprocessing import MorphologyPreprocessor

INDEX_VERSION = "perturb_lm_search_index_v1"


def feature_group(name: str) -> str:
    """Compartment and feature type, e.g. 'Cells_AreaShape_Area' -> 'Cells_AreaShape'."""

    parts = str(name).split("_")
    return "_".join(parts[:2]) if len(parts) >= 2 else str(name)


def build_search_index(
    profiles: pd.DataFrame,
    *,
    encoder: Any,
    out_dir: Path | str,
    feature_columns: list[str],
    encoder_identity: dict[str, Any],
    label_column: str = "treatment",
    gene_column: str = "Metadata_gene",
    label: str = "",
) -> Path:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    labeled, _ = filter_phase3c_labeled_profiles(profiles, label_column=label_column)
    preprocessor = MorphologyPreprocessor().fit(
        labeled, feature_columns=feature_columns, fit_split="index"
    )
    y = preprocessor.transform(labeled)
    features = list(preprocessor.feature_columns_)

    queries = build_identifier_stripped_query_table(labeled, label_column=label_column)
    text_of = queries.set_index("target_label")["query_text"].astype(str).to_dict()
    labels = labeled[label_column].astype(str).to_numpy()
    x = np.asarray(encoder.encode([text_of[t] for t in labels]), dtype=float)
    bridge = ConjugateNIWProjection().fit(x, y)

    treatments = sorted(set(labels))
    index_of = {t: i for i, t in enumerate(treatments)}
    sums = np.zeros((len(treatments), y.shape[1]))
    np.add.at(sums, np.array([index_of[t] for t in labels]), y)
    counts = pd.Series(labels).value_counts().reindex(treatments).to_numpy(dtype=float)
    centroids = sums / counts[:, None]

    first = labeled.drop_duplicates(label_column).set_index(label_column)
    table = pd.DataFrame(
        {
            "treatment": treatments,
            "gene": [
                str(first.at[t, gene_column]) if gene_column in first else "" for t in treatments
            ],
            "pert_type": [
                str(first.at[t, "Metadata_pert_type"]) if "Metadata_pert_type" in first else ""
                for t in treatments
            ],
            "n_profiles": counts.astype(int),
            "n_plates": [
                int(labeled.loc[labels == t, "plate"].nunique()) if "plate" in labeled else 0
                for t in treatments
            ],
            "permitted_text": [text_of[t] for t in treatments],
        }
    )
    table.to_csv(out / "treatments.csv", index=False)

    groups = [feature_group(f) for f in features]
    np.savez_compressed(
        out / "index.npz",
        centroids=centroids,
        features=np.array(features),
        feature_groups=np.array(groups),
        impute_medians=preprocessor.imputer_.statistics_,
        scaler_mean=preprocessor.scaler_.mean_,
        scaler_scale=preprocessor.scaler_.scale_,
        bridge_x_mean=bridge.x_mean_,
        bridge_coef=bridge.coef_,
        bridge_y_mean=bridge.y_mean_,
    )
    prohibited = set(treatments)
    for column in [*PROHIBITED_QUERY_FIELDS, "plate", "well", "profile_id"]:
        if column in labeled:
            prohibited.update(str(v) for v in labeled[column].dropna().astype(str))
    prohibited = sorted(v.strip() for v in prohibited if len(v.strip()) >= 4)
    (out / "prohibited_identifiers.json").write_text(json.dumps(prohibited))
    digest = hashlib.sha256((out / "index.npz").read_bytes()).hexdigest()
    meta = {
        "version": INDEX_VERSION,
        "created_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "label": label,
        "n_treatments": len(treatments),
        "n_profiles": int(len(labeled)),
        "n_features": len(features),
        "encoder_identity": encoder_identity,
        "bridge": {
            k: v
            for k, v in bridge.fit_metadata_.items()
            if k not in {"lambda_grid", "log_evidence"}
        },
        "index_npz_sha256": digest,
        "privacy": "Contains the identifier universe used for query auditing; keep private.",
    }
    (out / "index.json").write_text(json.dumps(meta, indent=2, default=str))
    return out
