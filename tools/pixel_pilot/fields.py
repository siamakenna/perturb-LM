"""Offline v1 BBBC001/002 counting and same-sample retrieval diagnostics."""

import csv
import hashlib
import io
import json
import sys
import zipfile
from pathlib import Path

import numpy as np
from PIL import Image
from sklearn.metrics import average_precision_score
from sklearn.preprocessing import StandardScaler

from perturb_lm.images.pixel_analyzer import PixelMorphologyTransformer

PINS = {
    "BBBC001_v1_counts.txt": "b24671230222f889b63ac287599bfa4a8b009e458a465bfd13cf82ef966b12af",
    "BBBC001_v1_images_tif.zip": "d6d4ad4743dc8dfdec23d6c769cbbfe495563221e37353f272617838bfddcd48",
    "BBBC002_v1_counts.txt": "bf5d56c683cd2033198f24964d9d6562ec6613015c812278c2693f4882eee7e3",
    "BBBC002_v1_images.zip": "19d74948347d59d3c44678b147cd7252232733c29fe4fb4ee4ce78b90ddc009f",
}
MODES = {
    "geometry": slice(0, 7),
    "all": slice(None),
    "count": slice(0, 1),
    "mean_intensity": slice(7, 8),
}


def read(root, name):
    b = (root / name).read_bytes()
    if hashlib.sha256(b).hexdigest() != PINS[name]:
        raise ValueError("Input checksum mismatch " + name)
    return b


def extract(root, tag):
    files = [k for k in PINS if k.startswith(tag)]
    if list(PixelMorphologyTransformer._names(1)[[0, 7]]) != ["object_count", "channel_0_mean"]:
        raise ValueError("Unexpected feature schema")
    features = {}
    seen = set()
    model = PixelMorphologyTransformer()
    with zipfile.ZipFile(io.BytesIO(read(root, files[1]))) as z:
        for member in sorted(z.namelist()):
            key = Path(member).stem
            if not member.lower().endswith(".tif") or key.startswith("."):
                continue
            im = np.asarray(Image.open(io.BytesIO(z.read(member))))
            fingerprint = hashlib.sha256(im.tobytes()).digest()
            if key in features or fingerprint in seen:
                raise ValueError("duplicate")
            seen.add(fingerprint)
            features[key] = model.measure(im[None])[0]
    rows = list(csv.reader(read(root, files[0]).decode().splitlines(), delimiter="\t"))[1:]
    humans = {Path(k).stem: [float(a), float(b)] for k, a, b in rows}
    if features.keys() != humans.keys() or len(humans) != len(rows):
        raise ValueError("join")
    keys = sorted(features)
    return keys, np.stack([features[k] for k in keys]), np.array([humans[k] for k in keys])


def evaluate(root, out):
    results = {}
    for tag in ("BBBC001", "BBBC002"):
        keys, x, h = extract(root, tag)
        groups = np.array([k if tag == "BBBC001" else k.split("_")[1] for k in keys])
        observed = []
        for g in np.unique(groups):
            m = groups == g
            target = h[m].mean()
            pred = x[m, 0].mean()
            observed.append([g, int(m.sum()), target, pred, abs(pred - target) / target])
        results[tag] = {
            "fields": len(x),
            "zero_count": int(sum(x[:, 0] == 0)),
            "mean_absolute_relative_error": float(np.mean([row[-1] for row in observed])),
            "groups": observed,
        }
        if tag == "BBBC001":
            continue
        report = {}
        rows = []
        for i in range(len(x)):
            keep = np.arange(len(x)) != i
            truth = groups[keep] == groups[i]
            scaler = StandardScaler().fit(x[keep])
            delta = scaler.transform(x[keep]) - scaler.transform(x[[i]])
            for mode, cols in MODES.items():
                d = np.linalg.norm(delta[:, cols], axis=1)
                ap = average_precision_score(truth, -d)
                manual = np.mean([truth[d <= s].mean() for s in d[truth]])
                np.testing.assert_allclose(manual, ap, atol=1e-12, rtol=0)
                rows.append([i, groups[i], mode, ap, truth[d == d.min()].mean()])
        for name in MODES:
            a = np.array([r[3:] for r in rows if r[2] == name])
            report[name] = a.mean(axis=0).tolist()
        results[tag]["mAP_top1"] = report
        with (out / "field_scores.csv").open("x", newline="") as f:
            csv.writer(f).writerows([["ordinal", "sample", "mode", "ap", "top1"], *rows])
    (out / "fields.json").write_text(json.dumps(results, indent=2) + "\n")


if __name__ == "__main__":
    evaluate(Path(sys.argv[1]), Path(sys.argv[2]))
