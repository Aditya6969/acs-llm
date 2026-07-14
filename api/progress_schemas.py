from __future__ import annotations

from pydantic import BaseModel


class TaskProgressSummary(BaseModel):
    task_code: str
    task_title: str
    progress_pct: float
    elements_touched: int
    elements_total: int


class ElementProgressOut(BaseModel):
    element_code: str
    kind: str
    best_quality: str | None
    last_quality: str | None
    times_addressed: int
    score: float = 0.0
    points_hit: int | None = None
    points_total: int | None = None


class TaskProgressDetail(TaskProgressSummary):
    elements: list[ElementProgressOut]


class ReviewQueueEntry(BaseModel):
    element_code: str
    element_text: str
    kind: str | None
    task_code: str
    task_title: str
    score: float
    best_quality: str
    last_quality: str
    missed_concepts: list[str]
    times_addressed: int


class NextTaskOut(TaskProgressSummary):
    rating_id: str
    rating_title: str
