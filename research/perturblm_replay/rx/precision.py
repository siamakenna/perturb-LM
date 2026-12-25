"""Recompute exact-guide and same-gene cross-guide AP under one precision setting."""

from __future__ import annotations

import argparse
import hashlib
import time

from perturb_lm.engineering.replay_paths import private_path
from rx_common import (
    CP,
    OP,
    digest,
    environment,
    max_rss_bytes,
    metadata,
    prepare_output,
    read_matrix,
    require,
    set_threads,
    verify_rx,
    write_json,
)


def anchors(well_ids, experiment, guide):
    """One stable hash minimum for every observed (experiment, guide) pair."""
    import numpy as np

    chosen = {}
    for i, name in enumerate(well_ids):
        key = experiment[i], guide[i]
        candidate = hashlib.sha256(name.encode()).digest(), i
        if key not in chosen or candidate < chosen[key]:
            chosen[key] = candidate
    return np.sort([item[1] for item in chosen.values()])


def endpoint(row, own, genes):
    """An unavailable positive gives NaN. All scores tied at a threshold count."""
    import numpy as np

    exact = 1 / (row >= row[own]).sum() if np.isfinite(row[own]) else np.nan
    other = row.copy()
    other[own] = -np.inf
    pos = other[(genes == genes[own]) & np.isfinite(other)]
    cross = np.mean([(pos >= x).sum() / (other >= x).sum() for x in pos]) if len(pos) else np.nan
    return exact, cross


def score(x, q, ex, addr, guide, genes):
    """Mask first, max-pool per guide second. Block size is part of the replay."""
    import numpy as np

    order = guide.argsort(kind="stable")
    cuts = np.r_[0, np.flatnonzero(np.diff(guide[order])) + 1]
    exact = np.full(len(q), np.nan)
    cross = exact.copy()
    candidates = np.empty(len(q), dtype=int)
    for offset in range(0, len(q), 64):
        block = q[offset : offset + 64]
        sim = x[block] @ x.T
        bad = (ex[block, None] == ex) | (addr[block, None] == addr)
        sim[bad] = -np.inf
        pooled = np.maximum.reduceat(sim[:, order], cuts, axis=1)
        candidates[offset : offset + len(block)] = np.isfinite(pooled).sum(1)
        for j, (index, row) in enumerate(zip(block, pooled, strict=True)):
            exact[offset + j], cross[offset + j] = endpoint(row, guide[index], genes)
    return exact, cross, candidates


def run(data, output, dtype, threads):
    start = time.monotonic()
    set_threads(threads)
    import numpy as np
    import pandas as pd
    from sklearn.preprocessing import normalize

    verify_rx(data, include_op=True)
    out = prepare_output(output, data)
    frame = metadata(data)
    mats = {}
    valid = np.ones(len(frame), bool)
    for name, file in (("CP", CP), ("OP", OP)):
        mats[name], valid_here = read_matrix(data / "rx" / file, frame.index, 24)
        valid &= valid_here
    ctrl = valid & (frame.well_type_label == "Intron controls").to_numpy()
    take = valid & (frame.well_type_label == "Query guides").to_numpy()
    frame = frame.iloc[take]
    require((len(frame), ctrl.sum()) == (76566, 4682), "Profile coverage changed")
    labels, guide = np.unique(frame.treatment, return_inverse=True)
    genes = frame.drop_duplicates("treatment").set_index("treatment").gene.loc[labels].to_numpy()
    ex = pd.factorize(frame.experiment_name)[0]
    addr = pd.factorize(frame.address)[0]
    q = anchors(frame.index, ex, guide)
    require(len(q) == 8858, "Anchor count changed")
    values = {}
    report = {
        "keys": hashlib.sha256("\n".join(frame.index).encode()).hexdigest(),
        "anchors": len(q),
        "dtype": dtype,
        "block_size": 64,
        "environment": environment(threads),
    }
    counts = None
    for name in list(mats):
        a = mats.pop(name)
        ctrl_values = a[ctrl].astype(float)
        sd = ctrl_values.std(0)
        keep = sd > 1e-8
        z = (a[take][:, keep] - ctrl_values.mean(0)[keep]) / sd[keep]
        x = normalize(z.astype(dtype))
        del a, ctrl_values, z
        exact, cross, current = score(x, q, ex, addr, guide, genes)
        del x
        if counts is None:
            counts = current
        np.testing.assert_array_equal(counts, current)
        for key, scores in [(name, exact), (name + "_cross", cross)]:
            n = int(np.isfinite(scores).sum())
            require(n == 8768, f"Eligibility changed for {key}")
            report[key] = {"n": n, "mean": float(np.nanmean(scores))}
            values[key] = scores
        print("Completed", name, flush=True)
    pd.DataFrame({"i": q, "experiment": ex[q], "guide": guide[q], "candidates": counts}).to_csv(
        out / "anchors.csv", index=False
    )
    pd.DataFrame(values).to_csv(out / "rx_check.csv", index=False)
    report.update(
        wall_s=time.monotonic() - start,
        peak_rss_bytes=max_rss_bytes(),
        anchors_sha256=digest(out / "anchors.csv"),
        ap_sha256=digest(out / "rx_check.csv"),
    )
    write_json(out / "rx_report.json", report)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--threads", required=True, type=int, choices=(1, 2))
    parser.add_argument("--dtype", required=True, choices=("float32", "float64"))
    opts = parser.parse_args()
    try:
        local_data_root = private_path(opts.data_root)
        local_out = private_path(opts.out)
    except (ValueError, OSError) as error:
        parser.error(str(error))
    run(local_data_root, local_out, opts.dtype, opts.threads)


if __name__ == "__main__":
    main()
