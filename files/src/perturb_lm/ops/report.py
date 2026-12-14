"""Validation report: the last stage of every run matrix.

Produces ``validation_report.html`` (self-contained: figures embedded, no
external files) in the run directory, plus the figure catalog under ``plots/``.
The report follows model-risk-management practice: scope, provenance (code,
environment, data, models), results with uncertainty, comparisons with
multiplicity control, model selection, warnings, limitations, a pre-reporting
checklist, and a sign-off block. Print it to PDF from any browser.
"""

from __future__ import annotations

import base64
import datetime as dt
import html
import json
from pathlib import Path
from typing import Any

import pandas as pd

HEADLINE = ("average_precision", "hit_at_10", "ndcg_at_10", "gene_hit_at_10")
CHECKLIST = (
    "Historical modes reproduce the published held-out-plate numbers "
    "(TF-IDF 0.157407; projected BiomedBERT 0.033156; 180 of 1,079 evaluable).",
    "No cell is unavailable except centroid modes under held-out-gene (by design).",
    "The Bayesian lambda is not on the edge of its grid.",
    "CCA convergence warnings are noted next to CCA results.",
    "Tuning selections are not on the edge of their grids.",
    "Results are worded with coverage and the Rubin-combined interval, per the uncertainty section.",
    "Data manifest verifies against the archived input files.",
)

STYLE = """
body{font-family:-apple-system,Segoe UI,Helvetica,Arial,sans-serif;color:#191919;background:#fff;
max-width:1100px;margin:24px auto;padding:0 16px;line-height:1.45}
h1{font-size:26px;margin-bottom:4px}h2{font-size:19px;border-bottom:1px solid #e7e7e7;padding-bottom:4px;
margin-top:32px}h3{font-size:15px}.muted{color:#666}.banner{padding:10px 14px;border-radius:6px;
margin:12px 0;font-weight:600}.synthetic{background:#fdecec;color:#a02525}.real{background:#e8f3ff;color:#0e3d7e}
table{border-collapse:collapse;width:100%;font-size:12.5px;margin:8px 0 16px}th,td{border-bottom:1px solid #e7e7e7;
padding:5px 6px;text-align:left;vertical-align:top}th{background:#f9f9f9}td.num{text-align:right;
font-variant-numeric:tabular-nums}code{background:#f4f4f4;padding:1px 4px;border-radius:3px;font-size:12px}
figure{margin:18px 0}figure img{max-width:100%;border:1px solid #e7e7e7}figcaption{font-size:12px;color:#666}
.sign td{height:34px}@media print{h2{page-break-after:avoid}figure{page-break-inside:avoid}}
"""


def run_report_stage(
    run_dir: Path | str,
    *,
    config: Any | None = None,
    watermark: str | None = None,
    gene_text=None,
    gene_morph=None,
    log=print,
) -> Path:
    """Build plots, then the HTML report, for a finished run-matrix directory."""

    run_dir = Path(run_dir)
    plots: dict[str, list[str]] = {}
    try:
        from perturb_lm.viz.plots import write_all_plots

        plots = write_all_plots(
            run_dir,
            run_dir / "plots",
            gene_text=gene_text,
            gene_morph=gene_morph,
            watermark=watermark,
        )
    except ImportError as error:  # matplotlib not installed
        log(f"[report] plots skipped: {error}")
    path = run_dir / "validation_report.html"
    path.write_text(render_validation_report(run_dir, plots=plots, watermark=watermark))
    return path


