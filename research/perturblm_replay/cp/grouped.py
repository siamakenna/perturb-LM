"""CPJUMP1 fixed inner validation. Only the nine development plates are read."""

from __future__ import annotations

import argparse
import hashlib
import io
import itertools
import json
import multiprocessing
import os
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd
import torch
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import Ridge
from sklearn.metrics import average_precision_score
from sklearn.metrics.pairwise import cosine_similarity
from torch import nn
from torch.nn import functional as F

from perturb_lm.engineering.replay_paths import private_path
from perturb_lm.modeling.phase3c import _detect_feature_columns, validate_identifier_stripped_text
from perturb_lm.modeling.preprocessing import MorphologyPreprocessor

MANIFEST = Path(__file__).resolve().parents[1] / "manifests" / "cp.json"
PIN = "488702f582bb2c356c78a6519ad3b7d9319ed3c53b1b145d044841de49e47494"
FINAL = {"BR00116993", "BR00116998", "BR00117000"}
SMOKE = ("BR00116991", "BR00116996", "BR00116997")
FIELDS = [
    "Metadata_gene",
    "Metadata_pert_type",
    "Metadata_control_type",
    "Metadata_negcon_control_type",
]


def require(ok, message):
    if not ok:
        raise ValueError(message)


def development_inputs():
    raw = MANIFEST.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == PIN, "Unexpected CPJUMP1 manifest")
    dev = [r for r in json.loads(raw)["inputs"] if Path(r[0]).parent.name not in FINAL]
    names = [Path(r[0]).parent.name for r in dev]
    require(len(set(names)) == len(dev) == 9, "Expected nine development plates")
    return dev


def load_data(root):
    tables = []
    for name, digest, size in development_inputs():
        blob = (root / "cp" / name).read_bytes()
        require(
            len(blob) == size and hashlib.sha256(blob).hexdigest() == digest,
            "CPJUMP1 input size or checksum mismatch",
        )
        table = pd.read_csv(io.BytesIO(blob), compression="gzip")
        require(set(table.Metadata_Plate) == {Path(name).parent.name}, "Plate mismatch")
        tables.append(table)
    columns = sorted(set.intersection(*(set(_detect_feature_columns(t)) for t in tables)))
    frame = pd.concat(tables, ignore_index=True).dropna(subset=["Metadata_broad_sample"])
    frame = frame.reset_index(drop=True)
    meta = frame.filter(regex="^Metadata_").rename(
        columns={
            "Metadata_Plate": "plate",
            "Metadata_Well": "well",
            "Metadata_broad_sample": "label",
        }
    )
    require(len(frame) == 3111 and len(columns) == 904, "Unexpected profile dimensions")
    require(not meta.duplicated(["plate", "well"]).any(), "Duplicate plate and well")
    require(
        meta.groupby("label")[FIELDS].nunique(dropna=False).max().max() == 1,
        "Inconsistent label descriptions",
    )
    genes = sorted(meta.Metadata_gene.dropna().unique())
    order = np.random.default_rng(20261222).permutation(len(genes))
    codes = {k: f"zzcode{i:04d}" for k, i in zip(genes, order, strict=True)}
    descriptions = [render(meta), render(meta, remove=True), render(meta, codes=codes)]
    for desc in descriptions:
        validate_identifier_stripped_text(pd.DataFrame({"query_text": np.unique(desc)}), frame)
    return frame, columns, meta, descriptions, codes


def render(meta, *, remove=False, codes=None):
    result = []
    for row in meta[FIELDS].fillna("").astype(str).values.tolist():
        if codes is not None and row[0]:
            row[0] = codes[row[0]]
        words = (x.strip() for x in row[int(remove) :])
        terms = dict.fromkeys(
            x for x in words if x.lower() not in {"", "nan", "none", "null", "<na>"}
        )
        result.append(" ".join(terms) or "cellular perturbation")
    return np.asarray(result)


def vectorize(desc, train, query):
    model = TfidfVectorizer(token_pattern=r"(?u)\b\w+\b").fit(desc[train])
    return model.transform(desc[train]).toarray(), model.transform(desc[query]).toarray(), model


