"""Compare whole-array fingerprints without moving scores or record identifiers."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
from compare import ENDPOINTS, METHODS, SETTINGS, check_language, load_precision
from rx_common import require

from perturb_lm.engineering.replay_paths import private_path

FORMAT = "perturblm-replay-f64le-v1"


def fingerprint(*arrays):
    """Frame each shape and missingness mask, then hash little-endian C-order values."""
    h = hashlib.sha256(FORMAT.encode("ascii"))
    for values in arrays:
        values = np.asarray(values)
        require(values.dtype.kind in "fiu" and values.itemsize <= 8, "Unexpected numeric type")
        if values.dtype.kind in "iu" and values.size:
            require(
                int(values.min()) >= -(2**53) and int(values.max()) <= 2**53,
                "Integer outside the exact binary64 range",
            )
        values = np.asarray(values, dtype="<f8", order="C")
        require(not np.isinf(values).any(), "Infinite value")
        valid = ~np.isnan(values)
        h.update(np.asarray([values.ndim, *values.shape], dtype="<u8").tobytes())
        h.update(valid.astype("u1").tobytes())
        h.update(values[valid].astype("<f8").tobytes())
    return h.hexdigest()


def collect(language, endpoints):
    """Return digests of complete panels, never per-record fingerprints."""
    ap = pd.read_csv(language / "ap.csv", float_precision="round_trip")
    require(len(ap) == 636 and np.isfinite(ap.AP).all(), "Unexpected AP panel")
    result = {"pilot_AP": fingerprint(ap.AP)}
    with np.load(language / "scores.npz", allow_pickle=False) as z:
        require(z["null"].shape == (999,), "Unexpected null panel")
        result["reassignment_means"] = fingerprint(z["null"])
        matrices = [z[f"{i}{name}"] for i in range(5) for name in METHODS]
        result["pilot_scores"] = fingerprint(*matrices)
        result["pilot_ranks"] = fingerprint(
            *(np.argsort(-m, axis=1, kind="stable") for m in matrices)
        )
    for key in SETTINGS:
        frame = endpoints[key]
        require(tuple(frame.columns) == ENDPOINTS and len(frame) == 8858, "Unexpected endpoints")
        result[key] = fingerprint(frame.to_numpy())
    return {"format": FORMAT, "panels": result}


def differences(actual, reference):
    require(reference["format"] == actual["format"] == FORMAT, "Incompatible reference version")
    left, right = actual["panels"], reference["panels"]
    require(set(left) == set(right), "Reference panel list differs")
    return sorted(key for key in left if left[key] != right[key])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True)
    parser.add_argument("--reference", type=Path)
    args = parser.parse_args()
    try:
        local_root = private_path(args.root)
    except (ValueError, OSError) as error:
        parser.error(str(error))
    check_language(local_root / "language")
    frames = {k: load_precision(local_root / k, k)[1] for k in SETTINGS}
    actual = collect(local_root / "language", frames)
    if args.reference is None:
        print(json.dumps(actual, indent=2))
        return
    diff = differences(actual, json.loads(args.reference.read_text()))
    for key in sorted(actual["panels"]):
        print(key, "DIFFERS" if key in diff else "EXACT")
    if diff:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