def render_validation_report(
    run_dir: Path | str, *, plots: dict[str, list[str]] | None = None, watermark: str | None = None
) -> str:
    run_dir = Path(run_dir)
    aggregated = pd.read_csv(run_dir / "matrix_aggregated_summary.csv")
    config = _read_json(run_dir / "matrix_config.json")
    environment = _read_json(run_dir / "environment.json")
    data_manifest = _read_json(run_dir / "data_manifest.json")
    model_manifests = _read_json(run_dir / "model_manifests.json")
    warnings, tuning = _collect_cells(run_dir)
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    banner = (
        f'<div class="banner synthetic">{html.escape(watermark)}: these numbers are not scientific results.</div>'
        if watermark
        else '<div class="banner real">Run on the configured input population. '
        "Complete the checklist and sign-off before citing any number.</div>"
    )
    parts = [
        "<!doctype html><html><head><meta charset='utf-8'>",
        "<meta name='viewport' content='width=device-width,initial-scale=1'>",
        f"<title>Perturb-LM validation report</title><style>{STYLE}</style></head><body>",
        "<h1>Perturb-LM strict-extensions validation report</h1>",
        f"<div class='muted'>Generated {now} from <code>{html.escape(str(run_dir))}</code></div>",
        banner,
        "<h2>1. Scope</h2>",
        _scope(config),
        "<h2>2. Provenance</h2>",
        _provenance(environment, data_manifest, model_manifests),
        "<h2>3. Results with uncertainty</h2>",
        "<p class='muted'>Point estimates are means over seeds; intervals are Rubin-combined 95% "
        "(within-seed bootstrap variance plus between-seed variance). Coverage is the share of "
        "queries with at least one relevant candidate.</p>",
        _results(aggregated),
        "<h2>4. Comparisons against references</h2>",
        "<p class='muted'>Paired per-query differences. Holm adjustment within each "
        "(reference, metric) family; the last column counts seeds with Holm p &lt; 0.05.</p>",
        _comparisons(aggregated),
        "<h2>5. Model selection</h2>",
        _tuning(tuning),
        "<h2>6. Warnings raised during the run</h2>",
        _warnings(warnings),
        "<h2>7. Figures</h2>",
        _figures(plots or {}),
        "<h2>8. Limitations</h2>",
        "<ul><li>Results are conditional on the CPJUMP1 batch, frozen encoder revisions, "
        "preprocessing, the M0_GENE_AWARE_V1 query template, and the evaluable query subset.</li>"
        "<li>They do not cover other cell lines, laboratories, batches, or query wording.</li>"
        "<li>Under held-out plates the query texts are seen in training; only held-out-gene "
        "tests generalization to new genes.</li>"
        "<li>Identifier-stripped TF-IDF reads candidate metadata, not morphology: it is a "
        "label-access reference, not a competitor.</li></ul>",
        "<h2>9. Pre-reporting checklist</h2>",
        "<table>"
        + "".join(f"<tr><td>&#9744;</td><td>{html.escape(c)}</td></tr>" for c in CHECKLIST)
        + "</table>",
        "<h2>10. Sign-off</h2>",
        "<table class='sign'><tr><th>Role</th><th>Name</th><th>Date</th><th>Decision / notes</th></tr>"
        + "".join(
            f"<tr><td>{r}</td><td></td><td></td><td></td></tr>"
            for r in ("Prepared by", "Independent reviewer", "Approved by")
        )
        + "</table>",
        "</body></html>",
    ]
    return "\n".join(parts)


def _scope(config: dict[str, Any]) -> str:
    if not config:
        return "<p>No configuration recorded.</p>"
    encoders = ", ".join(e.get("name", "?") for e in config.get("encoders", []))
    rows = [
        ("Encoders", encoders),
        ("Splits", ", ".join(config.get("splits", []))),
        ("Seeds", ", ".join(map(str, config.get("seeds", [])))),
        ("Retrieval filter", config.get("retrieval_filter")),
        (
            "Bootstrap",
            f"{int(config.get('bootstrap_samples', 0)):,} draws; units: {', '.join(config.get('bootstrap_units', []))}",
        ),
        (
            "Tuning",
            f"{'on' if config.get('tune') else 'off'} ({config.get('tuning_folds')} inner folds, grouped like the outer split)",
        ),
        ("Graded relevance", f"target 1, same gene {config.get('gene_gain')}"),
    ]
    return _kv(rows)


