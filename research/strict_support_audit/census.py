"""Independent, post hoc CPJUMP1 lexical scoring. No fitted image model."""

import hashlib
import io
import itertools
import json
import sys
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics import average_precision_score
from sklearn.metrics.pairwise import cosine_similarity

from perturb_lm.engineering.replay_paths import private_path

MANIFEST = Path(__file__).with_name("inputs.json")
PIN = "488702f582bb2c356c78a6519ad3b7d9319ed3c53b1b145d044841de49e47494"
FIELDS = [
    "Metadata_gene",
    "Metadata_pert_type",
    "Metadata_control_type",
    "Metadata_negcon_control_type",
]


def load(root):
    raw = MANIFEST.read_bytes()
    if hashlib.sha256(raw).hexdigest() != PIN:
        raise ValueError("Unexpected CPJUMP1 manifest")
    parts = []
    for f, h, n in json.loads(raw)["inputs"]:
        p = Path(root) / f
        if p.resolve() != p or not p.is_file() or p.stat().st_size != n:
            raise ValueError(f"Unexpected CPJUMP1 input: {p.name}")
        data = p.read_bytes()
        if len(data) != n or hashlib.sha256(data).hexdigest() != h:
            raise ValueError(f"Unexpected CPJUMP1 input: {p.name}")
        # Parse the same bytes whose digest was checked.
        parts.append(
            pd.read_csv(
                io.BytesIO(data), compression="gzip", usecols=lambda c: c.startswith("Metadata_")
            )
        )
    d = pd.concat(parts, ignore_index=True).rename(
        columns={
            "Metadata_broad_sample": "label",
            "Metadata_Plate": "plate",
            "Metadata_Well": "well",
        }
    )
    if len(d) != 4524:
        raise ValueError("Unexpected CPJUMP1 cohort size")
    d = d.dropna(subset=["label"]).reset_index(drop=True)
    if (
        len(d) != 4190
        or d[["plate", "well"]].isna().any().any()
        or d.duplicated(["plate", "well"]).any()
        or not d.Metadata_pert_type.isin(["control", "trt"]).all()
        or d.groupby("label")[FIELDS].nunique(dropna=False).max().max() != 1
    ):
        raise ValueError("Inconsistent labeled population, well keys or label descriptions")
    return d


def render(d, mode):
    if mode not in {"M0", "removed", "code", "gene", "type"}:
        raise ValueError("Unknown lexical control")
    rows = d[FIELDS].fillna("").astype(str).values.tolist()
    if mode == "code":
        keys = sorted(d.Metadata_gene.dropna().unique())
        codes = dict(zip(keys, np.random.default_rng(20261222).permutation(len(keys)), strict=True))
        for x in rows:
            if x[0]:
                x[0] = f"zzcode{codes[x[0]]:04d}"
    if mode == "removed":
        rows = [x[1:] for x in rows]
    if mode == "gene":
        rows = [x[:1] for x in rows]
    if mode == "type":
        rows = [x[1:2] for x in rows]
    return np.array(
        [
            " ".join(
                dict.fromkeys(
                    y.strip()
                    for y in x
                    if y.strip().lower() not in ("", "nan", "none", "null", "<na>")
                )
            )
            or "cellular perturbation"
            for x in rows
        ]
    )


def support_mask(te, detected):
    """Check eligibility of every query before reducing admissible wells to labels."""
    # Every (plate, well) is unique. For a given label the intersection of
    # same-plate and same-address matches therefore consists of the query alone.
    positives = (
        te.groupby("label").label.transform("size")
        - te.groupby(["label", "plate"]).label.transform("size")
        - te.groupby(["label", "well"]).label.transform("size")
        + 1
    ).to_numpy()
    q = np.flatnonzero(detected)
    if not np.array_equal(q, np.flatnonzero(positives > 0)):
        raise ValueError("Join and independent positive support disagree")
    labels, inverse = np.unique(te.label, return_inverse=True)
    j = inverse.ravel()
    plates, wells = te.plate.to_numpy(), te.well.to_numpy()
    valid = (plates[q, None] != plates) & (wells[q, None] != wells)
    truth = j[q, None] == np.arange(len(labels))
    ok = np.zeros_like(truth)
    np.logical_or.at(ok, (np.arange(len(q))[:, None], j), valid)
    if not (ok & truth).any(axis=1).all():
        raise ValueError("Missing positive after label pooling")
    return labels, j, q, truth, ok


def ap(scores, truth, valid, check=False):
    """Single-positive AP at the exact tied threshold after candidate filtering."""
    if scores.ndim != 1 or not (scores.shape == truth.shape == valid.shape) or valid.dtype != bool:
        raise ValueError("Expected matching vectors and a boolean candidate mask")
    if truth.dtype != bool:
        if not np.isin(truth, (0, 1)).all():
            raise ValueError("Relevance must be binary")
        truth = truth.astype(bool)
    s, t = scores[valid], truth[valid]
    if t.sum() != 1 or not np.isfinite(s).all():
        raise ValueError("Expected one admissible positive and finite scores")
    a = 1 / np.count_nonzero(s >= s[t][0])
    if check:
        np.testing.assert_allclose(a, average_precision_score(t, s), rtol=1e-12, atol=1e-13)
    return a


