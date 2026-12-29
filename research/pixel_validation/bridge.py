"""Controlled vocabulary for shape search. No biological names enter the scorer."""

from seg import label, load, mask, np, pd, zipfile
from skimage.measure import regionprops_table
from sklearn.metrics import average_precision_score


def traits(labels):
    x = regionprops_table(labels, properties=("area", "eccentricity", "solidity"))
    return [int(labels.max())] + [np.median(v) if len(v) else np.nan for v in x.values()]


def run():
    ims, gt, meta = [zipfile.ZipFile(x + ".zip") for x in ("images", "masks", "metadata")]
    names = ["many nuclei", "large nuclei", "elongated nuclei", "high solidity nuclei"]
    opposite = ["few nuclei", "small nuclei", "round nuclei", "low solidity nuclei"]
    scores = []
    records = []
    for part in ("validation", "test"):
        for i, k in enumerate(meta.read("metadata/" + part + ".txt").decode().split()):
            x = load(ims, "images/" + k.replace(".png", ".tif"))
            truth = traits(label(load(gt, "masks/" + k)[:, :, 0]))
            for method in ("4", "8"):
                pred = traits(mask(x, method))
                for j, (a, b) in enumerate(zip(truth, pred, strict=True)):
                    records.append([part, i, method, j, a, b])
    df = pd.DataFrame(
        records, columns=["split", "ordinal", "method", "axis", "manual", "automatic"]
    )
    df.to_csv("out/measurements.csv", index=False)
    for (method, j), d in df.groupby(["method", "axis"]):
        valid = d[d.split == "validation"]
        test = d[d.split == "test"]
        for sign, key in [(1, names[j]), (-1, opposite[j])]:
            threshold = (sign * valid.manual).quantile(0.75)
            y = sign * test.manual.values >= threshold
            a = sign * test.automatic.values
            if not np.isfinite(a).all():
                raise ValueError("unsupported measurement")
            ap = average_precision_score(y, a) if y.any() else np.nan
            if y.any():
                np.testing.assert_allclose(
                    ap, np.mean([y[a >= t].mean() for t in a[y]]), atol=1e-12
                )
            scores.append(
                [
                    method,
                    key,
                    threshold * sign,
                    int(y.sum()),
                    ap,
                    y[np.argsort(-a, kind="stable")[:5]].mean(),
                ]
            )
    t = pd.DataFrame(scores, columns=["mode", "prompt", "threshold", "positives", "AP", "P5"])
    print(t.to_string(index=False))
    print(t.groupby("mode")[["AP", "P5"]].mean())
    t.to_csv("out/prompts.csv", index=False)


if __name__ == "__main__":
    run()
