"""Five-fold function-description retrieval with held-out genes and experiments."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import time

from perturb_lm.engineering.replay_paths import private_path
from rx_common import (
    ATOL,
    CP,
    CP_SHA,
    HUMAN_SHA,
    MANIFESTS,
    digest,
    environment,
    max_rss_bytes,
    metadata,
    prepare_output,
    read_matrix,
    require,
    set_threads,
    verify,
    verify_rx,
    write_json,
)


def fold(key):
    return int(hashlib.sha256(("plm-v1|" + key).encode()).hexdigest(), 16) % 5


def load_cp(root):
    import pandas as pd

    manifest = MANIFESTS / "cp.json"
    verify(manifest, CP_SHA)
    parts = []
    for name, sha, size in json.loads(manifest.read_text())["inputs"]:
        path = root / "cp" / name
        verify(path, sha, size)
        parts.append(pd.read_csv(path, usecols=lambda k: k.startswith("Metadata_")))
    frame = pd.concat(parts, ignore_index=True)
    require(len(parts) == 12 and len(frame) == 4524, "CP profile coverage changed")
    frame = frame.dropna(subset=["Metadata_broad_sample"]).reset_index(drop=True)
    require(
        len(frame) == 4190 and not frame.duplicated(["Metadata_Plate", "Metadata_Well"]).any(),
        "Unexpected CP annotation exclusion population",
    )
    return frame


def clean(raw, forbidden):
    text = re.sub(
        r"\{[^}]*\}|\([^)]*(?:PubMed|ECO:|By similarity)[^)]*\)|FUNCTION:|\[.*?\]", " ", raw
    )
    text = re.sub(r"\b[\w-]*\d[\w-]*\b|\b[A-Z]{2,}\b", " ", forbidden.sub(" ", text))
    return " ".join(re.findall("[a-z]+", text.lower()))


def annotations(source, genes, cp):
    """Use the fixed, provisional redaction rule. Human review remains separate."""
    import pandas as pd

    exclude = set(cp.Metadata_gene.dropna().str.upper())
    ann = pd.read_csv(source, sep="\t", dtype=str, keep_default_na=False)
    ann.columns = ["id", "gene", "alias", "protein", "raw"]
    ann = ann[ann.gene.isin(genes)].copy()
    banned = genes | exclude | set(ann.id)
    banned |= set(cp.Metadata_pert_iname.dropna()) | set(cp.Metadata_InChIKey.dropna())
    for row in ann.itertuples():
        banned.update(row.alias.split())
        banned.add(row.protein.split(" (")[0])
        banned.update(re.findall(r"\(([^()]+)\)", row.protein))
    terms = [re.escape(s) for s in sorted(banned, key=lambda s: (-len(s), s)) if s]
    forbidden = re.compile(r"(?<![a-zA-Z0-9])(?:" + "|".join(terms) + r")(?![a-zA-Z0-9])", re.I)

    def hits(s):
        return "|".join(sorted(set(forbidden.findall(s))))

    ann["clean"] = ann.raw.map(lambda s: clean(s, forbidden))
    ann["hits"] = ann.raw.map(hits)
    ann["proxy_review"] = ann.clean.map(hits)
    ann["elig"] = ~(
        ann.gene.duplicated(False)
        | ann.clean.duplicated(False)
        | ann.gene.str.upper().isin(exclude)
        | ann.clean.str.split().str.len().lt(8)
        | ann.proxy_review.ne("")
    )
    ann["manual_review"] = "pending"
    ann["source"] = "UniProtKB 2026_04, reviewed human Function CC"
    ann["url"] = "https://www.uniprot.org/uniprotkb/" + ann.id + "/entry"
    return ann.drop(columns=["raw"])


def group(x, labels):
    """Average rows with equal weight in sorted label order."""
    import numpy as np

    keys, index = np.unique(labels, return_inverse=True)
    y = np.zeros((len(keys), x.shape[1]))
    np.add.at(y, index, x)
    return keys, y / np.bincount(index)[:, None]


def guide(meta, arr, mask, mu, s):
    selected = meta[mask]
    keys, y = group(arr[mask], selected.treatment)
    genes = selected.drop_duplicates("treatment").set_index("treatment").loc[keys].gene.to_numpy()
    return keys, genes, (y - mu) / s


def score_models(train_text, query_text, Y, G):
    import numpy as np
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import Ridge
    from sklearn.metrics.pairwise import cosine_similarity

    tfidf = TfidfVectorizer().fit(train_text)
    x = tfidf.transform(train_text)
    b = tfidf.transform(query_text)

    def length(values):
        return np.log1p([[len(k.split())] for k in values])

    pred = Ridge(alpha=1, solver="lsqr", tol=1e-8).fit(x, Y).predict(b)
    length_pred = Ridge(alpha=1).fit(length(train_text), Y).predict(length(query_text))
    const_pred = np.tile(Y.mean(0), (len(query_text), 1))
    scores = {
        "function": cosine_similarity(pred, G),
        "length": cosine_similarity(length_pred, G),
        "constant": cosine_similarity(const_pred, G),
    }
    return scores, int((b.getnnz(1) == 0).sum())


def direct_ap(y, scores):
    """Precision at the end of each tied positive threshold, averaged over positives."""
    import numpy as np

    require(y.any() and np.isfinite(scores).all(), "Undefined pilot query")
    return np.mean([np.sum(y & (scores >= p)) / np.sum(scores >= p) for p in scores[y]])


def permutations(scores, mat, ap, rng):
    import numpy as np

    require(
        all(len(np.unique(row)) == len(row) for row in scores),
        "Unexpected function ties invalidate the archived rank-only permutation shortcut",
    )
    order = np.argsort(np.argsort(-scores, axis=1), axis=1) + 1
    assignments = np.stack(
        [(np.arange(1, t.sum() + 1) / np.sort(order[:, t], axis=1)).mean(1) for t in mat], axis=1
    )
    np.testing.assert_allclose(np.diag(assignments), ap, atol=ATOL, rtol=0)
    cols = np.arange(len(mat))
    return np.stack([assignments[rng.permutation(len(mat)), cols] for _ in range(999)])


def run(root, output):
    start = time.monotonic()
    set_threads(1)
    import numpy as np
    import pandas as pd
    from sklearn.metrics import average_precision_score

    verify_rx(root, include_op=False)
    verify(root / "human.tsv", HUMAN_SHA)
    cp = load_cp(root)
    out = prepare_output(output, root)
    meta = metadata(root)
    query = meta.well_type_label == "Query guides"
    controls = meta.well_type_label == "Intron controls"
    genes = set(meta.gene[query])
    ann = annotations(root / "human.tsv", genes, cp)
    text = ann[ann.elig].set_index("gene").clean.to_dict()
    require((len(genes), len(ann), len(text)) == (734, 732, 584), "Annotation population changed")
    ann.to_csv(out / "audit_queue.tsv", sep="\t", index=False)
    print("Verified annotation population", flush=True)
    arr, valid = read_matrix(root / "rx" / CP, meta.index, 32)
    ef = meta.experiment_name.map(fold).to_numpy()
    gf = meta.gene.fillna("none").map(fold).to_numpy()
    use = query.to_numpy() & valid & meta.gene.isin(text).to_numpy()
    rng = np.random.default_rng(20261224)
    rows, masks, null, summary, cache = [], {}, [], [], {}
    for i in range(5):
        tr = use & (ef != i) & (gf != i)
        te = use & (ef == i) & (gf == i)
        ct = controls.to_numpy() & valid & (ef != i)
        require(not set(meta[tr].gene) & set(meta[te].gene), "Gene overlap")
        require(
            not set(meta[tr | ct].experiment_name) & set(meta[te].experiment_name),
            "Experiment overlap",
        )
        require(tr.any() and te.any() and ct.any(), "Fold lacks required support")
        c = arr[ct].astype(float)
        s = c.std(0)
        s[s < 1e-8] = 1
        mu = c.mean(0)
        _, g, y = guide(meta, arr, tr, mu, s)
        tg, Y = group(y, g)
        kk, gg, G = guide(meta, arr, te, mu, s)
        unique, n = np.unique(gg, return_counts=True)
        q = unique[n >= 2]
        ok = np.isin(gg, q)
        kk, gg, G = kk[ok], gg[ok], G[ok]
        require(len(q) > 0, "No eligible queries")
        a = [text[k] for k in tg]
        b = [text[k] for k in q]
        require(set(a).isdisjoint(b), "Identical descriptions crossed the split")
        mat = q[:, None] == gg
        scores, empty_features = score_models(a, b, Y, G)
        for key, values in scores.items():
            ap = []
            for gene, target, z in zip(q, mat, values, strict=True):
                val = average_precision_score(target, z)
                require(abs(val - direct_ap(target, z)) < ATOL, "Pilot AP discrepancy")
                ap.append(val)
                rows.append((i, key, gene, len(z), target.sum(), val))
            masks[str(i) + key] = values
            if key == "function":
                null.append(permutations(values, mat, ap, rng))
        summary.append(
            [
                i,
                len(tg),
                tr.sum(),
                ct.sum(),
                len(unique),
                len(q),
                len(kk),
                len(set(meta[te].experiment_name)),
                empty_features,
            ]
        )
        for key, values in [
            ("tr", tr),
            ("te", te),
            ("ct", ct),
            ("gallery", kk.astype(str)),
            ("query", q.astype(str)),
            ("gene", gg.astype(str)),
        ]:
            masks[str(i) + key] = values
        cache.update(
            {
                str(i) + "training_order": tg.astype(str),
                str(i) + "train_profiles": Y,
                str(i) + "gallery_profiles": G,
            }
        )
        print("Completed fold", i, flush=True)

    df = pd.DataFrame(rows, columns=["fold", "method", "gene", "gallery", "positives", "AP"])
    require(len(df) == 636 and df.gene.nunique() == 212, "Scored query count changed")
    require(not df.duplicated(["gene", "method"]).any(), "Duplicate query or method")
    df.to_csv(out / "ap.csv", index=False)
    pd.DataFrame(
        summary,
        columns=[
            "fold",
            "train_genes",
            "train_wells",
            "train_controls",
            "candidate_genes",
            "query_genes",
            "gallery_guides",
            "test_experiments",
            "empty_features",
        ],
    ).to_csv(out / "folds.csv", index=False)
    draws = np.hstack(null).mean(1)
    np.savez_compressed(out / "scores.npz", **masks, null=draws)
    np.savez_compressed(out / "profile_cache.npz", **cache)
    results = df.groupby("method").AP.mean().to_dict()
    results.update(
        genes=len(df) // 3,
        null=float(draws.mean()),
        null_ge=int((draws >= results["function"]).sum()),
        eligible=len(text),
        unscored=len(text) - df.gene.nunique(),
        seconds=time.monotonic() - start,
        peak_rss_bytes=max_rss_bytes(),
        environment=environment(1),
        files={p.name: digest(p) for p in sorted(out.iterdir()) if p.is_file()},
    )
    write_json(out / "summary.json", results)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", required=True)
    parser.add_argument("--out", required=True)
    opts = parser.parse_args()
    try:
        local_data_root = private_path(opts.data_root)
        local_out = private_path(opts.out)
    except (ValueError, OSError) as error:
        parser.error(str(error))
    run(local_data_root, local_out)


if __name__ == "__main__":
    main()
