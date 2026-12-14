#!/usr/bin/env python3
"""Run the full pipeline on SYNTHETIC CPJUMP1-shaped data: matrix -> tracking -> report -> plots.

Used for CI smoke tests, for previewing the validation report and figures, and
for the Streamlit explorer's demo index. Nothing here is a scientific result.

  python scripts/run_demo_pipeline.py --out outputs/demo_pipeline --plots-dir plots
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from perturb_lm.demo import DemoTextEncoder, make_demo_profiles, make_demo_world  # noqa: E402
from perturb_lm.modeling.phase3c_matrix import MatrixConfig, run_matrix  # noqa: E402
from perturb_lm.search.index import build_search_index  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--config", type=Path, default=ROOT / "configs/extensions/demo_synthetic.json"
    )
    parser.add_argument("--out", type=Path, default=Path("outputs/demo_pipeline"))
    parser.add_argument(
        "--plots-dir", type=Path, default=None, help="Also copy the figure catalog here."
    )
    parser.add_argument("--index-dir", type=Path, default=Path("outputs/demo_search_index"))
    parser.add_argument("--seed", type=int, default=0)
    args = parser.parse_args()

    world = make_demo_world(seed=args.seed)
    profiles, features = make_demo_profiles(world, seed=args.seed)
    encoder = DemoTextEncoder(world)
    config = MatrixConfig.from_file(args.config)

    # Gene-level text and morphology vectors for the similarity figure.
    gene_text = {
        g: encoder.encode([f"{g} crispr"])[0][: world.text_map.shape[1]] for g in world.genes
    }
    standardized = (profiles[features] - profiles[features].mean()) / profiles[features].std()
    gene_morph = {
        g: v.to_numpy()
        for g, v in standardized.groupby(profiles["Metadata_gene"]).mean().iterrows()
    }

    run_matrix(
        config,
        profiles,
        out_dir=args.out,
        embedding_cache_dir=args.out / "embedding_cache",
        feature_columns=features,
        encoder_factory=lambda spec, seed: (
            encoder,
            {"model_name": "demo_text_encoder", "seed": args.seed},
        ),
        report_kwargs={"gene_text": gene_text, "gene_morph": gene_morph},
    )
    build_search_index(
        profiles,
        encoder=encoder,
        out_dir=args.index_dir,
        feature_columns=features,
        encoder_identity={"model_name": "demo_text_encoder", "seed": args.seed},
        label="SYNTHETIC DEMO",
    )
    if args.plots_dir:
        target = args.plots_dir
        for figure in (args.out / "plots").rglob("*"):
            if figure.is_file():
                destination = target / figure.relative_to(args.out / "plots")
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(figure, destination)
    print(f"Report: {args.out / 'validation_report.html'}")
    print(f"Search index: {args.index_dir}")


if __name__ == "__main__":
    main()