def _provenance(environment, data_manifest, model_manifests) -> str:
    packages = environment.get("packages", {}) if environment else {}
    rows = [
        ("Git commit", f"{environment.get('git_commit')} (dirty: {environment.get('git_dirty')})"),
        ("Python / platform", f"{environment.get('python')} / {environment.get('platform')}"),
        ("Packages", ", ".join(f"{k} {v}" for k, v in packages.items() if v)),
        (
            "Lockfiles (sha256)",
            "<br>".join(
                f"{k}: <code>{v[:16]}…</code>" for k, v in environment.get("lockfiles", {}).items()
            )
            or "none found",
        ),
        (
            "Native library",
            "<br>".join(
                f"{k}: <code>{v[:16]}…</code>"
                for k, v in environment.get("native_libraries", {}).items()
            )
            or "not built (NumPy backend)",
        ),
        (
            "Data manifest",
            f"{data_manifest.get('file_count')} files, {data_manifest.get('total_bytes', 0):,} bytes, aggregate <code>{str(data_manifest.get('aggregate_sha256'))[:16]}…</code>"
            if data_manifest
            else "not recorded",
        ),
        (
            "Model snapshots",
            "<br>".join(
                f"{k}: {v.get('file_count')} files, <code>{str(v.get('aggregate_sha256'))[:16]}…</code>"
                for k, v in (model_manifests or {}).items()
            )
            or "none (fake or hub-pinned encoders)",
        ),
    ]
    return _kv(rows, escape=False)


def _results(aggregated: pd.DataFrame) -> str:
    point = aggregated[aggregated["comparison"] == "point_estimate"]
    out = []
    for (encoder, split, unit), group in point.groupby(
        ["encoder", "split", "bootstrap_unit"], sort=False
    ):
        out.append(
            f"<h3>{html.escape(encoder)} · {html.escape(split)} · bootstrap unit: {html.escape(unit)}</h3>"
        )
        header = (
            "<tr><th>Mode</th>"
            + "".join(f"<th>{m}</th>" for m in HEADLINE)
            + "<th>Coverage (exact / graded)</th></tr>"
        )
        rows = []
        for mode, sub in group.groupby("mode", sort=False):
            cells = []
            for metric in HEADLINE:
                match = sub[sub["metric"] == metric]
                if match.empty:
                    cells.append("<td></td>")
                    continue
                r = match.iloc[0]
                cells.append(
                    f"<td class='num'>{r.mean_estimate:.4f}<br><span class='muted'>[{r.combined_ci95_low:.4f}, {r.combined_ci95_high:.4f}]</span></td>"
                )
            r0 = sub.iloc[0]
            cells.append(
                f"<td class='num'>{r0.mean_query_coverage:.3f} / {r0.mean_graded_query_coverage:.3f}</td>"
            )
            rows.append(f"<tr><td>{html.escape(mode)}</td>{''.join(cells)}</tr>")
        out.append("<table>" + header + "".join(rows) + "</table>")
    return "".join(out) or "<p>No results.</p>"


def _comparisons(aggregated: pd.DataFrame) -> str:
    rows = aggregated[
        (aggregated["comparison"] != "point_estimate")
        & (aggregated["metric"].isin(["average_precision", "ndcg_at_10"]))
    ]
    if rows.empty:
        return "<p>No paired comparisons.</p>"
    body = []
    for _, r in rows.iterrows():
        holm = r.get("seeds_with_holm_p_below_0_05")
        holm_text = "" if pd.isna(holm) else f"{int(holm)} / {int(r.n_seeds)}"
        body.append(
            f"<tr><td>{html.escape(r.encoder)}</td><td>{html.escape(r.split)}</td><td>{html.escape(r.bootstrap_unit)}</td>"
            f"<td>{html.escape(r.comparison.replace('paired_difference_vs_', ''))}</td><td>{html.escape(r['mode'])}</td>"
            f"<td>{r.metric}</td><td class='num'>{r.mean_estimate:+.4f}</td>"
            f"<td class='num'>[{r.combined_ci95_low:+.4f}, {r.combined_ci95_high:+.4f}]</td><td class='num'>{holm_text}</td></tr>"
        )
    return (
        "<table><tr><th>Encoder</th><th>Split</th><th>Unit</th><th>Reference</th><th>Mode</th><th>Metric</th>"
        "<th>Mean diff.</th><th>Combined 95%</th><th>Holm sig. seeds</th></tr>"
        + "".join(body)
        + "</table>"
    )


