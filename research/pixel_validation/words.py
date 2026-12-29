import re
from pathlib import Path

import numpy as np
import pandas as pd
from retrieval import evaluate
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

path = Path("language")
a = pd.read_csv(path / "audit_queue.tsv", sep="\t", keep_default_na=False).set_index("gene")
h = pd.read_csv("data/hgnc_complete_set.txt", sep="\t", keep_default_na=False, low_memory=False)
stop = {
    x.lower()
    for k in ["symbol", "alias_symbol", "prev_symbol"]
    for group in h[k]
    for x in group.split("|")
    if re.fullmatch("[A-Za-z]+", x)
}
m = np.load(path / "scores.npz")
p = np.load(path / "profile_cache.npz")
rows = []
for j in map(str, range(5)):
    tr = p[j + "training_order"]
    q = m[j + "query"]
    genes = m[j + "gene"]
    y = p[j + "train_profiles"]
    g = p[j + "gallery_profiles"]
    assert not set(q) & set(tr)
    for mode in ["clean", "hgnc", "common", "symbol", "matched_swap"]:
        docs = a.loc[np.r_[tr, q], "clean"].tolist()
        if mode == "symbol":
            docs = ["id" + x.lower() for x in np.r_[tr, q]]
        if mode in ("hgnc", "common"):
            docs = [" ".join(w for w in d.split() if w not in stop) for d in docs]
        tf = TfidfVectorizer(min_df=5 if mode == "common" else 1)
        x = tf.fit_transform(docs[: len(tr)])
        z = tf.transform(docs[len(tr) :])
        # Centered dual solution to ridge, checked against saved lsqr.
        mean = np.asarray(x.mean(0))
        xx = (x @ x.T).toarray()
        b = (z @ x.T).toarray()
        K = xx - xx.mean(0) - xx.mean(1)[:, None] + xx.mean()
        B = b - xx.mean(0) - b.mean(1)[:, None] + xx.mean()
        pred = y.mean(0) + B @ np.linalg.solve(K + np.eye(len(K)), y - y.mean(0))
        s = cosine_similarity(pred, g)
        if mode == "clean":
            print(j, "max score difference", np.max(abs(s - m[j + "function"])), flush=True)
            np.testing.assert_allclose(s, m[j + "function"], atol=1e-6, rtol=0)
        if mode == "matched_swap":
            order = np.argsort([len(x.split()) for x in docs[len(tr) :]], kind="stable")
            idx = np.arange(len(q))
            for block in np.array_split(order, len(order) // 2):
                idx[block] = np.roll(block, 1)
            assert np.all(idx != np.arange(len(q)))
            s = s[idx]
        for direction, values, ids, targets in [
            ("text-profile", s, q, genes),
            ("profile-text", s.T, genes, q),
        ]:
            for n, (r, identity) in enumerate(zip(values, ids, strict=True)):
                ap, hit, rand, _ = evaluate(targets == identity, -r)
                rows.append(
                    (j, mode, direction, n, identity, ap, hit, rand, int((z.getnnz(1) == 0).sum()))
                )
t = pd.DataFrame(
    rows, columns=["fold", "mode", "direction", "i", "gene", "ap", "top1", "random", "empty"]
)
t.to_csv("language_new.csv", index=False)
z = t.groupby(["fold", "mode", "direction", "gene"]).mean(numeric_only=True).reset_index()
o = z.groupby(["mode", "direction"]).agg(
    {"ap": "mean", "top1": "mean", "random": "mean", "gene": "count"}
)
o["empty_texts"] = (
    t.groupby(["mode", "direction", "fold"])["empty"].max().groupby(level=[0, 1]).sum()
)
o.to_csv("out/language.csv")
print(o)
