"""HTTP service for the search engine (install with ``pip install -e '.[serve]'``).

Endpoints:
  GET  /health                      -> index metadata and status
  POST /search {query, top_k, mode} -> ranked treatments, or 422 if the audit rejects the query
  GET  /treatments/{id}/neighbors   -> morphology neighbours of a treatment
  GET  /treatments/{id}/fingerprint -> compartment x feature-type profile

If the environment variable PERTURB_LM_API_KEY is set, every request except
/health must send it in the X-API-Key header.
"""


import os
from typing import Any

from perturb_lm.search.engine import QueryRejected, SearchEngine


def create_app(engine: SearchEngine):
    from fastapi import Depends, FastAPI, Header, HTTPException
    from pydantic import BaseModel, Field

    app = FastAPI(title="Perturb-LM search", version="0.1")

    class SearchRequest(BaseModel):
        query: str = Field(..., min_length=1, max_length=500)
        top_k: int = Field(10, ge=1, le=100)
        mode: str = Field("morphology", pattern="^(morphology|lexical)$")

    def check_key(x_api_key: str | None = Header(default=None)) -> None:
        expected = os.environ.get("PERTURB_LM_API_KEY")
        if expected and x_api_key != expected:
            raise HTTPException(status_code=401, detail="Missing or invalid API key.")

    @app.get("/health")
    def health() -> dict[str, Any]:
        meta = engine.meta
        return {
            "status": "ok",
            "index_version": meta["version"],
            "label": meta.get("label"),
            "n_treatments": meta["n_treatments"],
            "created_utc": meta["created_utc"],
        }

    @app.post("/search", dependencies=[Depends(check_key)])
    def search(request: SearchRequest) -> dict[str, Any]:
        try:
            results = engine.search(request.query, top_k=request.top_k, mode=request.mode)
        except QueryRejected as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        return {"mode": request.mode, "results": [r.as_dict() for r in results]}

    @app.get("/treatments/{treatment}/neighbors", dependencies=[Depends(check_key)])
    def neighbors(treatment: str, top_k: int = 10) -> dict[str, Any]:
        try:
            return {
                "treatment": treatment,
                "neighbors": [r.as_dict() for r in engine.neighbors(treatment, top_k=top_k)],
            }
        except KeyError as error:
            raise HTTPException(status_code=404, detail="Unknown treatment.") from error

    @app.get("/treatments/{treatment}/fingerprint", dependencies=[Depends(check_key)])
    def fingerprint(treatment: str) -> dict[str, Any]:
        try:
            return {"treatment": treatment, "fingerprint": engine.fingerprint(treatment).to_dict()}
        except KeyError as error:
            raise HTTPException(status_code=404, detail="Unknown treatment.") from error

    return app
