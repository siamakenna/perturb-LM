#!/usr/bin/env python3
"""Run the strict Phase 3C comparison with the December 2026 extension modes.

The frozen ``scripts/run_phase3c_alignment.py`` is unchanged. This script loads
and validates the same CPJUMP1 QC population, then calls
``run_phase3c_extended_alignment``.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from perturb_lm.data.jump import (  # noqa: E402
    EXPECTED_BATCH,
    add_jump_profile_ids,
    detect_jump_profile_schema,
    load_jump_profile_tables,
)
from perturb_lm.modeling.phase3c import validate_phase3c_qc_population  # noqa: E402
from perturb_lm.modeling.phase3c_extensions import (  # noqa: E402
    DEFAULT_BOOTSTRAP_SAMPLES,
    EXTENDED_METHODS,
    EXTENDED_SPLIT_TYPES,
    run_phase3c_extended_alignment,
    write_phase3c_extended_summary,
)
from perturb_lm.modeling.preprocessing import _validate_ignored_output_path  # noqa: E402
from scripts.run_phase3c_alignment import _build_run_manifest_payload  # noqa: E402


def _build_encoder(args):
    """Same encoder choices as the frozen runner."""

    if args.encoder == "fake":
        from perturb_lm.modeling.text_encoder import DeterministicFakeTextEncoder

        return (
            DeterministicFakeTextEncoder(seed=args.seed, embedding_dimension_value=16),
            {"model_name": "deterministic_fake_text_encoder"},
        )
    if args.encoder == "biomedbert":
        from perturb_lm.modeling.text_encoder import BIOMEDBERT_SPEC, FrozenBiomedicalTextEncoder

        return (
            FrozenBiomedicalTextEncoder(
                batch_size=args.batch_size, device=args.device, cache_dir=args.cache_dir
            ),
            BIOMEDBERT_SPEC.__dict__,
        )
    if args.model_path is None:
        raise ValueError(f"--model-path is required for the frozen {args.encoder} comparator.")
    from perturb_lm.modeling.comparator_text_encoder import (
        BIOLORD_SPEC,
        MEDCPT_SPEC,
        BioLORDTextEncoder,
        MedCPTTextEncoder,
    )

    if args.encoder == "medcpt":
        encoder = MedCPTTextEncoder(args.model_path, batch_size=args.batch_size, device=args.device)
        return encoder, MEDCPT_SPEC.__dict__
    encoder = BioLORDTextEncoder(args.model_path, batch_size=args.batch_size, device=args.device)
    return encoder, BIOLORD_SPEC.__dict__


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.ArgumentDefaultsHelpFormatter
    )
    parser.add_argument(
        "--data-root", type=Path, default=Path("data/raw/jump_pilot/profiles") / EXPECTED_BATCH
    )
    parser.add_argument("--profile-file", type=Path, action="append", default=None)
    parser.add_argument("--out", type=Path, default=Path("outputs/phase3c/extensions"))
    parser.add_argument("--label-column", default=None)
    parser.add_argument("--split", choices=list(EXTENDED_SPLIT_TYPES), default="held_out_plate")
    parser.add_argument(
        "--retrieval-filter",
        choices=["none", "exclude_same_plate", "exclude_same_well", "exclude_same_plate_and_well"],
        default="none",
    )
    parser.add_argument(
        "--encoder", choices=["fake", "biomedbert", "medcpt", "biolord"], default="fake"
    )
    parser.add_argument(
        "--methods",
        nargs="+",
        choices=list(EXTENDED_METHODS),
        default=None,
        help="Subset of modes to score; identifier-stripped TF-IDF is always included.",
    )
    parser.add_argument("--gene-column", default="Metadata_gene")
    parser.add_argument("--pls-components", type=int, default=16)
    parser.add_argument("--cca-components", type=int, default=8)
    parser.add_argument("--contrastive-epochs", type=int, default=100)
    parser.add_argument("--contrastive-hidden-dim", type=int, default=32)
    parser.add_argument("--contrastive-learning-rate", type=float, default=0.01)
    parser.add_argument("--contrastive-temperature", type=float, default=0.1)
    parser.add_argument("--niw-hyperprior", choices=["flat", "gamma"], default="flat")
    parser.add_argument("--gbm-components", type=int, default=32)
    parser.add_argument("--gbm-max-iter", type=int, default=200)
    parser.add_argument("--gbm-learning-rate", type=float, default=0.05)
    parser.add_argument("--gbm-max-leaf-nodes", type=int, default=15)
    parser.add_argument("--gbm-l2-regularization", type=float, default=1.0)
    parser.add_argument(
        "--scoring-backend", choices=["auto", "cpp", "numpy", "frozen"], default="auto"
    )
    parser.add_argument("--bootstrap-backend", choices=["auto", "cpp", "numpy"], default="auto")
    parser.add_argument(
        "--bootstrap-unit", choices=["query", "treatment_cluster"], default="query"
    )
    parser.add_argument("--threads", type=int, default=None)
    parser.add_argument(
        "--tune",
        action="store_true",
        help="Nested grouped K-fold tuning inside the training partition.",
    )
    parser.add_argument("--tuning-folds", type=int, default=3)
    parser.add_argument(
        "--gene-gain",
        type=float,
        default=0.5,
        help="Graded relevance of another treatment of the same gene (target = 1).",
    )
    parser.add_argument("--ndcg-k", type=int, default=10)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--bootstrap-samples", type=int, default=DEFAULT_BOOTSTRAP_SAMPLES)
    parser.add_argument("--batch-size", type=int, default=16)
    parser.add_argument("--device", default="auto")
    parser.add_argument("--cache-dir", type=Path, default=None)
    parser.add_argument("--model-path", type=Path, default=None)
    parser.add_argument("--max-rows", type=int, default=None)
    args = parser.parse_args()

    _validate_ignored_output_path(args.out)
    profiles, loaded_paths, warnings = load_jump_profile_tables(
        args.data_root, profile_files=args.profile_file, max_rows=args.max_rows
    )
    input_population = validate_phase3c_qc_population(profiles, loaded_paths)
    schema = detect_jump_profile_schema(profiles)
    indexed = add_jump_profile_ids(profiles, schema)
    label_column = args.label_column or (
        schema["likely_perturbation_treatment_columns"][0]
        if schema["likely_perturbation_treatment_columns"]
        else None
    )
    if not label_column:
        raise ValueError("No treatment label column was detected.")
    rename_map = {
        label_column: "treatment",
        schema["likely_plate_column"]: "plate",
        schema["likely_well_column"]: "well",
        schema["likely_batch_column"]: "batch",
    }
    normalized = indexed.rename(
        columns={source: target for source, target in rename_map.items() if source}
    )
    if "batch" not in normalized.columns:
        normalized["batch"] = "unavailable"
    encoder, encoder_payload = _build_encoder(args)
    result = run_phase3c_extended_alignment(
        normalized,
        encoder=encoder,
        split_type=args.split,
        retrieval_filter=args.retrieval_filter,
        seed=args.seed,
        bootstrap_samples=args.bootstrap_samples,
        methods=args.methods,
        gene_column=args.gene_column,
        pls_components=args.pls_components,
        cca_components=args.cca_components,
        contrastive_epochs=args.contrastive_epochs,
        contrastive_hidden_dim=args.contrastive_hidden_dim,
        contrastive_learning_rate=args.contrastive_learning_rate,
        contrastive_temperature=args.contrastive_temperature,
        niw_hyperprior=args.niw_hyperprior,
        gbm_components=args.gbm_components,
        gbm_max_iter=args.gbm_max_iter,
        gbm_learning_rate=args.gbm_learning_rate,
        gbm_max_leaf_nodes=args.gbm_max_leaf_nodes,
        gbm_l2_regularization=args.gbm_l2_regularization,
        scoring_backend=args.scoring_backend,
        bootstrap_backend=args.bootstrap_backend,
        bootstrap_unit=args.bootstrap_unit,
        n_threads=args.threads,
        tune=args.tune,
        tuning_folds=args.tuning_folds,
        gene_gain=args.gene_gain,
        ndcg_k=args.ndcg_k,
    )
    result["warnings"] = [*warnings, *result.get("warnings", [])]
    write_phase3c_extended_summary(result, args.out)
    payload = _build_run_manifest_payload(result, encoder_payload, input_population)
    payload["extension_manifest_path"] = "phase3c_extensions_manifest.json"
    (args.out / "phase3c_run_manifest_public_safe.json").write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n"
    )
    print(result["summary"].to_string(index=False))
    print(f"Wrote aggregate Phase 3C extension outputs to {args.out}")


if __name__ == "__main__":
    main()
