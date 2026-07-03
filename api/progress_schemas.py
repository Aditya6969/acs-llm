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


class TaskProgressDetail(TaskProgressSummary):
    elements: list[ElementProgressOut]
