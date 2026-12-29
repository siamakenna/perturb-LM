import hashlib
import io
import time
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
from PIL import Image
from skimage.measure import label

from perturb_lm.images.pixel_analyzer import PixelMorphologyTransformer as PM


def ratio(a, b):
    return a / b if b else np.nan


def measures(a, b):
    n, m = int(a.max()), int(b.max())
    table = np.bincount(
        (a.astype("int64") * (m + 1) + b).ravel(), minlength=(n + 1) * (m + 1)
    ).reshape(n + 1, m + 1)
    inter = table[1:, 1:]
    true = table.sum(1)[1:, None]
    pred = table.sum(0)[None, 1:]
    iou = inter / (true + pred - inter)
    tp = int((iou > 0.5).sum())
    splits = ((inter >= true * 0.1).sum(1) > 1).sum()
    merges = ((inter >= pred * 0.1).sum(0) > 1).sum()
    return dict(
        truth=n,
        count=m,
        bias=m - n,
        ae=abs(m - n),
        are=ratio(abs(m - n), n),
        precision=ratio(tp, m),
        recall=ratio(tp, n),
        f1=ratio(2 * tp, n + m),
        dice=ratio(2 * inter.sum(), true.sum() + pred.sum()),
        splits=splits,
        merges=merges,
        tiny=(pred < 30).sum(),
        edge=len(set(np.r_[b[0], b[-1], b[:, 0], b[:, -1]]) - {0}),
    )


def load(z, k):
    return np.asarray(Image.open(io.BytesIO(z.read(k))))


def mask(a, mode):
    b = PM(min_peak_distance=4 if mode == "connected" else int(mode)).segment(a[None])
    return label(b > 0, connectivity=1) if mode == "connected" else b


def run():
    chosen = None
    ims, gt, meta = [zipfile.ZipFile(x + ".zip") for x in ("images", "masks", "metadata")]
    parts = {
        k: meta.read("metadata/" + k + ".txt").decode().split()
        for k in ("training", "validation", "test")
    }
    assert sum(map(len, parts.values())) == len(set(sum(parts.values(), [])))
    rows = []
    seen = set()
    for split in ("validation", "test"):
        modes = ["4", "6", "8", "connected"] if split == "validation" else sorted({"4", chosen})
        for ix, key in enumerate(parts[split]):
            a = load(ims, "images/" + key.replace(".png", ".tif"))
            fp = hashlib.sha256(a.tobytes()).digest()
            assert fp not in seen
            seen.add(fp)
            y = label(load(gt, "masks/" + key)[:, :, 0])
            for mode in modes:
                t = time.monotonic()
                b = mask(a, mode)
                rows.append(
                    dict(
                        split=split,
                        ix=ix,
                        mode=mode,
                        seconds=time.monotonic() - t,
                        **measures(y, b),
                    )
                )
        d = pd.DataFrame(rows)
        means = d[d.split == split].groupby("mode").mean(numeric_only=True)
        if split == "validation":
            chosen = means.f1.idxmax()
            Path("out/locked.txt").write_text(chosen)
        print(split, chosen, means.to_string(), flush=True)
        d.to_csv("out/instances.csv", index=False)


if __name__ == "__main__":
    run()
