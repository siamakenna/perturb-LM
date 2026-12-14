#!/usr/bin/env python3
"""Serve a search index over HTTP (needs the ``serve`` extra).

  python scripts/serve_search.py --index outputs/demo_search_index            # demo encoder
  PERTURB_LM_ENCODER=biomedbert python scripts/serve_search.py --index /path/to/index

The encoder must be the one the index was built with; the engine checks the
recorded identity and refuses to start otherwise.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from perturb_lm.search.engine import SearchEngine  # noqa: E402


def load_engine(index_dir: Path, encoder_name: str, log_path: Path | None) -> SearchEngine:
    meta = json.loads((index_dir / "index.json").read_text())
    identity = meta["encoder_identity"]
    if encoder_name == "demo":
        from perturb_lm.demo import DemoTextEncoder, make_demo_world

        encoder = DemoTextEncoder(make_demo_world(seed=int(identity.get("seed", 0))))
    else:
        from perturb_lm.modeling.phase3c_matrix import build_encoder

        spec = {"name": encoder_name, "model_path": os.environ.get("PERTURB_LM_MODEL_PATH")}
        encoder, built_identity = build_encoder(spec, seed=0)
        if built_identity != identity:
            raise SystemExit("Encoder identity differs from the index; rebuild the index.")
    return SearchEngine(index_dir, encoder, identity, log_path=log_path)


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--index",
        type=Path,
        default=Path(os.environ.get("PERTURB_LM_INDEX", "outputs/demo_search_index")),
    )
    parser.add_argument("--encoder", default=os.environ.get("PERTURB_LM_ENCODER", "demo"))
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--log", type=Path, default=Path("outputs/search_logs/queries.jsonl"))
    args = parser.parse_args()

    import uvicorn

    from perturb_lm.search.api import create_app

    engine = load_engine(args.index, args.encoder, args.log)
    uvicorn.run(create_app(engine), host=args.host, port=args.port)


if __name__ == "__main__":
    main()
