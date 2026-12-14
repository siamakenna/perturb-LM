"""Search engine: leakage-audited natural-language search over a treatment index.

Pipeline for one query:
  1. Audit: reject the query if it contains any identifier from the index's
     identifier universe (token-boundary match, case-insensitive). This is the
     benchmark's information boundary, enforced at request time.
  2. Embed the query with the same frozen encoder the index was built with
     (identity checked at load time).
  3. Map the embedding to morphology space with the stored Bayesian bridge.
  4. Rank treatments by cosine similarity between the predicted morphology and
     each treatment's centroid.
A lexical mode (TF-IDF over permitted treatment text) is available as the
reference the benchmark compares against.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity


class QueryRejected(ValueError):
    """The query contains a prohibited identifier."""


@dataclass
class SearchResult:
    rank: int
    treatment: str
    gene: str
    pert_type: str
    score: float
    n_profiles: int

    def as_dict(self) -> dict[str, Any]:
        return self.__dict__.copy()


def _normalize(text: str) -> str:
    return unicodedata.normalize("NFKC", str(text)).casefold()


class SearchEngine:
    def __init__(
        self,
        index_dir: Path | str,
        encoder: Any,
        encoder_identity: dict[str, Any] | None = None,
        *,
        log_path: Path | str | None = None,
        log_raw_queries: bool = False,
    ) -> None:
        self.index_dir = Path(index_dir)
        self.meta = json.loads((self.index_dir / "index.json").read_text())
        if encoder_identity is not None and encoder_identity != self.meta["encoder_identity"]:
            raise ValueError("Encoder identity differs from the one used to build the index.")
        self.encoder = encoder
        with np.load(self.index_dir / "index.npz", allow_pickle=False) as data:
            self.arrays = {key: data[key] for key in data.files}
        self.treatments = pd.read_csv(self.index_dir / "treatments.csv", keep_default_na=False)
        centroids = self.arrays["centroids"]
        norms = np.linalg.norm(centroids, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        self._units = centroids / norms
        self._prohibited = [
            re.compile(r"(?<!\w)" + re.escape(_normalize(v)) + r"(?!\w)")
            for v in json.loads((self.index_dir / "prohibited_identifiers.json").read_text())
        ]
        self._tfidf = TfidfVectorizer(lowercase=True, ngram_range=(1, 2))
        self._tfidf_matrix = self._tfidf.fit_transform(
            self.treatments["permitted_text"].astype(str)
        )
        self.log_path = Path(log_path) if log_path else None
        self.log_raw_queries = log_raw_queries

    # -- core ---------------------------------------------------------------
    def audit(self, query: str) -> None:
        text = _normalize(query)
        if not text.strip():
            raise QueryRejected("Empty query.")
        for pattern in self._prohibited:
            if pattern.search(text):
                raise QueryRejected(
                    "Query contains an identifier (treatment, compound, sequence, plate, or well). "
                    "Describe the biology instead."
                )

    def predicted_morphology(self, query: str) -> np.ndarray:
        x = np.asarray(self.encoder.encode([query]), dtype=float)
        return (x - self.arrays["bridge_x_mean"]) @ self.arrays["bridge_coef"] + self.arrays[
            "bridge_y_mean"
        ]

    def search(
        self, query: str, *, top_k: int = 10, mode: str = "morphology"
    ) -> list[SearchResult]:
        started = time.perf_counter()
        try:
            self.audit(query)
        except QueryRejected as error:
            self._log(query, mode, [], started, rejected=str(error))
            raise
        if mode == "morphology":
            scores = cosine_similarity(self.predicted_morphology(query), self._units)[0]
        elif mode == "lexical":
            scores = cosine_similarity(self._tfidf.transform([query]), self._tfidf_matrix)[0]
        else:
            raise ValueError("mode must be 'morphology' or 'lexical'.")
        order = np.argsort(-scores, kind="mergesort")[: max(1, int(top_k))]
        results = [self._result(rank + 1, int(i), float(scores[i])) for rank, i in enumerate(order)]
        self._log(query, mode, results, started)
        return results

    def neighbors(self, treatment: str, *, top_k: int = 10) -> list[SearchResult]:
        """Treatments whose morphology centroids are most similar to this one."""

        matches = np.flatnonzero(self.treatments["treatment"].astype(str).to_numpy() == treatment)
        if len(matches) == 0:
            raise KeyError(treatment)
        scores = self._units @ self._units[matches[0]]
        order = [i for i in np.argsort(-scores, kind="mergesort") if i != matches[0]][:top_k]
        return [self._result(rank + 1, int(i), float(scores[i])) for rank, i in enumerate(order)]

    def fingerprint(self, treatment: str) -> pd.Series:
        """Mean standardized morphology of a treatment by compartment and feature type."""

        matches = np.flatnonzero(self.treatments["treatment"].astype(str).to_numpy() == treatment)
        if len(matches) == 0:
            raise KeyError(treatment)
        values = pd.Series(
            self.arrays["centroids"][matches[0]], index=self.arrays["feature_groups"]
        )
        return values.groupby(level=0).mean().sort_index()

    # -- helpers ------------------------------------------------------------
    def _result(self, rank: int, i: int, score: float) -> SearchResult:
        row = self.treatments.iloc[i]
        return SearchResult(
            rank,
            str(row["treatment"]),
            str(row["gene"]),
            str(row["pert_type"]),
            score,
            int(row["n_profiles"]),
        )

    def _log(self, query, mode, results, started, rejected: str | None = None) -> None:
        if self.log_path is None:
            return
        record = {
            "time": time.time(),
            "query_sha256": hashlib.sha256(query.encode()).hexdigest(),
            "mode": mode,
            "latency_ms": round((time.perf_counter() - started) * 1000, 3),
            "rejected": rejected,
            "top": [r.treatment for r in results[:5]],
        }
        if self.log_raw_queries:
            record["query"] = query
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        with self.log_path.open("a") as handle:
            handle.write(json.dumps(record) + "\n")
