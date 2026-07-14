"""Builds a session's plan of action -- the ordered list of (element, assigned
bank question) the examiner will work through. Mirrors how a real DPE prepares
a written plan of action before the oral: the backend decides coverage and
order; the LLM never picks what to ask.

Returns None for ratings without a generated question bank -- those sessions
keep the pre-bank improvised behavior (api/chat_llm.py's fallback path).
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from api import acs_store, question_store
from api.models import ElementProgress, EvaluationQuality

_DIFFICULTY_PREFERENCE = {
    # best_quality so far -> preferred difficulty order for the next question
    None: ["basic", "standard", "advanced"],
    EvaluationQuality.INCORRECT: ["basic", "standard", "advanced"],
    EvaluationQuality.WEAK: ["basic", "standard", "advanced"],
    EvaluationQuality.ADEQUATE: ["standard", "advanced", "basic"],
    EvaluationQuality.STRONG: ["advanced", "standard", "basic"],
}

_QUALITY_RANK = {
    EvaluationQuality.INCORRECT: 0,
    EvaluationQuality.WEAK: 1,
    EvaluationQuality.ADEQUATE: 2,
    EvaluationQuality.STRONG: 3,
}

_EPOCH = datetime.min.replace(tzinfo=timezone.utc)


def build_plan(db: Session, user_id: uuid.UUID, task_code: str) -> list[dict] | None:
    task = acs_store.get_task(task_code)
    rating = acs_store.get_rating_for_task(task_code)
    if task is None or rating is None or not question_store.has_bank(rating["id"]):
        return None

    rows = {
        row.element_code: row
        for row in db.query(ElementProgress).filter(
            ElementProgress.user_id == user_id, ElementProgress.task_code == task_code
        )
    }

    def order_key(element):
        row = rows.get(element.code)
        if row is None:
            return (0, 0, _EPOCH)  # never touched: first, in ACS order (stable sort)
        return (1, _QUALITY_RANK[row.best_quality], row.updated_at or _EPOCH)

    plan = _plan_for_elements(sorted(task.elements, key=order_key), rows)
    return plan or None


def _plan_for_elements(elements, rows: dict) -> list[dict]:
    plan: list[dict] = []
    for element in elements:
        candidates = question_store.questions_for_element(element.code)
        if not candidates:
            continue  # bank coverage is verified at build time; stay safe at runtime
        row = rows.get(element.code)
        preference = _DIFFICULTY_PREFERENCE[row.best_quality if row else None]
        candidates = sorted(candidates, key=lambda q: preference.index(q.difficulty))
        # Rotate within the preferred difficulty so repeat sessions see variety.
        pool = [q for q in candidates if q.difficulty == candidates[0].difficulty]
        times = row.times_addressed if row else 0
        chosen = pool[times % len(pool)]
        plan.append({"element_code": element.code, "question_id": chosen.id})
    return plan


MOCK_ORAL_ELEMENTS_PER_TASK = 3


def build_mock_oral_plan(db: Session, user_id: uuid.UUID, task_code: str) -> list[dict] | None:
    """Plan of action for a full simulated oral, the way a DPE prepares one:
    every Area of Operation of the rating is represented. Within each area we
    pick the student's weakest task (readiness-wise) and its weakest few
    elements -- weighted sampling toward weak areas, like a real examiner
    probing where the applicant looks shakiest. task_code identifies the rating
    (any task of it); ratings without a bank return None."""
    rating = acs_store.get_rating_for_task(task_code)
    if rating is None or not question_store.has_bank(rating["id"]):
        return None

    rows = {
        row.element_code: row
        for row in db.query(ElementProgress).filter(ElementProgress.user_id == user_id)
    }

    def element_key(element):
        row = rows.get(element.code)
        if row is None:
            return (0, 0, _EPOCH)
        return (1, _QUALITY_RANK[row.best_quality], row.updated_at or _EPOCH)

    def task_weakness(task):
        # Lower = weaker: mean quality rank across elements (untouched counts 0).
        ranks = [
            _QUALITY_RANK[rows[e.code].best_quality] if e.code in rows else 0
            for e in task.elements
        ]
        return sum(ranks) / len(ranks) if ranks else 0

    plan: list[dict] = []
    for area in acs_store.get_areas(rating["id"]) or []:
        if not area.tasks:
            continue
        task = min(area.tasks, key=task_weakness)
        weakest = sorted(task.elements, key=element_key)[:MOCK_ORAL_ELEMENTS_PER_TASK]
        # Restore ACS order within the picked elements so the oral flows naturally.
        picked_codes = {e.code for e in weakest}
        ordered = [e for e in task.elements if e.code in picked_codes]
        plan.extend(_plan_for_elements(ordered, rows))

    return plan or None
