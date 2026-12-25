"""Independent, post hoc CPJUMP1 lexical scoring. No fitted image model."""

import hashlib
import itertools
import json
import sys
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
from perturb_lm.engineering.replay_paths import private_path
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics import average_precision_score
from sklearn.metrics.pairwise import cosine_similarity

FIELDS = [
    "Metadata_gene",
    "Metadata_pert_type",
    "Metadata_control_type",
    "Metadata_negcon_control_type",
]


def load(root):
    parts = []
    for f, h, n in json.loads(Path(__file__).with_name("inputs.json").read_text())["inputs"]:
        p = Path(root) / f
        if (
            p.resolve() != p
            or not p.is_file()
            or p.stat().st_size != n
            or hashlib.sha256(p.read_bytes()).hexdigest() != h
        ):
            raise ValueError(f"Unexpected CPJUMP1 input: {p.name}")
        parts.append(pd.read_csv(p, usecols=lambda c: c.startswith("Metadata_")))
    d = pd.concat(parts, ignore_index=True).rename(
        columns={
            "Metadata_broad_sample": "label",
            "Metadata_Plate": "plate",
            "Metadata_Well": "well",
        }
    )
    assert len(d) == 4524
    d = d.dropna(subset=["label"]).reset_index(drop=True)
    assert len(d) == 4190 and not d.duplicated(["plate", "well"]).any()
    assert d.groupby("label")[FIELDS].nunique(dropna=False).max().max() == 1
    return d


def render(d, mode):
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


def ap(scores, truth, valid, check=False):
    s = scores[valid]
    t = truth[valid]
    assert t.sum() == 1 and np.isfinite(s).all()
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
        labels, j = np.unique(te.label, return_inverse=True)
        j = j.ravel()
        q = np.flatnonzero(te.idx.isin(pairs.loc[pairs.plate.isin(block), "idx"]))
        valid = (te.plate.to_numpy()[q, None] != te.plate.to_numpy()) & (
            te.well.to_numpy()[q, None] != te.well.to_numpy()
        )
        truth = j[q, None] == np.arange(len(labels))
        ok = np.zeros_like(truth)
        np.logical_or.at(ok, (np.arange(len(q))[:, None], j), valid)
        assert (ok & truth).sum() == len(q)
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
    table.to_csv(out / "assignments.csv", index=False)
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
    (out / "summary.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    np.savez_compressed(out / "local_checks.npz", rows=np.asarray(checks, dtype=str))
    print("M0 independent sklearn AP comparisons", len(checks))


if __name__ == "__main__":
    run(private_path(sys.argv[1]), private_path(sys.argv[2]))
