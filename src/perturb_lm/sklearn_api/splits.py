"""Explicit train/test separation and candidate-level exclusion reasons."""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass

import pandas as pd

from perturb_lm.sklearn_api.datasets import present

SPLIT_FIELDS = {
    "held_out_plate": ("dataset", "source", "batch", "plate"),
    "held_out_treatment": ("treatment",),
    "held_out_gene": ("gene", "species"),
    "held_out_compound": ("compound",),
    "held_out_batch": ("dataset", "batch"),
    "leave_one_source_out": ("source",),
    "cross_dataset_transfer": ("dataset",),
}
FILTER_FIELDS = {
    "same_plate": ("dataset", "source", "batch", "plate"),
    "same_well_coordinate": ("well",),
    "same_treatment": ("treatment",),
    "same_batch": ("dataset", "batch"),
    "same_source": ("source",),
}


def identity_value(value):
    """Use the relevance contract's case-preserving normalization for biological keys."""
    return unicodedata.normalize("NFKC", str(value)).strip()


_BIOLOGICAL_FIELDS = {
    "treatment",
    "gene",
    "compound",
    "species",
    "perturbation_type",
    "dose",
    "timepoint",
}


def identity_present(value):
    """Reject existing missing-value tokens after identity normalization."""
    return present(value) and present(identity_value(value))


def _field_present(field, value):
    return identity_present(value) if field in _BIOLOGICAL_FIELDS else present(value)


def _complete_fields(frame, fields):
    return all(
        field in frame
        and frame[field].map(lambda x, field=field: _field_present(field, x)).all()
        for field in fields
    )


def _group_keys(frame, fields):
    return {
        tuple(
            identity_value(x) if key in _BIOLOGICAL_FIELDS else x
            for key, x in zip(fields, row, strict=True)
        )
        for row in frame.loc[:, list(fields)].itertuples(index=False, name=None)
    }


@dataclass(frozen=True)
class SplitSpec:
    kind: str = "held_out_plate"
    exclude: tuple[str, ...] = ("same_plate", "same_well_coordinate")
    group_fields: tuple[str, ...] = ()

    def __post_init__(self):
        if self.kind not in {*SPLIT_FIELDS, "unfiltered"}:
            raise ValueError(f"Unsupported split: {self.kind}")
        if set(self.exclude) - set(FILTER_FIELDS):
            raise ValueError("Unsupported leakage filter")
        if len(set(self.exclude)) != len(self.exclude):
            raise ValueError("Duplicate leakage filters")
        if len(set(self.group_fields)) != len(self.group_fields):
            raise ValueError("Duplicate split group fields")

    def validate(self, train: pd.DataFrame, test: pd.DataFrame) -> None:
        if self.kind == "unfiltered":
            raise ValueError("Unfiltered is evaluation-only; training requires a held-out split")
        fields = SPLIT_FIELDS[self.kind]
        for frame in (train, test):
            if frame.empty:
                raise ValueError("Split requires nonempty train and test partitions")
            if not _complete_fields(frame, fields):
                raise ValueError(f"Split requires nonmissing fields: {fields}")
        train_keys = _group_keys(train, fields)
        test_keys = _group_keys(test, fields)
        if train_keys & test_keys:
            raise ValueError(f"Train/test leakage in {self.kind}")
        if self.group_fields:
            for frame in (train, test):
                if not _complete_fields(frame, self.group_fields):
                    raise ValueError("Split group fields must be nonmissing")
            groups = [_group_keys(frame, self.group_fields) for frame in (train, test)]
            if groups[0] & groups[1]:
                raise ValueError("Train/test replicate group leakage")
        # Sites/images from one physical well cannot straddle train and test.
        from perturb_lm.sklearn_api.contracts import canonical_well

        well_fields = ["dataset", "source", "batch", "plate", "well"]
        if all(f in train and f in test for f in well_fields):
            wells = []
            for frame in (train, test):
                complete = frame[well_fields].apply(lambda col: col.map(present)).all(axis=1)
                normalized = frame.loc[complete, well_fields].copy()
                normalized["well"] = normalized.well.map(canonical_well)
                wells.append(set(normalized.itertuples(index=False, name=None)))
            if wells[0] & wells[1]:
                raise ValueError("Train/test physical well leakage")
        if (
            "record_id" in train
            and "record_id" in test
            and set(train.record_id) & set(test.record_id)
        ):
            raise ValueError("Train/test record identity leakage")


def candidate_exclusions(
    query: pd.Series,
    candidates: pd.DataFrame,
    spec: SplitSpec,
    required_field: str | None = "treatment",
) -> list[tuple[str, ...]]:
    from perturb_lm.sklearn_api.contracts import canonical_well

    reasons = []
    for _, candidate in candidates.iterrows():
        row_reasons = []
        if (
            present(query.get("record_id"))
            and present(candidate.get("record_id"))
            and query["record_id"] == candidate["record_id"]
        ):
            row_reasons.append("same_record")
        if required_field is not None and not _field_present(
            required_field, candidate.get(required_field)
        ):
            row_reasons.append(f"missing_candidate_{required_field}")
        for rule in spec.exclude:
            fields = FILTER_FIELDS[rule]
            if any(
                not _field_present(f, query.get(f)) or not _field_present(f, candidate.get(f))
                for f in fields
            ):
                row_reasons.append(f"missing_metadata:{rule}")
            elif rule == "same_treatment":
                if identity_value(query["treatment"]) == identity_value(candidate["treatment"]):
                    row_reasons.append(rule)
            elif all(
                canonical_well(query[f]) == canonical_well(candidate[f])
                if f == "well"
                else query[f] == candidate[f]
                for f in fields
            ):
                row_reasons.append(rule)
        reasons.append(tuple(row_reasons))
    return reasons
