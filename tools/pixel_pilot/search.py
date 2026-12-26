"""Run the diagnostics with no arguments, or rank grayscale PNGs."""

import hashlib
import json
import platform
import sys

import numpy as np
import scipy
import skimage
import sklearn
from PIL import Image
from skimage import data
from sklearn.metrics import average_precision_score

from perturb_lm.images.pixel_analyzer import PixelMorphologyTransformer


def distances(reference, queries, geometry=False):
    model = PixelMorphologyTransformer().fit(reference)
    a, b = model.transform(reference), model.transform(queries)
    if geometry:
        cols = [
            i
            for i, k in enumerate(model.get_feature_names_out())
            if k.startswith("object_") or k == "foreground_fraction"
        ]
        if len(cols) != 7:
            raise ValueError("Unknown schema")
        a, b = a[:, cols], b[:, cols]
    return np.linalg.norm(b[:, None, :] - a[None, :, :], axis=2)


def score(d, gy, qy):
    hits, ap = [], []
    for row, label in zip(d, qy, strict=True):
        good = gy == label
        if not good.any():
            continue
        hits.append(good[row == row.min()].mean())
        ap.append(average_precision_score(good, -row))
        np.testing.assert_allclose(
            np.mean([good[row <= x].mean() for x in row[good]]),
            ap[-1],
            rtol=0,
            atol=1e-12,
        )
    return {
        "eligible": len(ap),
        "unsupported": len(d) - len(ap),
        "top1": float(np.mean(hits)) if hits else None,
        "mAP": float(np.mean(ap)) if ap else None,
    }


def fields(seed, n):
    rng = np.random.default_rng(seed)
    y, x = np.mgrid[:96, :96]
    images, labels = [], []
    for label in rng.permutation(np.repeat(np.arange(3), n)):
        im = rng.normal(12, 2, x.shape)
        for slot in rng.choice(16, 10, replace=False):
            u = x - (12 + 24 * (slot % 4) + rng.uniform(-2, 2))
            v = y - (12 + 24 * (slot // 4) + rng.uniform(-2, 2))
            t = rng.uniform(0, np.pi)
            a = u * np.cos(t) + v * np.sin(t)
            b = v * np.cos(t) - u * np.sin(t)
            r = rng.uniform(3, 5)
            k = (1, 1.35, 1.85)[label]
            im += rng.uniform(80, 170) * np.exp(-((a / k) ** 2 + (b * k) ** 2) / r**2)
        images.append(im)
        labels.append(label)
    return np.array(images)[:, None], np.array(labels)


def check():
    train, y = fields(43, 8)
    q, z = fields(71, 12)
    image = data.cell()
    out = {
        "python": platform.python_version(),
        "numpy": np.__version__,
        "sklearn": sklearn.__version__,
        "skimage": skimage.__version__,
        "scipy": scipy.__version__,
        "cell_pixels_sha256": hashlib.sha256(image.tobytes()).hexdigest(),
    }
    crops = np.array(
        [
            image[i : i + 160, j : j + 160]
            for i in range(0, 640, 160)
            for j in range(0, 480, 160)
        ],
        dtype=float,
    )[:, None]
    ids = np.arange(len(crops))
    for name, ref, probe, gy, qy in [
        ("synthetic", train, q, y, z),
        ("synthetic_dim", train, q * 0.45 + 18, y, z),
        ("same_field_dim", crops, crops * 0.45 + 18, ids, ids),
    ]:
        out[name] = {}
        for mode in ("all", "geometry"):
            d = distances(ref, probe, mode == "geometry")
            rev = distances(ref[::-1], probe[::-1], mode == "geometry")
            np.testing.assert_allclose(rev[::-1, ::-1], d, atol=1e-10, rtol=1e-10)
            out[name][mode] = score(d, gy, qy)
    return out


def pixels(path):
    with Image.open(path) as im:
        if (
            im.format != "PNG"
            or im.mode != "L"
            or im.is_animated
            or "transparency" in im.info
            or min(im.size) < 32
            or max(im.size) > 2048
        ):
            raise ValueError("Use opaque grayscale 8-bit PNGs, 32–2048 per axis.")
        return np.asarray(im).copy()


def rank(query, gallery):
    if len(gallery) < 2:
        raise ValueError("Need at least two references")
    arrays = [query, *gallery]
    if any(a.shape != query.shape or a.ndim != 2 for a in arrays):
        raise ValueError("Match dimensions")
    if len({a.tobytes() for a in arrays}) != len(arrays):
        raise ValueError("Exact duplicate pixels")
    results = {}
    for name in ("geometry", "all"):
        d = distances(
            np.stack(gallery)[:, None], query[None, None], name == "geometry"
        )[0]
        results[name] = [
            {"field": int(i) + 1, "distance": float(d[i])}
            for i in np.argsort(d, kind="stable")
        ]
    return results


if __name__ == "__main__":
    args = sys.argv[1:]
    result = rank(pixels(args[0]), [pixels(p) for p in args[1:]]) if args else check()
    print(json.dumps(result, allow_nan=False, indent=2))
