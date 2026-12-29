from retrieval import visual_scores
from unified import Path, evaluate, np, pd, summarize

o = Path("out")


def paired():
    q = pd.concat(
        [pd.read_csv(o / p) for p in ["query.csv", "repeat_scores.csv", "controls_scores.csv"]]
    )
    q.task = q.task.astype(str).replace({"2": "002"})
    summary = summarize(q)
    summary.to_csv(o / "summary.csv", index=False)
    effect = []
    for (task, pool), a in q.groupby(["task", "pool"]):
        if a.ap.isna().all():
            continue
        tab = a.pivot(index=["query", "label", "group"], columns="mode", values="ap").dropna()
        for k, b in [
            ("full", "nuisance"),
            ("spacing8", "full"),
            ("geometry", "nuisance"),
            ("shape", "nuisance"),
        ]:
            for group in ["label"] if task == "002" else ["group", "label"]:
                d = tab[k] - tab[b]
                z = d.groupby(level=group).agg(["sum", "size"]).values
                if len(z) < 3:
                    continue
                ix = np.random.default_rng(20261226).integers(len(z), size=(5000, len(z)))
                t = z[ix].sum(1)
                lo, hi = np.quantile(t[:, 0] / t[:, 1], [0.025, 0.975])
                omit = (d.sum() - z[:, 0]) / (len(d) - z[:, 1])
                effect.append(
                    [
                        task,
                        pool,
                        k,
                        b,
                        group,
                        len(tab),
                        len(z),
                        d.mean(),
                        lo,
                        hi,
                        omit.min(),
                        omit.max(),
                    ]
                )
    pd.DataFrame(
        effect,
        columns=[
            "task",
            "pool",
            "method",
            "reference",
            "cluster",
            "n",
            "blocks",
            "delta",
            "lo",
            "hi",
            "omit_min",
            "omit_max",
        ],
    ).to_csv(o / "effects.csv", index=False)


def fusion():
    d = pd.read_csv(o / "measurements.csv")
    t = pd.read_csv(o / "prompts.csv")
    out = []
    for mode in (4, 8):
        x = d[d["method"] == mode]

        def matrix(k, split, x=x):
            return x[x.split == split].pivot(index="ordinal", columns="axis", values=k).to_numpy()

        a, b = matrix("automatic", "validation"), matrix("automatic", "test")
        y, z = matrix("manual", "validation"), matrix("manual", "test")
        for j, p in enumerate(t[t["mode"] == mode].itertuples()):
            axis = j // 2
            sign = (-1) ** j
            # Single most extreme reference under a validation-only manual measurement.
            ref = np.nanargmax(sign * y[:, axis])
            truth = sign * z[:, axis] >= sign * p.threshold
            for key, s in visual_scores(p.prompt, b, a[ref], a).items():
                ap, hit, random, _ = evaluate(truth, -s)
                if key == "descriptor":
                    assert np.isclose(ap, p.AP)
                out.append([mode, p.prompt, key, ref, ap, random, hit])
    f = pd.DataFrame(out, columns=["mode", "prompt", "method", "reference", "AP", "random", "top1"])
    f.to_csv(o / "fusion.csv", index=False)
    print(f.groupby(["mode", "method"]).AP.mean())


def seg():
    d = pd.read_csv(o / "instances.csv")
    t = d[d.split == "test"]
    a = t[t["mode"] == "4"].set_index("ix")
    b = t[t["mode"] == "8"].set_index("ix")
    assert len(a) == len(b) == 50 and (a.truth == b.truth).all()
    delta = b[["ae", "f1", "bias", "dice", "are"]] - a[["ae", "f1", "bias", "dice", "are"]]
    print(delta.mean(), (delta.ae < 0).sum())
    d.groupby(["split", "mode"]).agg(
        {k: ["count", "mean", "median", "max"] for k in d.columns[3:]}
    ).to_csv(o / "segmentation.csv")


if __name__ == "__main__":
    paired()
    fusion()
    seg()
