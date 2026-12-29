import sys

from unified import (
    Image,
    Path,
    distances,
    evaluate,
    hashlib,
    measure,
    norm,
    np,
    pd,
    summarize,
    table,
)


def compute(case):
    control = case == "controls"
    d = pd.read_csv("out/" + case + ".csv")
    if control:
        assert len(d) == 40 and d.groupby("week").well.nunique().min() == 4
        d["moa"] = d.compound
    else:
        assert d.compound.is_unique and set(d.rep) == {2}
    x = []
    z = []
    y = []
    seen = set()
    for row in d.itertuples():
        a = []
        for k, s in [(row.dapi, row.dapi_sha), (row.tub, row.tub_sha)]:
            f = Path("tiles") / k
            assert hashlib.sha256(f.read_bytes()).hexdigest() == s
            p = np.asarray(Image.open(f))
            fp = hashlib.sha256(p.tobytes()).digest()
            assert fp not in seen
            seen.add(fp)
            a.append(p.reshape(512, 2, 640, 2).mean(axis=(1, 3)))
        a = np.stack(a)
        x.append(measure(a))
        z.append(measure(norm(a)))
        y.append(measure(a, 8))
    mats = {**table(np.stack(x), np.stack(z)), "spacing8": np.stack(y)}
    rows = []
    for i, g in enumerate(d.week):
        valid = (d.week != g) & (d.well != d.well[i])
        if control:
            valid &= d.well.str[0] != d.well[i][0]
        else:
            valid &= d.compound != d.compound[i]
        pool = np.where(valid)[0]
        nuisance = distances(mats["nuisance"][pool], mats["nuisance"][i])
        for kind, ids in [
            ("all", pool),
            ("matched", pool[np.argsort(nuisance, kind="stable")[:12]]),
        ]:
            truth = d.moa.values[ids] == d.moa[i]
            for mode, v in mats.items():
                rows.append(
                    [
                        case,
                        i,
                        g,
                        d.moa[i],
                        kind,
                        mode,
                        len(ids),
                        truth.sum(),
                        *evaluate(truth, distances(v[ids], v[i])),
                    ]
                )
    a = pd.DataFrame(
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
    a.to_csv("out/" + case + "_scores.csv", index=False)
    print(summarize(a).round(4).to_string(index=False))


if __name__ == "__main__":
    compute(sys.argv[1])