def run(root, out):
    if not __debug__:
        raise RuntimeError("Run with Python assertion checks enabled")
    d = load(root)
    out = Path(out).resolve()
    if out.is_relative_to(Path(root).resolve()):
        raise ValueError("Keep output separate from the input profiles")
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    d["idx"] = d.index
    pairs = duckdb.sql(
        "select a.idx,b.plate from d a join d b on a.label=b.label "
        "and a.plate<>b.plate and a.well<>b.well"
    ).df()
    text = {k: render(d, k) for k in ["M0", "removed", "code", "gene", "type"]}
    results = []
    checks = []
    h = np.cumsum(1 / np.arange(1, len(d) + 1))
    observed = {"control": set(), "trt": set()}
    well_ids = {"control": set(), "trt": set()}
    for block in itertools.combinations(sorted(d.plate.unique()), 3):
        tag = "|".join(block)
        te = d[d.plate.isin(block)]
        ix = te.index.to_numpy()
        detected = te.idx.isin(pairs.loc[pairs.plate.isin(block), "idx"])
        labels, j, q, truth, ok = support_mask(te, detected)
        counts = ok.sum(1)
        scores = {"random": h[counts - 1] / counts, "tied": 1 / counts}
        for k in [*text, "train_only"]:
            tx = text["M0" if k == "train_only" else k]
            v = TfidfVectorizer(ngram_range=(1, 2))
            v.fit(tx[~d.plate.isin(block)] if k == "train_only" else np.tile(tx[ix], 2))
            X = v.transform(tx[ix])
            gallery = X[np.unique(j, return_index=True)[1]]
            sim = cosine_similarity(X[q], gallery)
            scores[k] = np.array(
                [ap(a, b, c, k == "M0") for a, b, c in zip(sim, truth, ok, strict=True)]
            )
            if k == "train_only":
                oov = int((X[q].getnnz(axis=1) == 0).sum())
        np.testing.assert_array_equal(scores["M0"], scores["code"])
        typ = te.Metadata_pert_type.to_numpy()[q]
        for group in ["all", "control", "trt"]:
            m = np.ones(len(q), bool) if group == "all" else typ == group
            if group in observed:
                observed[group].update(labels[j[q][m]])
                well_ids[group].update(int(i) for i in ix[q][m])
            row = dict(
                plates=tag,
                group=group,
                total=len(te) if group == "all" else int((te.Metadata_pert_type == group).sum()),
                supported=int(m.sum()),
                labels=len(np.unique(j[q][m])),
                zero_vector_all=oov,
            )
            for k, v in scores.items():
                row[k] = v[m].mean() if m.any() else np.nan
            results.append(row)
        checks.extend((tag, ix[u], scores["M0"][r], scores["removed"][r]) for r, u in enumerate(q))
    table = pd.DataFrame(results)
    fixed = table[table.plates == "BR00116993|BR00116998|BR00117000"].set_index("group")
    if len(table) != 660 or len(checks) != 32614 or len(fixed) != 3:
        raise ValueError("Unexpected split or support totals")
    report = {
        "assignments": int(table.plates.nunique()),
        "appearances": len(checks),
        "fixed_set_total": int(fixed.at["all", "total"]),
        "fixed_set_supported": int(fixed.at["all", "supported"]),
        "fixed_set_treatment_supported": int(fixed.at["trt", "supported"]),
        "fixed_set_label_mAP": float(fixed.at["all", "M0"]),
        "no_treatment_support": int(((table.group == "trt") & (table.supported == 0)).sum()),
        "distinct_supported_labels": {k: len(v) for k, v in observed.items()},
        "distinct_supported_wells": {k: len(v) for k, v in well_ids.items()},
        "total_labels": {
            k: int(d.loc[d.Metadata_pert_type == k, "label"].nunique()) for k in observed
        },
    }
    if (
        report["fixed_set_total"] != 1079
        or report["fixed_set_supported"] != 180
        or report["fixed_set_treatment_supported"] != 52
        or report["no_treatment_support"] != 80
    ):
        raise ValueError("Unexpected fixed split or treatment coverage")
    np.testing.assert_allclose(
        report["fixed_set_label_mAP"], 0.1574074074074074, rtol=0, atol=1e-12
    )
    table.to_csv(out / "assignments.csv", index=False)
    np.savez_compressed(out / "local_checks.npz", rows=np.asarray(checks, dtype=str))
    (out / "summary.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    print("M0 independent sklearn AP comparisons", len(checks))


if __name__ == "__main__":
    run(private_path(sys.argv[1]), private_path(sys.argv[2]))
