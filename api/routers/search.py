from __future__ import annotations

from fastapi import APIRouter

from api.schemas import SearchHit, SearchRequest, SearchResponse
from pipeline import embed as embed_mod

router = APIRouter(tags=["search"])


@router.post("/search", response_model=SearchResponse)
def search(request: SearchRequest):
    hits = embed_mod.query(request.query, k=request.k, source_id=request.source_id)
    results = [
        SearchHit(
            id=hit["id"],
            text=hit["text"],
            distance=hit["distance"],
            source_id=hit["metadata"].get("source_id", ""),
            doc_title=hit["metadata"].get("doc_title", ""),
            section_path=hit["metadata"].get("section_path", ""),
            page_start=hit["metadata"].get("page_start"),
            page_end=hit["metadata"].get("page_end"),
            related_acs_codes=hit["metadata"].get("related_acs_codes", ""),
        )
        for hit in hits
    ]
    return SearchResponse(query=request.query, results=results)
