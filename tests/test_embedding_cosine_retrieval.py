"""Synthetic regressions for cosine scores against saved embedding matrices."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.metrics.pairwise import cosine_similarity

from perturb_lm.retrieval.embeddings import load_site_embeddings
from perturb_lm.retrieval.index import load_index_matrix, save_sklearn_index
from perturb_lm.retrieval.search import embedding_retrieval
from perturb_lm.retrieval.text_embeddings import embed_query_text


class EmbeddingCosineRetrievalTests(unittest.TestCase):
    def assert_scores_match_cosine(self, queries, candidates, matrix, index_dir):
        query_vectors = embed_query_text(queries, n_features=matrix.shape[1])
        expected = cosine_similarity(query_vectors, matrix)
        ids = candidates.site_id.to_numpy()
        result = embedding_retrieval(
            queries,
            candidates,
            dataset="synthetic",
            index_dir=index_dir,
            text_embedding_mode="hashing",
            top_k=len(candidates),
        )
        for i, query_id in enumerate(queries.query_id):
            rows = result[result.query_id == query_id]
            order = np.lexsort((ids, -expected[i]))
            self.assertEqual(rows.site_id.tolist(), ids[order].tolist())
            self.assertEqual(rows["rank"].tolist(), list(range(1, len(ids) + 1)))
            np.testing.assert_allclose(
                rows.score.to_numpy(), expected[i, order], atol=1e-12, rtol=0
            )
        return result

    def save_matrix(self, root, matrix, candidates):
        source = root / "source.npz"
        np.savez(source, ids=candidates.site_id.to_numpy(dtype=str), embeddings=matrix)
        # The public loader intentionally supports preserving original magnitudes.
        result = load_site_embeddings(source, candidates, normalize=False)
        np.testing.assert_array_equal(result.embeddings, matrix)
        return save_sklearn_index(result, root / "index", dataset="synthetic")

    def test_nonunit_zero_negative_and_tied_scores_in_current_and_legacy_indices(self):
        queries = pd.DataFrame({"query_id": ["query"], "query_text": ["synthetic"]})
        q = embed_query_text(queries, n_features=2)[0]
        perpendicular = q[::-1]
        matrix = np.vstack(
            [
                100 * (0.6 * q + 0.8 * perpendicular),
                8 * q,
                q,
                np.zeros(2),
                -4 * q,
                perpendicular,
            ]
        )
        candidates = pd.DataFrame(
            {
                "site_id": ["tilted", "010", "001", "zero", "negative", "orthogonal"],
                "perturbation_id": ["a", "b", "c", "d", "e", "f"],
                "perturbation_key": ["a", "b", "c", "d", "e", "f"],
            }
        )
        for legacy in (False, True):
            with self.subTest(legacy=legacy), tempfile.TemporaryDirectory(
                dir=Path.cwd()
            ) as directory:
                saved = self.save_matrix(Path(directory), matrix, candidates)
                if legacy:
                    saved.index_path.unlink()
                    metadata = json.loads(saved.metadata_path.read_text())
                    metadata.pop("index_format")
                    saved.metadata_path.write_text(json.dumps(metadata))
                before = {p.name: p.read_bytes() for p in saved.out_dir.iterdir()}
                observed = self.assert_scores_match_cosine(
                    queries, candidates, matrix, saved.out_dir
                )
                self.assertEqual(
                    observed.site_id.tolist(),
                    ["001", "010", "tilted", "orthogonal", "zero", "negative"],
                )
                np.testing.assert_allclose(
                    observed.score, [1, 1, 0.6, 0, 0, -1], atol=1e-12, rtol=0
                )
                # Scoring is read-only; stored vectors and checksum metadata stay intact.
                np.testing.assert_array_equal(load_index_matrix(saved.out_dir)[0], matrix)
                self.assertEqual(
                    before, {p.name: p.read_bytes() for p in saved.out_dir.iterdir()}
                )

    def test_positive_rescaling_preserves_scores_and_order_for_multiple_queries(self):
        rng = np.random.default_rng(53)
        base = rng.normal(size=(12, 16))
        base /= np.linalg.norm(base, axis=1, keepdims=True)
        scaled = base * rng.uniform(0.05, 1000, size=(12, 1))
        ids = [f"site-{i:02d}" for i in range(len(base))]
        candidates = pd.DataFrame(
            {"site_id": ids, "perturbation_id": ids, "perturbation_key": ids}
        )
        queries = pd.DataFrame(
            {
                "query_id": ["q1", "q2", "q3"],
                "query_text": ["synthetic alpha", "synthetic beta", "unrelated text"],
            }
        )
        results = []
        for matrix in (base, scaled):
            with tempfile.TemporaryDirectory(dir=Path.cwd()) as directory:
                saved = self.save_matrix(Path(directory), matrix, candidates)
                results.append(
                    self.assert_scores_match_cosine(queries, candidates, matrix, saved.out_dir)
                )
        self.assertEqual(results[0].site_id.tolist(), results[1].site_id.tolist())
        np.testing.assert_allclose(results[0].score, results[1].score, atol=1e-12, rtol=0)


if __name__ == "__main__":
    unittest.main()