def _tuning(tuning: list[dict[str, Any]]) -> str:
    if not tuning:
        return "<p>No tuned bridges (tuning off or no bridge modes).</p>"
    body = "".join(
        f"<tr><td>{html.escape(t['cell'])}</td><td>{html.escape(t['mode'])}</td><td><code>{html.escape(json.dumps(t['selected']))}</code></td>"
        f"<td class='num'>{t['n_configs']}</td></tr>"
        for t in tuning
    )
    return (
        "<table><tr><th>Cell</th><th>Mode</th><th>Selected</th><th>Configs tried</th></tr>"
        + body
        + "</table>"
    )


def _warnings(warnings: list[tuple[str, str]]) -> str:
    if not warnings:
        return "<p>None.</p>"
    unique = sorted(set(warnings))
    return (
        "<ul>"
        + "".join(f"<li><b>{html.escape(c)}</b>: {html.escape(w)}</li>" for c, w in unique[:200])
        + "</ul>"
    )


def _figures(plots: dict[str, list[str]]) -> str:
    captions = {
        "coverage": "Coverage vs. performance.",
        "similarity": "Text vs. morphology similarity between genes (Mantel test).",
        "rank": "Distribution of the correct treatment's rank.",
        "forest": "Paired differences vs. the treatment centroid with combined intervals.",
        "waterfall": "Per-gene differences between the best bridge and TF-IDF.",
        "plate": "Per-query AP on the 384-well plate layout.",
        "leakage": "Where the top-ranked profile comes from.",
        "selection": "Model selection: evidence curve and tuning grids.",
    }
    out = []
    for key, files in plots.items():
        for file in files:
            if not file.endswith(".png"):
                continue
            data = base64.b64encode(Path(file).read_bytes()).decode()
            out.append(
                f"<figure><img alt='{html.escape(captions.get(key, key))}' src='data:image/png;base64,{data}'>"
                f"<figcaption>{html.escape(captions.get(key, key))} ({html.escape(Path(file).name)})</figcaption></figure>"
            )
    return "".join(out) or "<p>No figures (install the viz extra).</p>"


def _collect_cells(run_dir: Path) -> tuple[list[tuple[str, str]], list[dict[str, Any]]]:
    warnings, tuning = [], []
    for cell in sorted(run_dir.glob("cells/*/*/seed_*")):
        name = "/".join(cell.parts[-3:])
        manifest = _read_json(cell / "phase3c_extensions_manifest.json")
        warnings += [(name, w) for w in manifest.get("warnings", [])]
        fit = _read_json(cell / "fit_metadata.json")
        for mode, meta in fit.items():
            if isinstance(meta, dict) and meta.get("tuning"):
                tuning.append(
                    {
                        "cell": name,
                        "mode": mode,
                        "selected": meta["tuning"].get("selected"),
                        "n_configs": len(meta["tuning"].get("grid", [])),
                    }
                )
    return warnings, tuning


def _kv(rows, escape: bool = True) -> str:
    cells = "".join(
        f"<tr><th style='width:22%'>{html.escape(str(k))}</th><td>{html.escape(str(v)) if escape else v}</td></tr>"
        for k, v in rows
    )
    return f"<table>{cells}</table>"


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text()) if path.exists() else {}
