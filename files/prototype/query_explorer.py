"""Interactive query explorer for a Perturb-LM search index (Streamlit prototype).

  pip install -e ".[prototype]"
  python scripts/run_demo_pipeline.py            # builds outputs/demo_search_index (synthetic)
  streamlit run prototype/query_explorer.py

Type a description (for example "DEMO012 crispr" in the demo, or a gene and
perturbation type on real data). The query passes the same identifier audit as
the benchmark; leaky queries are refused with the reason. Results show ranked
treatments, each treatment's morphology fingerprint by compartment and feature
type, and its nearest morphology neighbours. A side panel summarizes the latest
validation run so users see how much to trust the ranking.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from serve_search import load_engine  # noqa: E402

from perturb_lm.search.engine import QueryRejected  # noqa: E402

st.set_page_config(page_title="Perturb-LM query explorer", layout="wide")


@st.cache_resource
def get_engine(index_dir: str, encoder: str):
    return load_engine(Path(index_dir), encoder, Path("outputs/search_logs/explorer.jsonl"))


def run_summary(run_dir: Path) -> pd.DataFrame | None:
    path = run_dir / "matrix_aggregated_summary.csv"
    if not path.exists():
        return None
    table = pd.read_csv(path)
    table = table[
        (table["comparison"] == "point_estimate")
        & (table["metric"].isin(["average_precision", "ndcg_at_10"]))
        & (table["bootstrap_unit"] == "query")
    ]
    pivot = table.pivot_table(index=["split", "mode"], columns="metric", values="mean_estimate")
    return pivot.round(3).reset_index()


with st.sidebar:
    st.header("Index")
    index_dir = st.text_input("Index directory", "outputs/demo_search_index")
    encoder_name = st.selectbox("Encoder", ["demo", "biomedbert", "medcpt", "biolord"], index=0)
    run_dir = st.text_input("Validation run (optional)", "outputs/demo_pipeline")
    st.caption("The encoder must match the one used to build the index.")

if not (Path(index_dir) / "index.json").exists():
    st.error(f"No index at {index_dir}. Build one with `python scripts/run_demo_pipeline.py`.")
    st.stop()

engine = get_engine(index_dir, encoder_name)
meta = engine.meta
st.title("Perturb-LM query explorer")
if meta.get("label"):
    st.warning(
        f"{meta['label']}: this index is built from synthetic data. Rankings are illustrative only."
    )
st.caption(
    f"{meta['n_treatments']} treatments · {meta['n_profiles']} profiles · "
    f"{meta['n_features']} features · "
    f"bridge: Bayesian NIW projection (lambda = {meta['bridge']['selected_lambda']:.3g}) · "
    f"index built {meta['created_utc']}"
)

left, right = st.columns([3, 2])
with left:
    query = st.text_input("Describe the perturbation", "DEMO012 crispr")
    c1, c2 = st.columns(2)
    mode = c1.radio(
        "Ranking",
        ["morphology", "lexical"],
        horizontal=True,
        help="morphology: text -> predicted cell morphology -> nearest treatments. "
        "lexical: TF-IDF on permitted metadata (the benchmark's reference, not a cell model).",
    )
    top_k = c2.slider("Results", 5, 50, 15)
    try:
        results = engine.search(query, top_k=top_k, mode=mode)
    except QueryRejected as error:
        st.error(f"Query refused by the leakage audit: {error}")
        st.stop()
    table = pd.DataFrame([r.as_dict() for r in results])
    st.dataframe(
        table,
        hide_index=True,
        use_container_width=True,
        column_config={
            "score": st.column_config.ProgressColumn(
                "score", min_value=-1.0, max_value=1.0, format="%.3f"
            ),
        },
    )
    chosen = st.selectbox("Inspect a treatment", table["treatment"].tolist())

with right:
    st.subheader(f"Morphology fingerprint: {chosen}")
    fingerprint = engine.fingerprint(chosen).rename("mean z-score").to_frame()
    st.bar_chart(fingerprint, horizontal=True, height=360)
    st.caption("Mean standardized feature value by compartment and feature type.")
    st.subheader("Nearest treatments by morphology")
    neighbours = pd.DataFrame([n.as_dict() for n in engine.neighbors(chosen, top_k=8)])
    st.dataframe(
        neighbours[["treatment", "gene", "pert_type", "score"]],
        hide_index=True,
        use_container_width=True,
    )

st.divider()
st.subheader("How much to trust this ranking")
summary = run_summary(Path(run_dir)) if run_dir else None
if summary is None:
    st.info("Point the sidebar at a validation run to show benchmark results here.")
else:
    st.caption(
        "Mean over seeds from the validation run (exact mAP and graded nDCG@10). "
        "Compare 'Bayesian NIW' (the bridge used here) with the references."
    )
    st.dataframe(summary, hide_index=True, use_container_width=True)
    report = Path(run_dir) / "validation_report.html"
    if report.exists():
        st.download_button(
            "Download validation report (HTML)",
            report.read_bytes(),
            file_name="validation_report.html",
            mime="text/html",
        )

with st.expander("Index provenance"):
    st.code(json.dumps({k: v for k, v in meta.items() if k != "bridge"}, indent=2, default=str))
