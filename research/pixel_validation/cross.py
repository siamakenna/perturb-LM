"""Offline RxRx3-core exploratory, single-reference cross-guide audit."""

import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from sklearn.metrics import average_precision_score
from sklearn.preprocessing import StandardScaler, normalize


def load(path, ids, width):
    f = pq.ParquetFile(path)
    keys = pd.Index(f.read(columns=["well_id"]).column(0).to_pylist())
    if not keys.is_unique:
        raise ValueError("duplicate IDs")
    take = keys.get_indexer(ids)
    cols = [k for k in f.schema.names if k not in ("well_id", "__index_level_0__")]
    if len(cols) != width or any(k.lower().startswith("metadata") for k in cols):
        raise ValueError("schema")
    x = np.empty((len(ids), width), dtype=np.float32)
    for start in range(0, width, 24):
        t = f.read(columns=cols[start : start + 24], use_threads=False)
        for j, c in enumerate(t.columns):
            x[:, start + j] = c.to_numpy()[np.maximum(take, 0)]
    x[take < 0] = np.nan
    return x


def similarity(ref, query):
    scaler = StandardScaler().fit(ref)
    a, b = normalize(scaler.transform(ref)), normalize(scaler.transform(query))
    if not (np.all(np.linalg.norm(a, axis=1) > 0) and np.all(np.linalg.norm(b, axis=1) > 0)):
        raise ValueError("zero vectors")
    return b @ a.T


def metrics(s, y):
    p = int(y.sum())
    if p == 0:
        return np.nan
    order = s[y]
    return np.mean([(order >= k).sum() / (s >= k).sum() for k in order])


def random_ap(n, p):
    if not 0 < p <= n:
        return np.nan
    if n == 1:
        return 1.0
    h = np.sum(1 / np.arange(1, n + 1))
    return (h + (n - h) * (p - 1) / (n - 1)) / n


def verify(root):
    for line in Path(__file__).with_name("inputs.tsv").read_text().splitlines():
        name, _, expected, size = line.split("\t")
        path = root / name
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(1048576), b""):
                digest.update(block)
        if path.stat().st_size != int(size) or digest.hexdigest() != expected:
            raise ValueError("Input mismatch " + name)


def audit(root, out):
    verify(root)
    d = pd.read_csv(root / "rx.csv", low_memory=False).set_index("well_id", verify_integrity=True)
    d = d[(d.perturbation_type == "CRISPR") & (d.well_type_label == "Query guides")].copy()
    if (
        d[["gene", "treatment", "address", "experiment_name"]].isna().any().any()
        or d.groupby("treatment").gene.nunique().max() != 1
    ):
        raise ValueError("metadata")
    mats = {
        "CP": load(root / "CellProfiler_features_rxrx3_core.parquet", d.index, 951),
        "OP": load(root / "OpenPhenom_rxrx3_core_embeddings.parquet", d.index, 384),
    }
    keep = np.logical_and.reduce([np.isfinite(m).all(axis=1) for m in mats.values()])
    d["pos"] = np.arange(len(d))
    d["hash"] = [hashlib.sha256(k.encode()).hexdigest() for k in d.index]
    exps = sorted(d.experiment_name.unique())
    parts = []
    for fold in range(5):
        dest = out / f"fold{fold}"
        dest.mkdir()
        parts.append(evaluate_fold(d, mats, keep, exps[fold::5], dest))
    a = pd.concat(parts, ignore_index=True)
    result = {"attempted": len(a), "unsupported": int((a.positives == 0).sum())}
    a = a[a.positives > 0].copy()
    cols = ["CP", "OP", "random"]
    result.update(
        eligible=len(a),
        genes=a.gene.nunique(),
        experiments=a.experiment.nunique(),
        means=a[cols].mean().to_dict(),
        gene_macro=a.groupby("gene")[cols].mean().mean().to_dict(),
    )
    for first, second in [("CP", "OP"), ("CP", "random"), ("OP", "random")]:
        a["diff"] = a[first] - a[second]
        stat = {"delta": a["diff"].mean()}
        for key in ["gene", "experiment"]:
            blocks = a.groupby(key)["diff"].agg(["sum", "size"]).values
            ix = np.random.default_rng(20261226).integers(len(blocks), size=(2000, len(blocks)))
            pairs = blocks[ix].sum(axis=1)
            stat[key + "_range"] = np.quantile(pairs[:, 0] / pairs[:, 1], [0.025, 0.975]).tolist()
        result[first + "-" + second] = stat
    (out / "pooled.json").write_text(json.dumps(result, indent=2) + "\n")


def evaluate_fold(d, mats, keep, heldout, out):
    test = d.experiment_name.isin(heldout)
    ref, q = [
        d[keep & sel].sort_values("hash").drop_duplicates("treatment") for sel in (~test, test)
    ]
    if set(ref.experiment_name) & set(q.experiment_name):
        raise ValueError("overlap")
    for m in mats.values():
        unique = {
            hashlib.sha256(row.tobytes()).digest() for row in m[np.r_[ref.pos.values, q.pos.values]]
        }
        if len(unique) != len(ref) + len(q):
            raise ValueError("duplicate feature vectors")
    result = {
        "input": len(d),
        "finite": int(keep.sum()),
        "gallery": len(ref),
        "queries": len(q),
        "experiments": [ref.experiment_name.nunique(), q.experiment_name.nunique()],
    }
    scores = {
        k: similarity(m[ref.pos.values].astype(float), m[q.pos.values].astype(float))
        for k, m in mats.items()
    }
    rows = []
    for i, r in enumerate(q.itertuples()):
        mask = (ref.address.values != r.address) & (ref.treatment.values != r.treatment)
        y = ref.gene.values[mask] == r.gene
        n, p = len(y), int(y.sum())
        vals = [i, r.experiment_name, r.gene, n, p, random_ap(n, p)]
        for s in scores.values():
            a = s[i, mask]
            ap = metrics(a, y)
            if p:
                np.testing.assert_allclose(average_precision_score(y, a), ap, rtol=0, atol=1e-12)
            vals.append(ap)
        rows.append(vals)
    table = pd.DataFrame(
        rows, columns=["query", "experiment", "gene", "n", "positives", "random", "CP", "OP"]
    )
    table.to_csv(out / "private_scores.csv", index=False)
    for key, z in [("gallery", ref), ("query", q)]:
        z[["hash", "address", "experiment_name", "gene", "treatment"]].to_csv(
            out / f"private_{key}.csv", index=False
        )
    attempted = table
    table = table[table.positives > 0].copy()
    result.update(
        eligible=len(table),
        unsupported=len(q) - len(table),
        genes=table.gene.nunique(),
        means=table[["CP", "OP", "random"]].mean().to_dict(),
    )
    table["difference"] = table.CP - table.OP
    result["paired_difference"] = table.difference.mean()
    for group in ["experiment", "gene"]:
        sums = table.groupby(group).difference.agg(["sum", "size"]).values
        samples = np.random.default_rng(20261226).integers(len(sums), size=(2000, len(sums)))
        stats = sums[samples].sum(1)
        result[group + "_resampling_range"] = np.quantile(
            stats[:, 0] / stats[:, 1], [0.025, 0.975]
        ).tolist()
        result[group + "_positive_groups"] = int((sums[:, 0] > 0).sum())
    (out / "cross.json").write_text(json.dumps(result, indent=2) + "\n")

    return attempted


if __name__ == "__main__":
    audit(Path(sys.argv[1]), Path(sys.argv[2]))
