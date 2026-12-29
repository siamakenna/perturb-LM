"""Shared retrieval evaluation with metadata kept outside feature extraction and scoring."""

import hashlib
from pathlib import Path

import numpy as np
import pandas as pd
from PIL import Image
from retrieval import distances, evaluate

from perturb_lm.images.pixel_analyzer import PixelMorphologyTransformer as PM


def measure(x, step=4):
    p = PM(min_peak_distance=step)
    return p._features(x)


def run(task, mats, group, labels, addresses=None):
    rows = []
    ranks = []
    rng = np.random.default_rng(61)
    for i, g in enumerate(group):
        base = group != g
        if addresses is not None:
            base &= addresses != addresses[i]
        pool = np.where(base)[0]
        nuis = distances(mats["nuisance"][pool], mats["nuisance"][i])
        for rule, ids in [("all", pool), ("matched", pool[np.argsort(nuis, kind="stable")[:12]])]:
            truth = labels[ids] == labels[i]
            for key, x in mats.items():
                scores = distances(x[ids], x[i])
                for control in [False, True] if key == "full" else [False]:
                    y = truth.copy()
                    if control:
                        for k in np.unique(group[ids]):
                            z = group[ids] == k
                            y[z] = rng.permutation(y[z])
                        if task.startswith("002"):
                            y = rng.permutation(truth)
                    result = evaluate(y, scores)
                    if not control and rule == "all":
                        for j in np.argsort(scores, kind="stable"):
                            ranks.append([task, i, key, int(ids[j]), float(scores[j]), int(y[j])])
                    rows.append(
                        [
                            task,
                            i,
                            g,
                            labels[i],
                            rule,
                            "shuffle" if control else key,
                            len(ids),
                            int(y.sum()),
                            *result,
                        ]
                    )
    pd.DataFrame(
        ranks, columns=["task", "query", "mode", "candidate", "distance", "positive"]
    ).to_csv("out/" + task + "_ranks.csv", index=False)
    return pd.DataFrame(
        rows,
        columns=[
            "task",
            "query",
            "group",
            "label",
            "pool",
            "mode",
            "n",
            "positives",
            "ap",
            "top1",
            "random",
            "first",
        ],
    )


def table(x, y):
    intensity = [7, 8, 9, 11]
    for j in range(14, x.shape[1], 7):
        intensity.extend([j, j + 1, j + 2, j + 4])
    return dict(
        full=x,
        geometry=x[:, :7],
        shape=x[:, [2, 3, 4, 5, 6]],
        count=x[:, [0]],
        intensity=x[:, [7]],
        nuisance=x[:, [0, 1] + intensity],
        normalized=y,
    )


def bbbc002():
    import io
    import zipfile

    z = zipfile.ZipFile("../fields/BBBC002_v1_images.zip")
    a = {
        Path(k).stem: np.asarray(Image.open(io.BytesIO(z.read(k))))[None]
        for k in z.namelist()
        if k.lower().endswith(".tif") and not Path(k).name.startswith(".")
    }
    keys = sorted(a)
    x = np.stack([measure(a[k]) for k in keys])
    y = np.stack([measure(norm(a[k])) for k in keys])
    alt = np.stack([measure(a[k], 8) for k in keys])
    group = np.arange(len(x))
    label = np.array([k.split("_")[1] for k in keys])
    return run("002", {**table(x, y), "spacing8": alt}, group, label)


def norm(x):
    a = x.astype(float)
    return np.stack(
        [
            np.clip(
                (c - np.percentile(c, 1)) / max(np.percentile(c, 99) - np.percentile(c, 1), 1e-12),
                0,
                1,
            )
            for c in a
        ]
    )


def bbbc021():
    d = pd.read_csv("out/selection.csv")
    assert d[["plate", "well"]].drop_duplicates().shape[0] == len(d)
    h = set()
    raw = []
    std = []
    alt = []
    for a in d.itertuples():
        x = []
        for k, s in [(a.dapi, a.dapi_sha), (a.tub, a.tub_sha)]:
            f = Path("tiles") / k
            assert hashlib.sha256(f.read_bytes()).hexdigest() == s
            plane = np.asarray(Image.open(f))
            fp = hashlib.sha256(plane.tobytes()).digest()
            assert fp not in h
            h.add(fp)
            x.append(plane.reshape(512, 2, 640, 2).mean(axis=(1, 3)))
        x = np.stack(x)
        raw.append(measure(x))
        std.append(measure(norm(x)))
        alt.append(measure(x, 8))
    raw = np.stack(raw)
    std = np.stack(std)
    alt = np.stack(alt)
    results = []
    for name, mask in [
        ("021mechanism", ~d.compound.isin(["taxol", "DMSO"])),
        (
            "021controls",
            (d.compound == "DMSO") | ((d.compound == "taxol") & (d.concentration == 0.3)),
        ),
    ]:
        sub = d[mask]
        if name.endswith("mechanism"):
            assert sub.compound.is_unique
        results.append(
            run(
                name,
                {**table(raw[mask], std[mask]), "spacing8": alt[mask]},
                sub.week.values,
                sub.moa.values,
                sub.well.values,
            )
        )
    return pd.concat(results)


def summarize(d):
    summary = []
    for (task, pool, mode), a in d.groupby(["task", "pool", "mode"]):
        group = "label" if task == "002" else "group"
        z = a.dropna(subset=["ap"])
        diff = z.ap - z.random
        blocks = z.assign(diff=diff).groupby(group)["diff"].agg(["sum", "size"]).values
        ids = np.random.default_rng(63).integers(len(blocks), size=(2000, len(blocks)))
        totals = blocks[ids].sum(1)
        lo, hi = (
            np.quantile(totals[:, 0] / totals[:, 1], [0.025, 0.975])
            if len(blocks)
            else (np.nan, np.nan)
        )
        summary.append(
            [
                task,
                pool,
                mode,
                len(a),
                len(z),
                len(blocks),
                z.ap.mean(),
                z.top1.mean(),
                z.random.mean(),
                diff.mean(),
                lo,
                hi,
            ]
        )
    return pd.DataFrame(
        summary,
        columns=[
            "task",
            "pool",
            "mode",
            "attempts",
            "eligible",
            "groups",
            "map",
            "top1",
            "random",
            "delta",
            "lo",
            "hi",
        ],
    )


if __name__ == "__main__":
    a = bbbc002()
    a.to_csv("out/002.csv", index=False)
    d = pd.concat([a, bbbc021()])
    d.to_csv("out/query.csv", index=False)
    summarize(d).to_csv("out/retrieval.csv", index=False)
