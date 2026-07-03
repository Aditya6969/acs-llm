"""Request/response models not already provided by pipeline.schema. ACS browsing
endpoints reuse pipeline.schema's AreaOfOperation/Task/Element directly instead of
duplicating them here."""
from __future__ import annotations

from pydantic import BaseModel, Field


class SearchRequest(BaseModel):
    query: str
    k: int = 5
    source_id: str | None = None


class SearchHit(BaseModel):
    id: str
    text: str
    distance: float
    source_id: str
    doc_title: str
    section_path: str = ""
    page_start: int | None = None
    page_end: int | None = None
    related_acs_codes: str = ""


class SearchResponse(BaseModel):
    query: str
    results: list[SearchHit] = Field(default_factory=list)
