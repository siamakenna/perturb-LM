"""Exploratory, annotation-bound Phase 3C gene split; no model or data loading."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from perturb_lm.modeling.phase3c import filter_phase3c_labeled_profiles
from perturb_lm.sklearn_api.contracts import canonical_well
from perturb_lm.sklearn_api.splits import SplitSpec

POLICY = "phase3c_held_out_gene_single_target_v1"
TEST_GENE_FRACTION = 0.25
PROFILE_COLUMNS = ("profile_id", "treatment", "batch", "plate", "well")
ANNOTATION_COLUMNS = ("treatment", "status", "species_taxid", "gene_id")
STATUSES = {"resolved", "unresolved", "multi_target", "non_targeting_control"}
NULL_TEXT = {"", "nan", "none", "null", "<na>"}
GENE_ID_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]*")
TAXID_PATTERN = re.compile(r"[1-9][0-9]*")


@dataclass(frozen=True)
class HeldOutGeneSplit:
    """Private membership table and split accounting, not retrieval results."""

    status: str
    assignments: pd.DataFrame
    summary: dict[str, Any]


def _text(value: object, field: str) -> str:
    if isinstance(value, str):
        value = value.strip()
        return "" if value.casefold() in NULL_TEXT else value
    if pd.api.types.is_scalar(value) and pd.isna(value):
        return ""
    raise ValueError(f"{field} requires text identifiers or a missing value.")


def _required_text(value: object, field: str) -> str:
    text = _text(value, field)
    if not text:
        raise ValueError(f"Missing required {field}.")
    return text


def _require_columns(frame: pd.DataFrame, columns: tuple[str, ...], name: str) -> None:
    if not isinstance(frame, pd.DataFrame) or not frame.columns.is_unique:
        raise ValueError(f"{name} must be a DataFrame with unique column names.")
    if missing := set(columns) - set(frame.columns):
        raise ValueError(f"{name} missing columns: {sorted(missing)}.")


def _hash_json(value: object) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _annotation_index(
    annotations: pd.DataFrame,
) -> tuple[dict[str, tuple[str, str, str]], list[tuple[str, str, str, str]]]:
    """Return treatment -> (species, canonical gene, exclusion reason)."""

    _require_columns(annotations, ANNOTATION_COLUMNS, "annotations")
    records: list[tuple[str, str, str, str]] = []
    by_treatment: dict[str, list[tuple[str, str, str]]] = {}
    for treatment, status, species, gene in annotations[list(ANNOTATION_COLUMNS)].itertuples(
        index=False, name=None
    ):
        treatment = _required_text(treatment, "annotation treatment")
        status = _required_text(status, "annotation status").casefold()
        species = _text(species, "species_taxid")
        gene = _text(gene, "gene_id")
        if status not in STATUSES:
            raise ValueError(f"Unknown annotation status: {status}.")
        if status == "resolved":
            if not TAXID_PATTERN.fullmatch(species):
                raise ValueError("Resolved annotation requires a canonical positive taxon ID.")
            if not GENE_ID_PATTERN.fullmatch(gene) or gene.endswith(":"):
                raise ValueError("Resolved annotation requires one canonical gene ID token.")
            # Conservative case folding within one caller-declared namespace.
            gene = gene.casefold()
        elif species or gene:
            raise ValueError("Non-resolved annotation rows must not carry partial target IDs.")
        records.append((treatment, status, species, gene))
        by_treatment.setdefault(treatment, []).append((status, species, gene))

    lookup: dict[str, tuple[str, str, str]] = {}
    for treatment, entries in by_treatment.items():
        statuses = {entry[0] for entry in entries}
        keys = {(species, gene) for status, species, gene in entries if status == "resolved"}
        if "multi_target" in statuses or len(keys) > 1:
            lookup[treatment] = ("", "", "multi_target")
        elif len(statuses) > 1:
            lookup[treatment] = ("", "", "conflicting_annotation")
        elif statuses == {"unresolved"}:
            lookup[treatment] = ("", "", "unresolved_annotation")
        elif statuses == {"non_targeting_control"}:
            lookup[treatment] = ("", "", "non_targeting_control")
        else:
            species, gene = next(iter(keys))
            lookup[treatment] = (species, gene, "")
    return lookup, sorted(records)


def _layout_key(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value).strip().casefold()
    return "" if normalized in NULL_TEXT else normalized


def _validate_eligible_wells(eligible: pd.DataFrame) -> None:
    if any(not eligible[field].map(bool).all() for field in ("batch", "plate", "well")):
        raise ValueError("Eligible profiles require complete batch, plate and well metadata.")
    # A physical well must not contain incompatible gene assignments even if a
    # particular seed would put the genes on the same side of the split.
    well_genes = eligible[["batch", "plate", "well", "species", "gene"]].drop_duplicates()
    if well_genes.duplicated(subset=["batch", "plate", "well"]).any():
        raise ValueError("Conflicting canonical genes in one physical well.")


def _validate_partitions(assigned: pd.DataFrame) -> None:
    # Reuse the existing validator on canonical identities. Phase 3C uses one
    # fixed dataset; batch/plate/well are the physical identity within it.
    records = assigned.assign(
        record_id=assigned["profile_id"], dataset="phase3c", source="phase3c"
    )
    train = records[records["split"] == "train"]
    test = records[records["split"] == "test"]
    SplitSpec(kind="held_out_gene", group_fields=("treatment",)).validate(train, test)


def build_held_out_gene_split(
    profiles: pd.DataFrame,
    annotations: pd.DataFrame,
    *,
    annotation_release: str,
    gene_namespace: str,
    seed: int = 0,
) -> HeldOutGeneSplit:
    """Partition a single Phase 3C population using caller-verified annotations.

    Annotation records must be treatment-level and use one canonical gene ID
    namespace and versioned release. Raw Metadata_gene is deliberately ignored.
    Missing, unresolved, conflicting, multi-target and non-targeting treatments
    are excluded from both partitions. This builder does not establish the
    biological accuracy of an annotation source or run any retrieval model.
    """

    if isinstance(seed, bool) or not isinstance(seed, (int, np.integer)) or seed < 0:
        raise ValueError("seed must be a nonnegative integer.")
    seed = int(seed)
    release = _required_text(annotation_release, "annotation_release")
    namespace = _required_text(gene_namespace, "gene_namespace")
    _require_columns(profiles, PROFILE_COLUMNS, "profiles")
    if "dataset" in profiles:
        dataset = profiles["dataset"].map(lambda value: _required_text(value, "dataset"))
        if dataset.nunique() > 1:
            raise ValueError("Held-out gene v1 requires a single Phase 3C dataset.")

    work = profiles[list(PROFILE_COLUMNS)].copy().reset_index(drop=True)
    for field in PROFILE_COLUMNS:
        work[field] = work[field].map(lambda v, field=field: _text(v, field))
    if not work["profile_id"].map(bool).all() or not work["profile_id"].is_unique:
        raise ValueError("Profile IDs must be unique, nonmissing text identifiers.")

    labeled, population = filter_phase3c_labeled_profiles(work)
    labels = set(labeled["treatment"])
    lookup, annotation_records = _annotation_index(annotations)
    work["batch"] = work["batch"].map(_layout_key)
    work["plate"] = work["plate"].map(_layout_key)
    work["well"] = work["well"].map(lambda value: _text(canonical_well(value), "well"))
    identities = [
        lookup.get(treatment, ("", "", "missing_annotation"))
        if treatment in labels
        else ("", "", "missing_treatment_label")
        for treatment in work["treatment"]
    ]
    work[["species", "gene", "exclusion_reason"]] = pd.DataFrame(
        identities, index=work.index, columns=["species", "gene", "exclusion_reason"]
    )
    work["split"] = "excluded"
    eligible = work[work["exclusion_reason"] == ""]
    _validate_eligible_wells(eligible)
    keys = sorted(set(zip(eligible["species"], eligible["gene"], strict=True)))
    if len(keys) < 2:
        work.loc[eligible.index, "split"] = "unavailable"
        status = "unavailable"
        unavailable_reason = "insufficient_eligible_genes"
    else:
        # Match the proposed 25% gene-group holdout, not 25% of profiles.
        order = np.random.default_rng(seed).permutation(len(keys))
        n_test = max(1, min(len(keys) - 1, int(round(len(keys) * TEST_GENE_FRACTION))))
        test_keys = {keys[int(i)] for i in order[:n_test]}
        work.loc[eligible.index, "split"] = [
            "test" if key in test_keys else "train"
            for key in zip(eligible["species"], eligible["gene"], strict=True)
        ]
        _validate_partitions(work)
        status = "completed"
        unavailable_reason = None

    # Stable membership binds identities and dispositions, regardless of input
    # row order. It is not a checksum of morphology or the real source files.
    work = work.sort_values("profile_id", kind="stable").reset_index(drop=True)
    train = work[work["split"] == "train"]
    test = work[work["split"] == "test"]
    excluded = work[work["split"] == "excluded"]
    summary = {
        "policy": POLICY,
        "annotation_release": release,
        "gene_namespace": namespace,
        "annotation_sha256": _hash_json([namespace, release, annotation_records]),
        "membership_sha256": _hash_json(work.to_records(index=False).tolist()),
        "seed": seed,
        "test_gene_fraction_requested": TEST_GENE_FRACTION,
        "qc_profile_count": population["qc_profile_count"],
        "labeled_profile_count": population["labeled_profile_count"],
        "excluded_unlabeled_profile_count": population["excluded_unlabeled_profile_count"],
        "n_eligible_profiles": int(len(eligible)),
        "n_eligible_genes": len(keys),
        "n_train_profiles": int(len(train)),
        "n_test_profiles": int(len(test)),
        "n_train_genes": len(train[["species", "gene"]].drop_duplicates()),
        "n_test_genes": len(test[["species", "gene"]].drop_duplicates()),
        "n_train_treatments": int(train["treatment"].nunique()),
        "n_test_treatments": int(test["treatment"].nunique()),
        "n_excluded_profiles": int(len(excluded)),
        "excluded_by_reason": {
            reason: int(count)
            for reason, count in excluded["exclusion_reason"].value_counts().sort_index().items()
        },
        "n_unavailable_profiles": int((work["split"] == "unavailable").sum()),
        "unavailable_reason": unavailable_reason,
        "n_unused_annotation_treatments": len(set(lookup) - labels),
    }
    return HeldOutGeneSplit(status=status, assignments=work, summary=summary)
