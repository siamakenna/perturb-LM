"""Offline checks of fixed-gallery matching and training-set exclusions."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
from collections import Counter, defaultdict
from functools import cache
from itertools import combinations
from pathlib import Path

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import Ridge
from sklearn.metrics import average_precision_score
from sklearn.metrics.pairwise import cosine_similarity
from threadpoolctl import threadpool_limits

from perturb_lm.engineering.replay_paths import private_path

HGNC_SHA = "fc4222387a3a348f28f535ceb61155ac4924812ce980af51b7a36c9db09a2165"
RX_SHA = "0f69ea7d2122c0c2ccace20a34fc70f0fec11a06cc4fca5eed550c0bc6985913"
TEXT_SHA = "9dc8c88601469b201768d90cf06e53aa7ef1222c7167550ab75105bcefa56c63"
FACTORS = ("guide_count", "length_band", "coverage_band", "group_status", "experiment_set")
METHODS = ("function", "length", "constant")
SEEDS = (20261231, 20261232, 20261233)
TOL = 1e-12


def require(condition, message):
    if not condition:
        raise ValueError(message)


def rows(path, sep=","):
    with path.open(encoding="utf-8-sig", newline="") as source:
        yield from csv.DictReader(source, delimiter=sep)


def table(path, records):
    with path.open("x", encoding="utf-8", newline="") as out:
        writer = csv.DictWriter(out, records[0].keys(), delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerows(records)


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def verify(path, expected):
    with path.open("rb") as source:
        require(hashlib.file_digest(source, "sha256").hexdigest() == expected, "Input digest")


@cache
def fold(label):
    return int(sha("plm-v1|" + label), 16) % 5


def verify_language(language, matching_only):
    """Reject incomplete or mixed runs before opening any private matrices."""
    summary = json.loads((language / "summary.json").read_text(encoding="utf-8"))
    require(summary["genes"] == 212 and summary["eligible"] == 584, "Pilot population")
    files = ["ap.csv", "audit_queue.tsv", "scores.npz", "folds.csv"]
    if not matching_only:
        files.append("profile_cache.npz")
    for name in files:
        require(name in summary["files"], "Missing pilot digest")
        verify(language / name, summary["files"][name])


def annotations(language, hgnc):
    verify(hgnc, HGNC_SHA)
    eligible = [r for r in rows(language / "audit_queue.tsv", "\t") if r["elig"] == "True"]
    text = {r["gene"]: r["clean"] for r in eligible}
    require(len(eligible) == len(text) == len(set(text.values())) == 584, "Eligibility")
    require(sha(json.dumps(text, sort_keys=True, ensure_ascii=False)) == TEXT_SHA, "Text digest")
    groups = {}
    for r in rows(hgnc, "\t"):
        g = r["symbol"]
        if r["status"] == "Approved" and g in text:
            require(g not in groups, "Ambiguous symbol")
            groups[g] = set(r["gene_group_id"].split("|")) - {""}
    require(groups.keys() == text.keys(), "Missing approved symbol")
    return text, groups


def wording(text):
    """Flag symmetric pairs by exact five-word spans, without looking at any scores."""
    spans = {}
    for gene, description in text.items():
        words = description.split()
        require(len(words) >= 5, "Short description")
        spans[gene] = {tuple(words[j : j + 5]) for j in range(len(words) - 4)}
    matches = {g: set() for g in text}
    for a, b in combinations(spans, 2):
        left, right = spans[a], spans[b]
        n = len(left & right)
        if 2 * n >= len(left) + len(right) - n or (
            n >= 5 and 5 * n >= 4 * min(len(left), len(right))
        ):
            matches[a].add(b)
            matches[b].add(a)
    return matches


def candidate_ap(scores, queries, labels):
    """AP for each source score row against each possible target gene, including ties."""
    hit = labels[:, None] == queries[None, :]
    require(scores.shape == (len(queries), len(labels)), "Score dimensions")
    require(np.isfinite(scores).all(), "Non-finite scores")
    require((hit.sum(1) == 1).all() and (hit.sum(0) > 0).all(), "Gallery partition")
    result = np.empty((len(queries), len(queries)))
    for i, s in enumerate(scores):
        order = np.argsort(-s, kind="stable")
        end = np.r_[np.flatnonzero(np.diff(s[order])), len(order) - 1]
        positives = hit[order].cumsum(axis=0)[end]
        increments = np.diff(positives, axis=0, prepend=0)
        result[i] = (increments * positives / (end[:, None] + 1)).sum(0) / hit.sum(0)
    return result


def checked_fold(i, meta, raw, text, groups, stored):
    p = str(i)
    q, labels, gallery = (raw[p + name] for name in ("query", "gene", "gallery"))
    tr, te, ct = (raw[p + name] for name in ("tr", "te", "ct"))
    require(all(m.shape == (len(meta),) and m.dtype == bool for m in (tr, te, ct)), "Masks")
    require(not np.any((tr & te) | (tr & ct) | (te & ct)), "Overlapping masks")
    train, held, wells, guide = set(), defaultdict(set), Counter(), {}
    for j in np.flatnonzero(tr | te | ct):
        _, g, exp, treatment, kind = meta[j]
        if ct[j]:
            require(kind == "Intron controls" and fold(exp) != i, "Control assignment")
            continue
        require(kind == "Query guides" and g in text, "Training or test well")
        if tr[j]:
            require(fold(g) != i and fold(exp) != i, "Training split")
            train.add(g)
        else:
            require(fold(g) == i and fold(exp) == i, "Test split")
            held[g].add(exp)
            wells[g] += 1
            require(guide.setdefault(treatment, g) == g, "Ambiguous guide")
    require(sorted(held) == q.tolist() and sorted(guide) == gallery.tolist(), "Gallery order")
    require([guide[k] for k in gallery] == labels.tolist(), "Gallery labels")
    count = Counter(labels)
    require(min(count.values()) >= 2 and len(train) > 1, "Insufficient support")
    train_groups = set().union(*(groups[g] for g in train))
    lengths = [len(text[g].split()) for g in q]
    median_words, median_wells = np.median(lengths), np.median(list(wells.values()))
    factors = []
    for g, words in zip(q, lengths, strict=True):
        overlap = "shared" if groups[g] & train_groups else "none_recorded"
        factors.append(
            (
                count[g],
                words > median_words,
                wells[g] > median_wells,
                overlap if groups[g] else "unknown",
                "|".join(sorted(held[g])),
            )
        )
    matrices = {}
    for method in METHODS:
        ap = candidate_ap(raw[p + method], q, labels)
        reference = [stored[i, g, method] for g in q]
        np.testing.assert_allclose(np.diag(ap), reference, atol=TOL, rtol=0)
        matrices[method] = ap
    require(
        np.allclose(matrices["constant"], matrices["constant"][0], atol=TOL, rtol=0),
        "Constant rows vary",
    )
    return dict(fold=i, q=q, labels=labels, train=sorted(train), factors=factors, ap=matrices)


def verify_support(folds, raw, metadata, fold_rows, ap_rows):
    """Check membership, counts and positive denominators independently of stored AP."""
    # Any participating well occurs in several training folds. Infer its use
    # from their union and enforce the split rule in every individual fold.
    used = np.logical_or.reduce([raw[f"{i}{k}"] for i in range(5) for k in ("tr", "te", "ct")])
    ids = np.flatnonzero(used)
    experiment = np.array([fold(metadata[j][2]) for j in ids])
    gene = np.array([fold(metadata[j][1]) for j in ids])
    control = np.array([metadata[j][4] == "Intron controls" for j in ids])
    sizes = {int(r["fold"]): r for r in fold_rows}
    require(len(fold_rows) == len(sizes) == len(folds), "Missing or duplicate fold counts")
    counts = {}
    for f in folds:
        i = f["fold"]
        tr, te, ct = (raw[f"{i}{k}"][ids] for k in ("tr", "te", "ct"))
        require(
            np.array_equal(tr, ~control & (experiment != i) & (gene != i))
            and np.array_equal(te, ~control & (experiment == i) & (gene == i))
            and np.array_equal(ct, control & (experiment != i)),
            "Inconsistent cross-fold well membership",
        )
        counts[i] = Counter(f["labels"])
        expected = dict(
            train_genes=len(f["train"]),
            train_wells=int(tr.sum()),
            train_controls=int(ct.sum()),
            candidate_genes=len(f["q"]),
            query_genes=len(f["q"]),
            gallery_guides=len(f["labels"]),
            test_experiments=len({metadata[j][2] for j in ids[te]}),
        )
        require(all(int(sizes[i][k]) == v for k, v in expected.items()), "Fold count mismatch")
    for row in ap_rows:
        i = int(row["fold"])
        require(
            int(row["gallery"]) == len(folds[i]["labels"])
            and int(row["positives"]) == counts[i][row["gene"]],
            "AP denominator mismatch",
        )


def load_inputs(rx, language, text, groups):
    verify(rx, RX_SHA)
    keys = ("well_id", "gene", "experiment_name", "treatment", "well_type_label")
    meta = [tuple(r[k] for k in keys) for r in rows(rx) if r["perturbation_type"] == "CRISPR"]
    require(len({r[0] for r in meta}) == len(meta), "Duplicate wells")
    records = list(rows(language / "ap.csv"))
    stored = {(int(r["fold"]), r["gene"], r["method"]): float(r["AP"]) for r in records}
    require(len(stored) == len(records) == 636, "Baseline AP count")
    with np.load(language / "scores.npz", allow_pickle=False) as f:
        raw = dict(f)
    folds = [checked_fold(i, meta, raw, text, groups, stored) for i in range(5)]
    require([len(f["q"]) for f in folds] == [59, 27, 49, 26, 51], "Pilot support changed")
    verify_support(folds, raw, meta, list(rows(language / "folds.csv")), records)
    return folds, raw


def restrictions(factors, mask):
    """Each row and column denotes a gene in a single held-out fold."""
    blocks = defaultdict(list)
    for j, values in enumerate(factors):
        blocks[tuple(v for bit, v in enumerate(values) if mask & (1 << bit))].append(j)
    return [np.array(blocks[k]) for k in sorted(blocks)]


def expectations(matrix, blocks):
    result = np.empty(len(matrix))
    size = np.zeros(len(matrix), dtype=int)
    for ids in blocks:
        result[ids] = matrix[np.ix_(ids, ids)].mean(0)
        size[ids] = len(ids)
    require(np.all(size > 0), "Incomplete strata")
    return result, size


def check_draws(folds, original):
    """Replay the original 999 draws plus four fixed within-stratum diagnostics."""
    reports = []
    for seed, mask in enumerate((0, 1, 7, 15, 31), start=20261224):
        rng = np.random.default_rng(seed)
        samples, observed, movable = [], [], []
        for f in folds:
            blocks = restrictions(f["factors"], mask)
            matrix = f["ap"]["function"]
            _, sizes = expectations(matrix, blocks)
            indexes = np.arange(len(matrix))
            src = np.tile(indexes, (999, 1))
            for ids in blocks:
                if len(ids) > 1:
                    for draw in src:
                        draw[ids] = ids[rng.permutation(len(ids))]
            samples.append(matrix[src, indexes])
            observed.append(np.diag(matrix))
            movable.append(sizes > 1)
        all_draws = np.hstack(samples)
        if mask == 0:
            np.testing.assert_allclose(all_draws.mean(1), original, atol=TOL, rtol=0)
        keep = np.concatenate(movable)
        mean = np.concatenate(observed)[keep].mean()
        draws = all_draws[:, keep].mean(1)
        reports.append(
            dict(
                mask=mask,
                seed=seed,
                movable=int(keep.sum()),
                observed=float(mean),
                simulated=float(draws.mean()),
                draws_at_least=int((draws >= mean - TOL).sum()),
            )
        )
    return reports


def designs(folds):
    strict = [
        expectations(f["ap"]["function"], restrictions(f["factors"], 31))[1] > 1 for f in folds
    ]
    require(sum(int(x.sum()) for x in strict) == 65, "Strict matching population")
    reports = []
    for mask in range(32):
        factors = "+".join(k for j, k in enumerate(FACTORS) if mask & (1 << j)) or "fold_only"
        blocks = [restrictions(f["factors"], mask) for f in folds]
        for method in METHODS:
            observed = np.concatenate([np.diag(f["ap"][method]) for f in folds])
            parts = [expectations(f["ap"][method], b) for f, b in zip(folds, blocks, strict=True)]
            exact = np.concatenate([v[0] for v in parts])
            sizes = np.concatenate([v[1] for v in parts])
            index = np.concatenate([np.full(len(f["q"]), f["fold"]) for f in folds])
            frozen = np.concatenate(strict)
            for i in ["all", *range(5)]:
                base = sizes > 0 if i == "all" else index == i
                for population, group in [
                    ("all", base),
                    ("strict", base & frozen),
                    ("strict_complement", base & ~frozen),
                    ("design_movable", base & (sizes > 1)),
                ]:
                    require(group.any(), "Empty historical target set")
                    actual, expected = observed[group].mean(), exact[group].mean()
                    reports.append(
                        dict(
                            mask=mask,
                            factors=factors,
                            fold=i,
                            population=population,
                            method=method,
                            n=int(group.sum()),
                            swappable=int((sizes[group] > 1).sum()),
                            observed=actual,
                            exact_expectation=expected,
                            gap=actual - expected,
                        )
                    )
    return reports


def refit(text, train, profiles, q, gallery):
    a, b = [text[g] for g in train], [text[g] for g in q]
    require(len(a) >= 2 and set(a).isdisjoint(b), "Invalid training set")
    v = TfidfVectorizer().fit(a)
    x, test = v.transform(a), v.transform(b)
    require((test.getnnz(1) > 0).all(), "Empty query vector")
    model = Ridge(alpha=1, solver="lsqr", tol=1e-8).fit(x, profiles)

    def length(t):
        return np.log1p([[len(s.split())] for s in t])

    return {
        "function": cosine_similarity(model.predict(test), gallery),
        "length": cosine_similarity(
            Ridge(alpha=1).fit(length(a), profiles).predict(length(b)), gallery
        ),
        "constant": cosine_similarity(np.tile(profiles.mean(0), (len(q), 1)), gallery),
    }


def deletions(f, groups, matches):
    train, q = f["train"], f["q"]
    test_groups = set().union(*(groups[g] for g in q))
    overlap = {g for g in train if groups[g] & test_groups}
    wording_hits = set(train) & set().union(*(matches[g] for g in q))
    result = {"full": set(), "group_removed": overlap, "text_removed": wording_hits}
    for seed in SEEDS:
        order = sorted(train, key=lambda g: (sha(f"plm-purge-v1|{seed}|{f['fold']}|{g}"), g))
        for name, amount in [("group", len(overlap)), ("text", len(wording_hits))]:
            result[f"{name}_size_{seed}"] = set(order[:amount])
    return result


def exclusion_results(folds, raw, cache_path, text, groups, matches):
    """Preserve every original held-out guide and gene in every arm."""
    with np.load(cache_path, allow_pickle=False) as profile_cache:
        for f in folds:
            p = str(f["fold"])
            require(profile_cache[p + "training_order"].tolist() == f["train"], "Training order")
            f["Y"] = profile_cache[p + "train_profiles"]
            f["G"] = profile_cache[p + "gallery_profiles"]
            require(
                f["Y"].shape[0] == len(f["train"]) and len(f["G"]) == len(f["labels"]),
                "Profile dimensions",
            )
            f["deletions"] = deletions(f, groups, matches)
    reports = []
    for arm in folds[0]["deletions"]:
        summary = []
        for f in folds:
            index, train, q = f["fold"], f["train"], f["q"]
            keep = np.array([g not in f["deletions"][arm] for g in train])
            y = f["Y"] if keep.all() else f["Y"][keep]
            scores = refit(text, np.asarray(train)[keep], y, q, f["G"])
            for method, matrix in scores.items():
                if arm == "full":
                    np.testing.assert_allclose(matrix, raw[str(index) + method], atol=TOL, rtol=0)
                diagonal = np.diag(candidate_ap(matrix, q, f["labels"]))
                for g, row, ap in zip(q, matrix, diagonal, strict=True):
                    check = average_precision_score(f["labels"] == g, row)
                    require(abs(ap - check) <= TOL, "Tie-aware calculation mismatch")
                    affected = bool(matches[g] & f["deletions"]["text_removed"])
                    summary.append((index, method, affected, ap))
        for i in ["all", *range(5)]:
            for status in ["all", "affected", "unaffected"]:
                selected = [
                    r
                    for r in summary
                    if (i == "all" or r[0] == i)
                    and (status == "all" or r[2] == (status == "affected"))
                ]
                metrics = {m: [r[3] for r in selected if r[1] == m] for m in METHODS}
                reports.append(
                    dict(
                        arm=arm,
                        fold=i,
                        status=status,
                        n=len(metrics["function"]),
                        removed_training_genes=sum(
                            len(f["deletions"][arm]) for f in folds if i in ["all", f["fold"]]
                        ),
                        **{m: float(np.mean(v)) if v else None for m, v in metrics.items()},
                    )
                )
        print(f"Checked {arm}", flush=True)
    return reports


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("data-root", "language", "hgnc", "out"):
        parser.add_argument("--" + name, required=True)
    parser.add_argument("--matching-only", action="store_true")
    args = parser.parse_args()
    try:
        local_data_root = private_path(args.data_root)
        local_language = private_path(args.language)
        local_hgnc = private_path(args.hgnc)
        local_out = private_path(args.out)
    except (ValueError, OSError) as error:
        parser.error(str(error))
    out = local_out.resolve()
    require(not out.is_relative_to(Path(__file__).resolve().parents[3]), "Output inside checkout")
    for source in (local_data_root, local_language):
        require(not out.is_relative_to(source.resolve()), "Output inside inputs")
    verify_language(local_language, args.matching_only)
    os.umask(0o077)
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    text, groups = annotations(local_language, local_hgnc)
    matches = wording(text)
    pairs = sum(map(len, matches.values())) // 2
    require(pairs == 167, "Historical wording screen changed")
    folds, raw = load_inputs(local_data_root / "rx/rx.csv", local_language, text, groups)
    designs_table = designs(folds)
    table(out / "designs.tsv", designs_table)
    table(out / "draws.tsv", check_draws(folds, raw["null"]))
    print("Checked 32 matching designs and five sets of 999 draws", flush=True)
    if not args.matching_only:
        with threadpool_limits(limits=1):
            result = exclusion_results(
                folds, raw, local_language / "profile_cache.npz", text, groups, matches
            )
        table(out / "deletions.tsv", result)
    exposures = [(g, t) for f in folds for g in f["q"] for t in set(f["train"]) & matches[g]]
    status = dict(
        queries_with_wording_partner=len({g for g, _ in exposures}),
        wording_pair_occurrences=len(exposures),
        sharing_recorded_group=sum(bool(groups[g] & groups[t]) for g, t in exposures),
        group_overlap=dict(Counter(r[3] for f in folds for r in f["factors"])),
        eligible=len(text),
        wording_pairs=pairs,
        scored=sum(len(f["q"]) for f in folds),
        matching_only=args.matching_only,
        refits_completed=not args.matching_only,
    )
    (out / "completed.json").write_text(json.dumps(status, indent=2) + "\n", encoding="utf-8")
