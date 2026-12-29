"""Offline regression coverage for metadata, local paths and byte-range guards."""

import stat
from types import SimpleNamespace

import pandas as pd
import pytest

from perturb_lm.retrieval._paths import _is_link
from perturb_lm.sklearn_api.contracts import RelevanceContract
from perturb_lm.sklearn_api.splits import SplitSpec, candidate_exclusions


@pytest.mark.parametrize("missing", ["ＮＵＬＬ", "ＮａＮ", "＜ＮＡ＞", "Ｎｏｎｅ"])
def test_normalized_missing_biological_values(missing):
    train = pd.DataFrame({"gene": ["A"], "species": ["human"]})
    test = pd.DataFrame({"gene": [missing], "species": ["human"]})
    with pytest.raises(ValueError, match="nonmissing"):
        SplitSpec("held_out_gene").validate(train, test)
    contract = RelevanceContract(
        "test",
        "1",
        "well",
        "exact_gene_context",
        ("gene", "species", "perturbation_type"),
        "synthetic",
    )
    row = pd.Series(
        {
            "dataset": "synthetic",
            "gene": missing,
            "species": "human",
            "perturbation_type": "crispr",
        }
    )
    assert contract.identity(row) is None
    reasons = candidate_exclusions(
        pd.Series({"treatment": "A"}),
        pd.DataFrame({"treatment": [missing]}),
        SplitSpec(exclude=("same_treatment",)),
    )
    assert reasons == [("missing_candidate_treatment", "missing_metadata:same_treatment")]


def test_valid_identity_case_and_leading_zeros_are_preserved():
    spec = SplitSpec("held_out_treatment")
    train = pd.DataFrame({"treatment": ["Ａ01"]})
    spec.validate(train, pd.DataFrame({"treatment": ["a01", "A1"]}))
    with pytest.raises(ValueError, match="leakage"):
        spec.validate(train, pd.DataFrame({"treatment": ["A01"]}))


@pytest.mark.parametrize("attributes, expected", [(0, False), (0x400, True)])
def test_windows_reparse_point_detection(attributes, expected):
    # A Windows junction is not necessarily reported as a POSIX symbolic link.
    path = SimpleNamespace(
        lstat=lambda: SimpleNamespace(st_mode=stat.S_IFDIR, st_file_attributes=attributes)
    )
    assert _is_link(path) is expected
