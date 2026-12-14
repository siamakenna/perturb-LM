"""Synthetic CPJUMP1-shaped demo data for plots, the query explorer, and CI smoke runs.

Everything here is SYNTHETIC. It mimics the structure of CPJUMP1 (genes targeted
by CRISPR guides, ORFs, and compounds; 384-well plates; Cell Painting feature
names by compartment and feature type) so that the pipeline, reports, and
visualizations can be exercised end to end without real data. Numbers produced
from it are not results.

Generative model: each gene g has a latent vector z_g. A treatment's morphology
centroid is A z_g + perturbation-type offset + treatment-specific noise; each
profile adds a plate effect and measurement noise. The demo text encoder maps a
query's gene token to a noisy linear image of z_g, so text and morphology share
structure (text similarity partly predicts morphology similarity), and unseen
genes are partly predictable from text.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

import numpy as np
import pandas as pd

COMPARTMENTS = ("Cells", "Cytoplasm", "Nuclei")
FEATURE_TYPES = (
    "AreaShape",
    "Intensity",
    "Texture",
    "Granularity",
    "Correlation",
    "RadialDistribution",
)
PERT_TYPES = ("crispr", "orf", "compound")
ROWS = "ABCDEFGHIJKLMNOP"


@dataclass
class DemoWorld:
    genes: list[str]
    latent: dict[str, np.ndarray]
    text_map: np.ndarray
    text_noise: float
    seed: int


def demo_feature_names(n_features: int = 120) -> list[str]:
    names = []
    i = 0
    while len(names) < n_features:
        compartment = COMPARTMENTS[i % len(COMPARTMENTS)]
        feature_type = FEATURE_TYPES[(i // len(COMPARTMENTS)) % len(FEATURE_TYPES)]
        names.append(f"{compartment}_{feature_type}_demo_{i:03d}")
        i += 1
    return names


def make_demo_world(
    *,
    n_genes: int = 60,
    latent_dim: int = 8,
    text_dim: int = 48,
    text_noise: float = 1.5,
    seed: int = 0,
) -> DemoWorld:
    rng = np.random.default_rng(seed)
    genes = [f"DEMO{index:03d}" for index in range(n_genes)]
    # Genes come in "pathway" clusters so similarity structure is visible.
    centers = rng.normal(size=(6, latent_dim)) * 1.5
    latent = {
        g: centers[i % 6] + rng.normal(scale=0.7, size=latent_dim) for i, g in enumerate(genes)
    }
    text_map = rng.normal(size=(latent_dim, text_dim)) / np.sqrt(latent_dim)
    return DemoWorld(genes, latent, text_map, text_noise, seed)


def make_demo_profiles(
    world: DemoWorld,
    *,
    n_features: int = 120,
    n_plates: int = 12,
    replicates: int = 4,
    seed: int = 0,
) -> tuple[pd.DataFrame, list[str]]:
    """Treatments (2 CRISPR guides, 1 ORF, 1 compound per gene) on 384-well plates."""

    rng = np.random.default_rng(seed + 1)
    features = demo_feature_names(n_features)
    latent_dim = next(iter(world.latent.values())).shape[0]
    mixing = rng.normal(size=(latent_dim, n_features)) / np.sqrt(latent_dim)
    pert_offsets = {p: rng.normal(scale=0.6, size=n_features) for p in PERT_TYPES}
    plate_effects = {
        f"BRDEMO{p:03d}": rng.normal(scale=0.35, size=n_features) for p in range(n_plates)
    }
    plates = list(plate_effects)
    rows, values = [], []
    well_counter: dict[str, int] = {p: 0 for p in plates}
    # Scatter each plate's wells over the 384-well layout, as a real plate map would.
    well_order = {p: rng.permutation(384) for p in plates}
    for g_index, gene in enumerate(world.genes):
        treatments = [
            (f"{gene}-g1", "crispr"),
            (f"{gene}-g2", "crispr"),
            (f"{gene}-orf", "orf"),
            (f"{gene}-cmpd", "compound"),
        ]
        for t_index, (treatment, pert_type) in enumerate(treatments):
            centroid = world.latent[gene] @ mixing + pert_offsets[pert_type]
            centroid = centroid + rng.normal(scale=1.0, size=n_features)
            for r in range(replicates):
                plate = plates[(g_index * 3 + t_index * 5 + r * 7) % n_plates]
                slot = int(well_order[plate][well_counter[plate] % 384])
                well_counter[plate] += 1
                well = f"{ROWS[slot // 24]}{slot % 24 + 1:02d}"
                profile = centroid + plate_effects[plate] + rng.normal(scale=3.0, size=n_features)
                rows.append(
                    {
                        "profile_id": f"{treatment}-r{r}",
                        "treatment": treatment,
                        "plate": plate,
                        "well": well,
                        "batch": "demo-batch",
                        "Metadata_gene": gene,
                        "Metadata_pert_type": pert_type,
                        "Metadata_control_type": "",
                        "Metadata_negcon_control_type": "",
                        "Metadata_broad_sample": "BRD-DEMO-" + _short_hash(treatment),
                    }
                )
                values.append(profile)
    frame = pd.DataFrame(rows)
    frame = pd.concat([frame, pd.DataFrame(np.array(values), columns=features)], axis=1)
    return frame, features


class DemoTextEncoder:
    """Maps a query's gene token to a noisy linear image of that gene's latent vector."""

    def __init__(self, world: DemoWorld) -> None:
        self.world = world
        self._dim = world.text_map.shape[1] + len(PERT_TYPES)

    @property
    def embedding_dimension(self) -> int:
        return self._dim

    def encode(self, texts: list[str]) -> np.ndarray:
        out = np.zeros((len(texts), self._dim))
        for row, text in enumerate(texts):
            tokens = text.split()
            gene = next((t for t in tokens if t.upper() in self.world.latent), None)
            rng = np.random.default_rng(int(hashlib.sha256(text.encode()).hexdigest()[:8], 16))
            if gene is not None:
                base = self.world.latent[gene.upper()] @ self.world.text_map
                out[row, : base.size] = base + rng.normal(
                    scale=self.world.text_noise, size=base.size
                )
            else:
                out[row, : self.world.text_map.shape[1]] = rng.normal(
                    size=self.world.text_map.shape[1]
                )
            for p_index, pert in enumerate(PERT_TYPES):
                if pert in (t.lower() for t in tokens):
                    out[row, self.world.text_map.shape[1] + p_index] = 1.0
        return out


def _short_hash(text: str) -> str:
    return hashlib.sha1(text.encode()).hexdigest()[:8]
