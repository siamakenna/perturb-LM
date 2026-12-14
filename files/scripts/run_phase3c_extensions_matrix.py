#!/usr/bin/env python3
"""Preflight and run the strict-extensions matrix (encoders x splits x seeds).

Examples:
  python scripts/run_phase3c_extensions_matrix.py preflight \\
      --config configs/extensions/strict_extensions_v1.json --out "$PLM_RESULTS/extensions_v1"
  python scripts/run_phase3c_extensions_matrix.py run \\
      --config configs/extensions/strict_extensions_v1.json --out "$PLM_RESULTS/extensions_v1"
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from perturb_lm.fastpath import native  # noqa: E402
from perturb_lm.modeling.phase3c_matrix import (  # noqa: E402
    MatrixConfig,
    default_data_root,
    load_strict_profiles,
    python_version_ok,
    run_matrix,
)
from perturb_lm.modeling.preprocessing import _validate_ignored_output_path  # noqa: E402


def preflight(args) -> int:
    """Check everything a real run needs; print PASS/WARN/FAIL lines."""

    failures = 0

    def report(status: str, message: str) -> None:
        nonlocal failures
        failures += status == "FAIL"
        print(f"[{status}] {message}")

    config = MatrixConfig.from_file(args.config)
    report("PASS", f"config {args.config} ({len(config.cells())} cells)")
    report(
        "PASS" if python_version_ok() else "WARN",
        f"Python {sys.version.split()[0]} (project supports 3.10-3.12)",
    )
    needs_torch = any(e["name"] != "fake" for e in config.encoders)
    for module in [
        "numpy",
        "pandas",
        "sklearn",
        *(["torch", "transformers"] if needs_torch else []),
    ]:
        found = importlib.util.find_spec(module) is not None
        report("PASS" if found else "FAIL", f"import {module}")
    if needs_torch and importlib.util.find_spec("torch") is not None:
        import torch

        gpu = torch.cuda.is_available()
        report("PASS" if gpu else "WARN", f"CUDA available: {gpu} (CPU encoding works but is slow)")
    report(
        "PASS" if native.available() else "WARN",
        "C++ kernels " + ("loaded" if native.available() else f"not built: {native.load_error()}"),
    )
    for key in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE"):
        report("PASS" if os.environ.get(key) == "1" else "WARN", f"{key}=1 (offline model loading)")
    for encoder in config.encoders:
        if encoder.get("model_path"):
            exists = Path(encoder["model_path"]).exists()
            report(
                "PASS" if exists else "FAIL", f"{encoder['name']} snapshot {encoder['model_path']}"
            )
    try:
        _validate_ignored_output_path(Path(args.out))
        report("PASS", f"output path {args.out}")
    except ValueError as error:
        report("FAIL", f"output path {args.out}: {error}")
    try:
        profiles, population, warnings = load_strict_profiles(args.data_root)
        report("PASS", f"CPJUMP1 QC population: {population}")
        for column in ("treatment", "plate", "well", "Metadata_gene"):
            report("PASS" if column in profiles else "FAIL", f"column {column}")
        for warning in warnings:
            report("WARN", warning)
    except (OSError, ValueError) as error:
        report("FAIL", f"data at {args.data_root}: {error}")
    print(f"Preflight finished with {failures} failure(s).")
    return 1 if failures else 0


def run(args) -> int:
    config = MatrixConfig.from_file(args.config)
    profiles, population, warnings = load_strict_profiles(args.data_root)
    for warning in warnings:
        print(f"[data] {warning}")
    print(f"[data] {population}")
    cache = Path(args.embedding_cache or Path(args.out) / "embedding_cache")
    result = run_matrix(
        config,
        profiles,
        out_dir=args.out,
        embedding_cache_dir=cache,
        batch_size=args.batch_size,
        device=args.device,
        resume=not args.no_resume,
    )
    (Path(args.out) / "population.json").write_text(json.dumps(population, indent=2) + "\n")
    print(f"Aggregated {len(result['aggregated'])} rows -> {args.out}/matrix_report.md")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("command", choices=["preflight", "run"])
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--data-root", type=Path, default=default_data_root())
    parser.add_argument("--out", type=Path, default=Path("outputs/phase3c/extensions_matrix"))
    parser.add_argument("--embedding-cache", type=Path, default=None)
    parser.add_argument("--batch-size", type=int, default=16)
    parser.add_argument("--device", default="auto")
    parser.add_argument("--no-resume", action="store_true")
    args = parser.parse_args()
    sys.exit(preflight(args) if args.command == "preflight" else run(args))


if __name__ == "__main__":
    main()