def align(original, coded, codes):
    """Reindex renamed terms to preserve the correspondence to initial weights."""
    names = {k.lower(): v for k, v in codes.items()}
    vocab = coded[2].vocabulary_
    order = [vocab.get(names.get(k, k), -1) for k in original[2].get_feature_names_out()]
    require(sorted(order) == list(range(len(vocab))), "Non-bijective coding")
    aligned = tuple(np.ascontiguousarray(a[:, order]) for a in coded[:2])
    for before, after in zip(original[:2], aligned, strict=True):
        require(
            np.array_equal(before.astype(np.float32), after.astype(np.float32)),
            "Aligned float32 features differ",
        )
    return aligned


class Gallery:
    """Positive membership is tested after excluding both spatial coincidences."""

    def __init__(self, val):
        require(not val.duplicated(["plate", "well"]).any(), "Duplicate plate and well")
        require(not val[["plate", "well", "label"]].isna().any().any(), "Missing gallery key")
        require(
            val.Metadata_pert_type.isin(["trt", "control"]).all()
            and (val.groupby("label").Metadata_pert_type.nunique() == 1).all(),
            "Missing, inconsistent or unknown query stratum",
        )
        plate = val.plate.to_numpy()
        well = val.well.to_numpy()
        self.labels = val.label.to_numpy()
        _, self.group = np.unique(self.labels, return_inverse=True)
        valid = (plate[:, None] != plate) & (well[:, None] != well)
        same = self.group[:, None] == self.group
        self.query = np.flatnonzero((valid & same).any(axis=1))
        self.mask = valid[self.query]
        self.key = self.group[self.query]
        self.trt = val.Metadata_pert_type.to_numpy()[self.query] == "trt"
        self.spots = set()
        for group in (self.trt, ~self.trt):
            idx = np.flatnonzero(group)
            if len(idx):
                self.spots.update(idx[[0, len(idx) // 2, -1]].tolist())

    def score(self, scores):
        require(
            scores.shape == self.mask.shape and np.isfinite(scores).all(),
            "Bad score shape or non-finite scores",
        )
        i = np.arange(len(self.query))
        pooled = np.full((len(i), int(self.group.max()) + 1), -np.inf)
        np.maximum.at(pooled, (i[:, None], self.group), np.where(self.mask, scores, -np.inf))
        threshold = pooled[i, self.key]
        require(np.isfinite(threshold).all(), "Missing positive after masking")
        ranks = np.sum(pooled >= threshold[:, None], axis=1)
        # Independent check from unpooled scores, without integer label codes.
        for k in self.spots:
            by_label = {}
            for label, value in zip(
                self.labels[self.mask[k]], scores[k, self.mask[k]], strict=True
            ):
                by_label[label] = max(by_label.get(label, -np.inf), value)
            correct = np.asarray(list(by_label)) == self.labels[self.query[k]]
            ap = average_precision_score(correct, list(by_label.values()))
            require(abs(ap - 1 / ranks[k]) < 1e-13, "Independent AP check failed")
        return ranks, np.isfinite(pooled).sum(axis=1)

    def summary(self, ap):
        require(
            ap.shape == self.key.shape and ((ap > 0) & (ap <= 1)).all(),
            "Expected one finite, positive AP per supported query",
        )
        treatment = [ap[self.key == k].mean() for k in np.unique(self.key[self.trt])]
        return {
            "treatment_macro": float(np.mean(treatment)) if treatment else None,
            "control": float(ap[~self.trt].mean()) if (~self.trt).any() else None,
        }


def sample_groups(meta):
    labels = meta.label.to_numpy()
    gene = meta.Metadata_gene.fillna("unknown").to_numpy()
    groups = defaultdict(list)
    for label in sorted(set(labels)):
        idx = np.flatnonzero(labels == label)
        if len(idx) >= 2:
            groups[gene[idx[0]]].append(idx)
    return groups


def sample_batch(rng, groups, plates):
    # One exact label per sampled literal gene and two distinct training wells.
    result = []
    for gene in rng.choice(sorted(groups), 48, replace=False):
        options = groups[gene]
        idx = options[rng.integers(len(options))]
        first = rng.choice(idx)
        others = idx[plates[idx] != plates[first]]
        if not len(others):
            others = idx[idx != first]
        result.extend([first, rng.choice(others)])
    return result


def contrastive_loss(sim, pos):
    return (sim.logsumexp(1) - sim.masked_fill(~pos, -torch.inf).logsumexp(1)).mean()


def dual(text, y, gallery, eigensystem, meta, name):
    seed = {"dual_s1": 1, "dual_s2": 2}.get(name, 0)
    torch.manual_seed(seed)
    rng = np.random.default_rng(seed)
    values, vectors = eigensystem
    basis = vectors[:, -64:]
    if name == "dual_white":
        basis = basis / (values[-64:] + 0.1) ** 0.5
    x, t = text[:2]
    x, y, t, g = [torch.tensor(a, dtype=torch.float32) for a in (x, y @ basis, t, gallery @ basis)]

    def layer(width):
        if name == "dual_nonlinear":
            return nn.Sequential(nn.Linear(width, 48), nn.GELU(), nn.Linear(48, 32))
        return nn.Linear(width, 32)

    encoder, head = layer(x.shape[1]), layer(64)
    parameters = list(encoder.parameters()) + list(head.parameters())
    optimizer = torch.optim.AdamW(parameters, lr=0.003, weight_decay=0.01)
    plates = meta.plate.to_numpy()
    labels = meta.label.to_numpy()
    groups = sample_groups(meta)
    for _ in range(12 * 8):
        idx = sample_batch(rng, groups, plates)
        optimizer.zero_grad()
        a, b = F.normalize(encoder(x[idx])), F.normalize(head(y[idx]))
        keys = labels[idx]
        pos = torch.tensor(keys[:, None] == keys)
        sim = (a @ b.T) / 0.1
        loss = (contrastive_loss(sim, pos) + contrastive_loss(sim.T, pos)) / 2
        loss.backward()
        optimizer.step()
    with torch.no_grad():
        return cosine_similarity(encoder(t).numpy().astype(float), head(g).numpy().astype(float))


def run_fold(data, block):
    frame, columns, meta, descriptions, codes = data
    require(
        len(block) == len(set(block)) == 3
        and set(block) <= set(meta.plate)
        and not FINAL.intersection(block),
        "Unexpected validation plates",
    )
    test = meta.plate.isin(block).to_numpy()
    train = ~test
    fit = MorphologyPreprocessor().fit(frame[train], feature_columns=columns)
    y, g = fit.transform(frame[train]), fit.transform(frame[test])
    values, vectors = np.linalg.eigh(np.cov(y, rowvar=False))
    transform = (vectors * (values.clip(min=0) + 1.0) ** (-0.5)) @ vectors.T
    centered_y, centered_g = (y - y.mean(0)) @ transform, (g - y.mean(0)) @ transform
    gallery = Gallery(meta[test])
    query = np.flatnonzero(test)[gallery.query]
    tq = meta.iloc[query[gallery.trt]]
    texts = [vectorize(desc, train, query) for desc in descriptions]
    aligned = align(texts[0], texts[2], codes)
    methods, ranks = {}, {}

    def score(name, raw):
        rank, counts = gallery.score(raw)
        methods[name] = gallery.summary(1 / rank)
        ranks[name] = rank
        return counts

    for text, suffix in zip(texts, ("", "_mask", "_code"), strict=True):
        x, t = text[:2]
        if not suffix:
            for strength in (1, 10):
                pred = Ridge(alpha=float(strength)).fit(x, y).predict(t)
                score(f"ridge{strength}", cosine_similarity(pred, g))
        pred = Ridge(alpha=1.0).fit(x, centered_y).predict(t)
        counts = score("whiten" + suffix, cosine_similarity(pred, centered_g))
        names = (
            ["dual" + suffix]
            if suffix
            else [
                "dual",
                "dual_s1",
                "dual_s2",
                "dual_white",
                "dual_nonlinear",
            ]
        )
        for name in names:
            raw = dual(text, y, g, (values, vectors), meta[train], name)
            score(name, raw)
            if name == "dual":
                reference = raw
    reordered = dual(aligned, y, g, (values, vectors), meta[train], "dual")
    score("dual_aligned", reordered)
    uniform = np.cumsum(1 / np.arange(1, counts.max() + 1))[counts - 1] / counts
    methods["uniform"] = gallery.summary(uniform)
    return {
        "treatment": len(tq),
        "control": int((~gallery.trt).sum()),
        "seen_label": int(tq.label.isin(meta.label[train]).sum()),
        "seen_gene": int(tq.Metadata_gene.isin(meta.Metadata_gene[train].dropna()).sum()),
        "sklearn_ap_checks": len(gallery.spots) * len(ranks),
        "aligned_score_bytes_identical": reordered.tobytes() == reference.tobytes(),
        "alignment_rank_changes": int((ranks["dual_aligned"] != ranks["dual"]).sum()),
        "unmatched_order_rank_changes": int((ranks["dual_code"] != ranks["dual"]).sum()),
        "whitened_code_rank_changes": int((ranks["whiten_code"] != ranks["whiten"]).sum()),
        "metrics": methods,
    }


def summarize(folds, smoke):
    frequencies = Counter(f["treatment"] for f in folds)
    require(
        frequencies == ({52: 1} if smoke else {0: 34, 52: 40, 78: 10}),
        "Unexpected treatment support",
    )
    totals = {k: sum(f[k] for f in folds) for k in folds[0] if k != "metrics"}
    require(totals["control"] == (128 if smoke else 8792), "Unexpected control support")
    require(
        totals["seen_gene"] == totals["seen_label"] == totals["treatment"],
        "Unexpected overlap with training rows",
    )
    # A missing *supported* mean would silently change the denominator of just
    # one method if all nulls were simply dropped before averaging.
    for fold in folds:
        require(
            fold["metrics"].keys() == folds[0]["metrics"].keys() and len(fold["metrics"]) == 14,
            "Incomplete method panel",
        )
        require(
            fold["seen_gene"] == fold["seen_label"] == fold["treatment"],
            "Unexpected within-fold overlap with training rows",
        )
        require(
            fold["control"] > 0 and fold["sklearn_ap_checks"] == (78 if fold["treatment"] else 39),
            "Unexpected control or AP check coverage",
        )
        for estimates in fold["metrics"].values():
            for metric, stratum in (("treatment_macro", "treatment"), ("control", "control")):
                value = estimates[metric]
                require(
                    (type(value) is float and 0 < value <= 1) if fold[stratum] else value is None,
                    "Metric and supported stratum disagree",
                )
    metrics = {}
    for method in folds[0]["metrics"]:
        metrics[method] = {}
        for field in ("treatment_macro", "control"):
            values = [f["metrics"][method][field] for f in folds]
            metrics[method][field] = float(np.mean([v for v in values if v is not None]))
    return {
        "mode": "smoke" if smoke else "full",
        "manifest_sha256": PIN,
        "folds": len(folds),
        "folds_with_treatments": len(folds) - frequencies[0],
        "treatment_count_histogram": dict(sorted(frequencies.items())),
        "totals": totals,
        "equal_fold_means": metrics,
    }


def run_blocks(root, blocks):
    torch.set_num_threads(1)
    torch.use_deterministic_algorithms(True)
    data = load_data(root)
    result = []
    for i, block in blocks:
        result.append((i, run_fold(data, block)))
        print(f"Completed split {i + 1}", flush=True)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--smoke", action="store_true", help="One historical inner split")
    parser.add_argument("--workers", type=int, choices=(1, 2), default=1)
    args = parser.parse_args()
    try:
        local_data_root = private_path(args.data_root)
        local_output = private_path(args.output)
    except (ValueError, OSError) as error:
        parser.error(str(error))
    os.umask(0o077)
    output = local_output.resolve()
    require(
        not output.is_relative_to(Path(__file__).resolve().parents[3]),
        "Choose a new output directory outside the checkout",
    )
    require(not output.is_relative_to(local_data_root), "Keep outputs separate from input data")
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    plates = sorted(Path(r[0]).parent.name for r in development_inputs())
    blocks = [SMOKE] if args.smoke else list(itertools.combinations(plates, 3))
    work = list(enumerate(blocks))
    if args.workers == 1 or args.smoke:
        results = run_blocks(local_data_root, work)
    else:
        with ProcessPoolExecutor(2, mp_context=multiprocessing.get_context("spawn")) as pool:
            futures = [pool.submit(run_blocks, local_data_root, work[i::2]) for i in range(2)]
            results = [r for future in futures for r in future.result()]
    folds = [row for _, row in sorted(results)]
    summary = summarize(folds, args.smoke)
    totals = summary["totals"]
    require(
        totals["aligned_score_bytes_identical"] == len(folds)
        and totals["alignment_rank_changes"] == 0,
        "Coordinate control failed. No summary was written.",
    )
    for name, value in (("splits", folds), ("summary", summary)):
        with (output / f"{name}.json").open("x") as file:
            json.dump(value, file, allow_nan=False, indent=2)
            file.write("\n")


if __name__ == "__main__":
    main()
