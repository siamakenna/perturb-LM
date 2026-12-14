"""Static figures for run-matrix outputs (matplotlib; install the ``viz`` extra).

Each function takes tables written by ``phase3c_matrix.run_matrix`` and saves a
PNG and an SVG. ``write_all_plots`` builds the full catalog into numbered
subfolders. Pass ``watermark="SYNTHETIC DEMO"`` for anything not computed on the
real CPJUMP1 population; the watermark is drawn on the figure itself so it
travels with the image.

Colors follow a fixed, colorblind-validated categorical order (blue, orange,
aqua, ...). Reference modes are drawn in gray so the eye goes to the bridges.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap  # noqa: E402

SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
INK, INK2, GRID, SURFACE = "#191919", "#666666", "#e7e7e7", "#ffffff"
REFERENCE_GRAY = "#9c9c9c"
SEQUENTIAL = LinearSegmentedColormap.from_list("blue", ["#cce3fd", "#519ced", "#1b64be", "#0e3d7e"])
DIVERGING = LinearSegmentedColormap.from_list("div", ["#1b64be", "#efefef", "#dc3c3d"])

SHORT = {
    "random": "Random",
    "shuffled_label": "Shuffled labels",
    "identifier_stripped_tfidf": "TF-IDF (label access)",
    "frozen_text_embeddings_unaligned": "Unaligned encoder",
    "frozen_text_embeddings_linear_projection": "Ridge (fixed, historical)",
    "train_treatment_centroid_morphology": "Treatment centroid",
    "train_query_text_centroid_morphology": "Text centroid",
    "frozen_text_embeddings_bayesian_niw_projection": "Bayesian NIW",
    "frozen_text_embeddings_pls_projection": "PLS",
    "frozen_text_embeddings_cca_projection": "CCA",
    "frozen_text_embeddings_contrastive_projection": "Contrastive",
    "frozen_text_embeddings_gradient_boosting_projection": "Gradient boosting",
}
REFERENCE_MODES = {
    "random",
    "shuffled_label",
    "identifier_stripped_tfidf",
    "train_treatment_centroid_morphology",
    "train_query_text_centroid_morphology",
}
BRIDGE_ORDER = [
    "frozen_text_embeddings_bayesian_niw_projection",
    "frozen_text_embeddings_pls_projection",
    "frozen_text_embeddings_cca_projection",
    "frozen_text_embeddings_contrastive_projection",
    "frozen_text_embeddings_gradient_boosting_projection",
    "frozen_text_embeddings_linear_projection",
    "frozen_text_embeddings_unaligned",
]
SUBFOLDERS = {
    "coverage": "01_coverage_performance_frontier",
    "similarity": "02_text_morphology_similarity",
    "rank": "03_target_rank_distribution",
    "forest": "04_forest_paired_differences",
    "waterfall": "05_per_gene_waterfall",
    "plate": "06_plate_map_heatmaps",
    "leakage": "07_leakage_breakdown",
    "selection": "08_model_selection",
    "explorer": "09_query_explorer",
}


REFERENCE_SHADES = {
    "identifier_stripped_tfidf": "#3d3d3d",
    "train_treatment_centroid_morphology": "#6e6e6e",
    "train_query_text_centroid_morphology": "#9c9c9c",
    "random": "#c4c4c4",
    "shuffled_label": "#dcdcdc",
}


def mode_color(mode: str) -> str:
    if mode in REFERENCE_MODES:
        return REFERENCE_SHADES.get(mode, REFERENCE_GRAY)
    return SERIES[BRIDGE_ORDER.index(mode) % len(SERIES)] if mode in BRIDGE_ORDER else SERIES[-1]


def _style(ax) -> None:
    ax.set_facecolor(SURFACE)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(GRID)
    ax.tick_params(colors=INK2, labelsize=9)
    ax.grid(color=GRID, linewidth=0.6)
    ax.set_axisbelow(True)
    ax.xaxis.label.set_color(INK2)
    ax.yaxis.label.set_color(INK2)


def _finish(
    fig, path: Path, title: str, subtitle: str, watermark: str | None, *, legend_right: bool = False
) -> list[Path]:
    """Title block in fixed inches (no overlap at any figure height), watermark, save."""

    height = fig.get_figheight()
    fig.text(
        0.01,
        1 - 0.18 / height,
        title,
        ha="left",
        va="top",
        fontsize=13,
        color=INK,
        fontweight="bold",
    )
    fig.text(
        0.01, 1 - 0.48 / height, subtitle, ha="left", va="top", fontsize=9, color=INK2, wrap=True
    )
    if watermark:
        fig.text(
            0.99,
            0.01,
            watermark,
            ha="right",
            va="bottom",
            fontsize=9,
            color="#dc3c3d",
            fontweight="bold",
            alpha=0.85,
        )
    fig.tight_layout(rect=(0, 0.03, 0.80 if legend_right else 1, 1 - 0.75 / height))
    path.parent.mkdir(parents=True, exist_ok=True)
    outputs = []
    for suffix in (".png", ".svg"):
        target = path.with_suffix(suffix)
        fig.savefig(target, dpi=160, facecolor=SURFACE)
        outputs.append(target)
    plt.close(fig)
    return outputs


# 1 -------------------------------------------------------------------------
def plot_coverage_frontier(cells: pd.DataFrame, path: Path, *, watermark: str | None = None):
    """Performance against coverage: exact (mAP) and graded (nDCG@10), per split and seed."""

    point = cells[
        (cells["comparison"] == "point_estimate")
        & (cells["bootstrap_unit"] == cells["bootstrap_unit"].iloc[0])
    ]
    fig, axes = plt.subplots(1, 2, figsize=(13, 5), sharey=False)
    specs = [
        ("average_precision", "query_coverage", "Exact relevance: mAP"),
        ("ndcg_at_10", "graded_query_coverage", "Graded relevance: nDCG@10"),
    ]
    markers = {"held_out_plate": "o", "held_out_gene": "s"}
    for ax, (metric, coverage, label) in zip(axes, specs, strict=True):
        _style(ax)
        rows = point[point["metric"] == metric]
        for mode, group in rows.groupby("mode"):
            for split, sub in group.groupby("split"):
                ax.scatter(
                    sub[coverage],
                    sub["estimate"],
                    s=42,
                    color=mode_color(mode),
                    marker=markers.get(split, "o"),
                    edgecolor=SURFACE,
                    linewidth=1.5,
                    alpha=0.9,
                    zorder=3,
                )
        ax.set_xlabel("Share of queries that can be scored (coverage)")
        ax.set_ylabel(label)
        ax.set_xlim(0, 1.02)
    handles = [
        plt.Line2D([], [], marker="o", ls="", color=mode_color(m), label=SHORT.get(m, m))
        for m in point["mode"].unique()
    ]
    handles += [
        plt.Line2D([], [], marker=mk, ls="", color=INK2, label=s.replace("_", " "))
        for s, mk in markers.items()
    ]
    fig.legend(handles=handles, loc="center right", ncol=1, frameon=False, fontsize=8)
    return _finish(
        fig,
        path,
        "Coverage vs. performance",
        "Each point is one mode, split and seed. Harder, more honest tests move points left.",
        watermark,
        legend_right=True,
    )


# 2 -------------------------------------------------------------------------
def plot_text_morphology_similarity(
    gene_text: dict[str, np.ndarray],
    gene_morph: dict[str, np.ndarray],
    path: Path,
    *,
    permutations: int = 2000,
    seed: int = 0,
    watermark: str | None = None,
) -> tuple[list[Path], dict[str, float]]:
    """Gene-by-gene cosine similarity in text space vs. morphology space, with a Mantel test."""

    genes = sorted(set(gene_text) & set(gene_morph))
    text = _cosine_matrix(np.stack([gene_text[g] for g in genes]))
    morph = _cosine_matrix(np.stack([gene_morph[g] for g in genes]))
    order = _cluster_order(morph)
    upper = np.triu_indices(len(genes), 1)
    r = float(np.corrcoef(text[upper], morph[upper])[0, 1])
    rng = np.random.default_rng(seed)
    exceed = 0
    for _ in range(permutations):
        perm = rng.permutation(len(genes))
        exceed += np.corrcoef(text[np.ix_(perm, perm)][upper], morph[upper])[0, 1] >= r
    p_value = (exceed + 1) / (permutations + 1)
    fig = plt.figure(figsize=(13, 4.6))
    grid = fig.add_gridspec(1, 3, width_ratios=[1, 1, 1.1])
    for col, (matrix, label) in enumerate(
        [(text, "Text embedding similarity"), (morph, "Morphology centroid similarity")]
    ):
        ax = fig.add_subplot(grid[0, col])
        image = ax.imshow(matrix[np.ix_(order, order)], cmap=DIVERGING, vmin=-1, vmax=1)
        ax.set_title(label, fontsize=10, color=INK)
        ax.set_xticks([])
        ax.set_yticks([])
        fig.colorbar(image, ax=ax, fraction=0.046, pad=0.02)
    ax = fig.add_subplot(grid[0, 2])
    _style(ax)
    ax.scatter(text[upper], morph[upper], s=8, color=SERIES[0], alpha=0.35, linewidth=0)
    ax.set_xlabel("Text similarity (gene pair)")
    ax.set_ylabel("Morphology similarity (gene pair)")
    ax.text(
        0.02,
        0.97,
        f"Mantel r = {r:.3f}\npermutation p = {p_value:.4f}\n{len(genes)} genes",
        transform=ax.transAxes,
        va="top",
        fontsize=9,
        color=INK,
    )
    files = _finish(
        fig,
        path,
        "Do genes that read alike also look alike?",
        "Same gene order in both heatmaps (clustered on morphology). Right: every gene pair.",
        watermark,
    )
    return files, {"mantel_r": r, "permutation_p": p_value, "n_genes": len(genes)}


# 3 -------------------------------------------------------------------------
def plot_target_rank_distribution(per_query: pd.DataFrame, path: Path, *, watermark=None):
    """Cumulative share of queries whose correct treatment lands within rank k (rank = 1/AP)."""

    fig, ax = plt.subplots(figsize=(11, 5))
    _style(ax)
    evaluable = per_query[(per_query["n_positives"] > 0) & per_query["average_precision"].notna()]
    labels = []
    for mode, group in evaluable.groupby("mode"):
        rank = np.sort(1.0 / group["average_precision"].to_numpy())
        share = np.arange(1, len(rank) + 1) / len(rank)
        reference = mode in REFERENCE_MODES
        ax.step(
            rank,
            share,
            where="post",
            color=mode_color(mode),
            linewidth=1.2 if reference else 2,
            linestyle="--" if reference else "-",
            alpha=0.9,
        )
        labels.append((rank[-1] if len(rank) else 1, share[-1] if len(share) else 0, mode))
    ax.set_xscale("log")
    ax.set_xlabel("Rank of the correct treatment (log scale; 1 = top)")
    ax.set_ylabel("Share of evaluable queries at or above that rank")
    ax.set_ylim(0, 1.02)
    handles = [
        plt.Line2D(
            [],
            [],
            color=mode_color(m),
            linestyle="--" if m in REFERENCE_MODES else "-",
            label=SHORT.get(m, m),
        )
        for m in evaluable["mode"].unique()
    ]
    ax.legend(
        handles=handles, fontsize=8, frameon=False, loc="center left", bbox_to_anchor=(1.01, 0.5)
    )
    return _finish(
        fig,
        path,
        "Where does the right answer land?",
        "With one correct treatment per query, AP = 1 / rank. Higher and further left is better.",
        watermark,
    )


# 4 -------------------------------------------------------------------------
def plot_forest(
    aggregated: pd.DataFrame,
    path: Path,
    *,
    reference: str = "train_treatment_centroid_morphology",
    metric: str = "average_precision",
    watermark=None,
):
    """Paired differences vs. a reference with Rubin-combined intervals, one panel per split."""

    comparison = f"paired_difference_vs_{reference}"
    rows = aggregated[(aggregated["comparison"] == comparison) & (aggregated["metric"] == metric)]
    unit = rows["bootstrap_unit"].iloc[0] if len(rows) else "query"
    rows = rows[rows["bootstrap_unit"] == unit]
    splits = list(rows["split"].unique()) or ["(none)"]
    fig, axes = plt.subplots(
        1,
        len(splits),
        figsize=(6 * len(splits), 0.45 * max(4, rows["mode"].nunique()) + 1.8),
        squeeze=False,
    )
    for ax, split in zip(axes[0], splits, strict=True):
        _style(ax)
        sub = rows[rows["split"] == split].sort_values("mean_estimate")
        y = np.arange(len(sub))
        for i, (_, r) in enumerate(sub.iterrows()):
            color = mode_color(r["mode"])
            ax.plot(
                [r["combined_ci95_low"], r["combined_ci95_high"]], [i, i], color=color, linewidth=2
            )
            significant = r.get("seeds_with_holm_p_below_0_05", 0)
            ax.scatter(
                r["mean_estimate"],
                i,
                s=60,
                color=color,
                zorder=3,
                edgecolor=SURFACE,
                linewidth=1.5,
                marker="D" if significant and significant >= max(1, r["n_seeds"] // 2 + 1) else "o",
            )
        ax.axvline(0, color=INK2, linewidth=1)
        ax.set_yticks(y)
        ax.set_yticklabels([SHORT.get(m, m) for m in sub["mode"]], fontsize=9)
        ax.set_title(split.replace("_", " "), fontsize=10, color=INK)
        ax.set_xlabel(
            f"Difference in {metric.replace('_', ' ')} vs. {SHORT.get(reference, reference)}"
        )
    return _finish(
        fig,
        path,
        "Paired differences with combined uncertainty",
        f"Lines: Rubin-combined 95% intervals across seeds ({unit} bootstrap).\n"
        "Diamonds: Holm-adjusted p < 0.05 in a majority of seeds.",
        watermark,
    )


# 5 -------------------------------------------------------------------------
def plot_per_gene_waterfall(
    per_query: pd.DataFrame,
    metadata: pd.DataFrame,
    path: Path,
    *,
    mode: str,
    reference: str = "identifier_stripped_tfidf",
    watermark=None,
):
    """Per-gene mean AP of one mode minus a reference, sorted, colored by perturbation type mix."""

    data = per_query.merge(metadata[["query_id", "gene", "pert_type"]], on="query_id")
    data = data[data["n_positives"] > 0]
    mine = data[data["mode"] == mode].groupby("gene")["average_precision"].mean()
    ref = data[data["mode"] == reference].groupby("gene")["average_precision"].mean()
    diff = (mine - ref).dropna().sort_values()
    fig, ax = plt.subplots(figsize=(11, 4.6))
    _style(ax)
    colors = [SERIES[0] if v >= 0 else SERIES[1] for v in diff.to_numpy()]
    ax.bar(np.arange(len(diff)), diff.to_numpy(), color=colors, width=0.8, linewidth=0)
    ax.axhline(0, color=INK2, linewidth=1)
    ax.set_xticks(np.arange(len(diff)))
    ax.set_xticklabels(diff.index, rotation=90, fontsize=6)
    ax.set_ylabel(f"Mean AP: {SHORT.get(mode, mode)} minus {SHORT.get(reference, reference)}")
    ax.legend(
        handles=[
            plt.Rectangle((0, 0), 1, 1, color=SERIES[0], label=f"{SHORT.get(mode, mode)} better"),
            plt.Rectangle(
                (0, 0), 1, 1, color=SERIES[1], label=f"{SHORT.get(reference, reference)} better"
            ),
        ],
        frameon=False,
        fontsize=8,
        ncol=2,
        loc="lower left",
        bbox_to_anchor=(0, 1.0),
    )
    return _finish(
        fig,
        path,
        "Which genes are recoverable?",
        "One bar per gene (evaluable queries only), sorted by the difference.",
        watermark,
    )


# 6 -------------------------------------------------------------------------
def plot_plate_maps(
    per_query: pd.DataFrame,
    metadata: pd.DataFrame,
    path: Path,
    *,
    mode: str,
    max_plates: int = 6,
    watermark=None,
):
    """Per-query AP laid out on the 384-well plate (16 x 24), one panel per test plate."""

    data = per_query[per_query["mode"] == mode].merge(
        metadata[["query_id", "plate", "well"]], on="query_id"
    )
    plates = sorted(data["plate"].unique())[:max_plates]
    cols = min(3, len(plates)) or 1
    rows_n = int(np.ceil(len(plates) / cols)) or 1
    fig, axes = plt.subplots(rows_n, cols, figsize=(5.2 * cols, 3.4 * rows_n), squeeze=False)
    image = None
    for ax, plate in zip(axes.flat, plates, strict=False):
        grid = np.full((16, 24), np.nan)
        for _, r in data[data["plate"] == plate].iterrows():
            well = str(r["well"])
            row, col = ord(well[0].upper()) - 65, int(well[1:]) - 1
            if 0 <= row < 16 and 0 <= col < 24:
                grid[row, col] = r["average_precision"]
        cmap = SEQUENTIAL.copy()
        cmap.set_bad("#f2f2f2")
        image = ax.imshow(grid, cmap=cmap, vmin=0, vmax=1, aspect="equal")
        ax.set_title(plate, fontsize=9, color=INK)
        ax.set_xticks([0, 11, 23])
        ax.set_xticklabels(["1", "12", "24"], fontsize=7)
        ax.set_yticks([0, 7, 15])
        ax.set_yticklabels(["A", "H", "P"], fontsize=7)
    for ax in list(axes.flat)[len(plates) :]:
        ax.axis("off")
    if image is not None:
        fig.colorbar(image, ax=axes, fraction=0.02, pad=0.01, label="Average precision")
    fig.text(
        0.01,
        0.01,
        "Gray wells: no evaluable query (empty, control, or no positive).",
        fontsize=8,
        color=INK2,
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.suptitle(
        f"Plate maps: {SHORT.get(mode, mode)}", x=0.01, ha="left", fontsize=13, fontweight="bold"
    )
    if watermark:
        fig.text(0.99, 0.01, watermark, ha="right", fontsize=9, color="#dc3c3d", fontweight="bold")
    outputs = []
    for suffix in (".png", ".svg"):
        fig.savefig(path.with_suffix(suffix), dpi=160, facecolor=SURFACE)
        outputs.append(path.with_suffix(suffix))
    plt.close(fig)
    return outputs


# 7 -------------------------------------------------------------------------
def plot_leakage_breakdown(per_query: pd.DataFrame, path: Path, *, watermark=None):
    """What each mode's top-1 treatment is: correct, a same-gene sibling, or unrelated.

    Categories are mutually exclusive. With same-plate candidates excluded the
    'same plate' share must be zero; a nonzero value would reveal a filter bug.
    """

    rows = []
    for mode, g in per_query.groupby("mode"):
        g = g.dropna(subset=["same_treatment_at_1"])
        if g.empty:
            continue
        correct = g["same_treatment_at_1"] == 1
        sibling = (~correct) & (g.get("gene_hit_at_1", pd.Series(0, index=g.index)).fillna(0) == 1)
        same_plate = (~correct) & (~sibling) & (g["same_plate_at_1"] == 1)
        other = ~(correct | sibling | same_plate)
        rows.append([mode, correct.mean(), sibling.mean(), same_plate.mean(), other.mean()])
    table = pd.DataFrame(rows, columns=["mode", "correct", "sibling", "plate", "other"])
    table = table.sort_values(["correct", "sibling"])
    fig, ax = plt.subplots(figsize=(10, 0.45 * len(table) + 2.2))
    _style(ax)
    left = np.zeros(len(table))
    parts = [
        ("correct", "Correct treatment", SERIES[0]),
        ("sibling", "Same gene, other treatment", SERIES[2]),
        ("plate", "Wrong, same plate (should be 0)", SERIES[7]),
        ("other", "Unrelated treatment", "#cfcfcf"),
    ]
    y = np.arange(len(table))
    for column, label, color in parts:
        ax.barh(
            y, table[column], left=left, color=color, label=label, edgecolor=SURFACE, linewidth=2
        )
        left += table[column].to_numpy()
    ax.set_yticks(y)
    ax.set_yticklabels([SHORT.get(m, m) for m in table["mode"]], fontsize=9)
    ax.set_xlim(0, 1)
    ax.set_xlabel("Share of queries")
    ax.legend(frameon=False, fontsize=8, ncol=4, loc="lower left", bbox_to_anchor=(0, 1.0))
    return _finish(
        fig,
        path,
        "What is the top-ranked treatment?",
        "Near-misses on the right gene are biologically meaningful; unrelated hits are not.",
        watermark,
    )


# 8 -------------------------------------------------------------------------
def plot_evidence_curve(fit_metadata: dict[str, Any], path: Path, *, watermark=None):
    """Bayesian projection: log marginal likelihood against prior tightness lambda."""

    meta = fit_metadata.get("frozen_text_embeddings_bayesian_niw_projection", {})
    grid, evidence = meta.get("lambda_grid"), meta.get("log_evidence")
    if not grid or not evidence:
        return []
    fig, ax = plt.subplots(figsize=(8, 4.4))
    _style(ax)
    values = np.array([np.nan if v is None else v for v in evidence], dtype=float)
    ax.plot(grid, values, color=SERIES[0], linewidth=2)
    best = meta["selected_lambda"]
    ax.axvline(best, color=SERIES[1], linewidth=1.5, linestyle="--")
    ax.text(
        best,
        np.nanmin(values),
        f"  selected lambda = {best:.3g}\n"
        f"  effective df = {meta['effective_degrees_of_freedom']:.1f}",
        color=INK,
        fontsize=9,
        va="bottom",
    )
    ax.set_xscale("log")
    ax.set_xlabel("Prior tightness lambda (log scale; larger = weaker shrinkage)")
    ax.set_ylabel("Log marginal likelihood")
    return _finish(
        fig,
        path,
        "Bayesian projection: choosing the shrinkage",
        "The evidence curve peaks where the data favor the prior's tightness "
        "(Giannone, Lenza and Primiceri, 2015).",
        watermark,
    )


def plot_tuning_grids(
    fit_metadata: dict[str, Any], directory: Path, *, watermark=None
) -> list[Path]:
    """One chart per tuned bridge: inner-CV objective for every configuration, best highlighted."""

    outputs = []
    for mode, meta in fit_metadata.items():
        grid = (meta.get("tuning") or {}).get("grid")
        if not grid:
            continue
        table = pd.DataFrame(grid)
        params = [c for c in table.columns if c.startswith("param_") and table[c].nunique() > 1]
        labels = [
            ", ".join(f"{c[6:]}={r[c]}" for c in params) or "default" for _, r in table.iterrows()
        ]
        fig, ax = plt.subplots(figsize=(9, 0.32 * len(table) + 1.8))
        _style(ax)
        values = table["inner_mean_average_precision"].to_numpy(dtype=float)
        best = int(np.nanargmax(values)) if np.isfinite(values).any() else -1
        colors = [SERIES[1] if i == best else SERIES[0] for i in range(len(values))]
        ax.barh(
            np.arange(len(values)),
            np.nan_to_num(values),
            color=colors,
            edgecolor=SURFACE,
            linewidth=2,
        )
        ax.set_yticks(np.arange(len(values)))
        ax.set_yticklabels(labels, fontsize=8)
        ax.set_xlabel("Inner cross-validated mAP (training partition only)")
        outputs += _finish(
            fig,
            directory.parent
            / f"tuning_{SHORT.get(mode, mode).lower().replace(' ', '_')}_{directory.name}",
            f"Tuning: {SHORT.get(mode, mode)}",
            "Orange: selected configuration.",
            watermark,
        )
    return outputs


def write_all_plots(
    matrix_dir: Path | str,
    out_dir: Path | str,
    *,
    gene_text: dict[str, np.ndarray] | None = None,
    gene_morph: dict[str, np.ndarray] | None = None,
    watermark: str | None = None,
) -> dict[str, list[str]]:
    """Build the catalog from a run-matrix directory into numbered subfolders."""

    matrix_dir, out_dir = Path(matrix_dir), Path(out_dir)
    cells = pd.read_csv(matrix_dir / "matrix_cells_summary.csv")
    aggregated = pd.read_csv(matrix_dir / "matrix_aggregated_summary.csv")
    first_cell = sorted(matrix_dir.glob("cells/*/*/seed_*/per_query.csv.gz"))
    made: dict[str, list[str]] = {}

    def record(key: str, files) -> None:
        made[key] = [str(f) for f in files]

    record(
        "coverage",
        plot_coverage_frontier(
            cells, out_dir / SUBFOLDERS["coverage"] / "coverage_vs_performance", watermark=watermark
        ),
    )
    forest_files = []
    for reference in ("train_treatment_centroid_morphology", "identifier_stripped_tfidf"):
        if (aggregated["comparison"] == f"paired_difference_vs_{reference}").any():
            forest_files += plot_forest(
                aggregated,
                out_dir / SUBFOLDERS["forest"] / f"paired_differences_vs_{reference}",
                reference=reference,
                watermark=watermark,
            )
    record("forest", forest_files)
    seed_zero = sorted(matrix_dir.glob("cells/*/*/seed_0/per_query.csv.gz"))
    for key in ("rank", "waterfall", "plate", "leakage", "selection"):
        made[key] = []
    for per_query_path in seed_zero or first_cell[:1]:
        cell = per_query_path.parent
        per_query = pd.read_csv(per_query_path)
        metadata = pd.read_csv(cell / "query_metadata.csv.gz")
        fit = json.loads((cell / "fit_metadata.json").read_text())
        tag = f"{cell.parent.parent.name}_{cell.parent.name}_{cell.name}"
        made["rank"] += map(
            str,
            plot_target_rank_distribution(
                per_query, out_dir / SUBFOLDERS["rank"] / f"target_rank_{tag}", watermark=watermark
            ),
        )
        bridges = [m for m in BRIDGE_ORDER if m in set(per_query["mode"])]
        if bridges:
            evaluable = per_query[per_query["mode"].isin(bridges) & (per_query["n_positives"] > 0)]
            best = evaluable.groupby("mode")["average_precision"].mean().idxmax()
            made["waterfall"] += map(
                str,
                plot_per_gene_waterfall(
                    per_query,
                    metadata,
                    out_dir / SUBFOLDERS["waterfall"] / f"per_gene_{tag}",
                    mode=best,
                    watermark=watermark,
                ),
            )
            made["plate"] += map(
                str,
                plot_plate_maps(
                    per_query,
                    metadata,
                    out_dir / SUBFOLDERS["plate"] / f"plate_maps_{tag}",
                    mode=best,
                    watermark=watermark,
                ),
            )
        made["leakage"] += map(
            str,
            plot_leakage_breakdown(
                per_query,
                out_dir / SUBFOLDERS["leakage"] / f"top1_breakdown_{tag}",
                watermark=watermark,
            ),
        )
        made["selection"] += map(
            str,
            [
                *plot_evidence_curve(
                    fit,
                    out_dir / SUBFOLDERS["selection"] / f"bayesian_evidence_{tag}",
                    watermark=watermark,
                ),
                *plot_tuning_grids(
                    fit, out_dir / SUBFOLDERS["selection"] / tag, watermark=watermark
                ),
            ],
        )
    if gene_text and gene_morph:
        files, stats = plot_text_morphology_similarity(
            gene_text,
            gene_morph,
            out_dir / SUBFOLDERS["similarity"] / "text_vs_morphology_similarity",
            watermark=watermark,
        )
        record("similarity", files)
        (out_dir / SUBFOLDERS["similarity"] / "mantel_test.json").write_text(
            json.dumps(stats, indent=2)
        )
    return made


def _cosine_matrix(matrix: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    unit = matrix / norms
    return unit @ unit.T


def _cluster_order(similarity: np.ndarray) -> np.ndarray:
    """Greedy nearest-neighbour ordering so similar genes sit together (no SciPy needed)."""

    n = len(similarity)
    if n == 0:
        return np.arange(0)
    remaining = set(range(1, n))
    order = [0]
    while remaining:
        last = order[-1]
        nxt = max(remaining, key=lambda j: similarity[last, j])
        order.append(nxt)
        remaining.remove(nxt)
    return np.array(order)
