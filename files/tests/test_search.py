import json

import numpy as np
import pytest

from perturb_lm.demo import DemoTextEncoder, make_demo_profiles, make_demo_world
from perturb_lm.search.engine import QueryRejected, SearchEngine
from perturb_lm.search.index import build_search_index, feature_group


@pytest.fixture(scope="module")
def demo_index(tmp_path_factory):
    world = make_demo_world(n_genes=20, seed=1)
    profiles, features = make_demo_profiles(world, n_features=30, n_plates=6, seed=1)
    encoder = DemoTextEncoder(world)
    out = tmp_path_factory.mktemp("outputs") / "index"
    build_search_index(
        profiles,
        encoder=encoder,
        out_dir=out,
        feature_columns=features,
        encoder_identity={"model_name": "demo", "seed": 1},
        label="SYNTHETIC",
    )
    return out, encoder, profiles


def test_index_files_are_pickle_free_and_described(demo_index):
    out, _, profiles = demo_index
    meta = json.loads((out / "index.json").read_text())
    assert meta["n_treatments"] == profiles["treatment"].nunique()
    with np.load(out / "index.npz", allow_pickle=False) as data:
        assert data["centroids"].shape[0] == meta["n_treatments"]


def test_search_ranks_the_queried_gene_highly(demo_index):
    out, encoder, _ = demo_index
    engine = SearchEngine(out, encoder, {"model_name": "demo", "seed": 1})
    results = engine.search("DEMO003 crispr", top_k=8)
    assert any(r.gene == "DEMO003" for r in results)
    lexical = engine.search("DEMO003 crispr", top_k=4, mode="lexical")
    assert lexical[0].gene == "DEMO003"


def test_identifier_queries_are_rejected_and_logged(demo_index, tmp_path):
    out, encoder, profiles = demo_index
    log = tmp_path / "queries.jsonl"
    engine = SearchEngine(out, encoder, log_path=log)
    treatment = profiles["treatment"].iloc[0]
    with pytest.raises(QueryRejected):
        engine.search(f"cells like {treatment}")
    with pytest.raises(QueryRejected):
        engine.search(profiles["Metadata_broad_sample"].iloc[0].lower())
    engine.search("DEMO001 orf")
    records = [json.loads(line) for line in log.read_text().splitlines()]
    assert records[0]["rejected"] and records[-1]["rejected"] is None
    assert "query" not in records[0]  # raw text not stored by default


def test_encoder_identity_mismatch_is_refused(demo_index):
    out, encoder, _ = demo_index
    with pytest.raises(ValueError, match="identity"):
        SearchEngine(out, encoder, {"model_name": "other"})


def test_neighbors_and_fingerprint(demo_index):
    out, encoder, profiles = demo_index
    engine = SearchEngine(out, encoder)
    treatment = profiles["treatment"].iloc[0]
    neighbors = engine.neighbors(treatment, top_k=5)
    assert len(neighbors) == 5 and all(n.treatment != treatment for n in neighbors)
    fingerprint = engine.fingerprint(treatment)
    assert set(fingerprint.index) <= {
        feature_group(f)
        for f in profiles.columns
        if f.startswith(("Cells_", "Cytoplasm_", "Nuclei_"))
    }


def test_api_endpoints(demo_index, monkeypatch):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from perturb_lm.search.api import create_app

    out, encoder, profiles = demo_index
    client = TestClient(create_app(SearchEngine(out, encoder)))
    assert client.get("/health").json()["status"] == "ok"
    ok = client.post("/search", json={"query": "DEMO002 compound", "top_k": 3})
    assert ok.status_code == 200 and len(ok.json()["results"]) == 3
    leak = client.post("/search", json={"query": profiles["treatment"].iloc[0]})
    assert leak.status_code == 422
    monkeypatch.setenv("PERTURB_LM_API_KEY", "secret")
    assert client.post("/search", json={"query": "DEMO002"}).status_code == 401
    assert (
        client.post(
            "/search", json={"query": "DEMO002"}, headers={"X-API-Key": "secret"}
        ).status_code
        == 200
    )
