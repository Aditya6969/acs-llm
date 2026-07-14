"""Turns record_progress tool payloads (api/chat_llm.py) into ElementProgress rows,
and derives the MVP task-level progress percentage from them.

Progress formula (explicit MVP choice -- product.md flags the real formula as an
open decision, to "eventually include performance quality, recency, repeated
success, difficulty, and coverage"): coverage-of-elements weighted by the BEST
quality ever achieved on each one --

    progress_pct = (# elements whose best-ever grade is strong/adequate) / (total elements in task) * 100

Using best-ever rather than most-recent means one off day doesn't erase credit for
an element the student has genuinely demonstrated before (closer to product.md's
"repeated success" hint). `last_quality` is still tracked and surfaced in the UI for
"what did they just do" context, but doesn't drive the percentage.

Recency and difficulty weighting are still explicitly deferred.
"""
from __future__ import annotations

import uuid

from sqlalchemy.orm import Session

from api import acs_store
from api.models import ElementProgress, EvaluationQuality

GOOD_QUALITIES = {EvaluationQuality.STRONG, EvaluationQuality.ADEQUATE}
QUALITY_RANK = {
    EvaluationQuality.INCORRECT: 0,
    EvaluationQuality.WEAK: 1,
    EvaluationQuality.ADEQUATE: 2,
    EvaluationQuality.STRONG: 3,
}


def apply_evaluation(db: Session, user_id: uuid.UUID, task_code: str, evaluation: dict) -> dict:
    """Upserts ElementProgress rows for this evaluation, then returns the task's
    updated task_progress() snapshot (saves the caller a second query)."""
    overall_quality = EvaluationQuality(evaluation["overall_quality"])

    for entry in evaluation.get("elements_addressed", []):
        element_code = entry["element_code"]
        demonstrated = entry.get("demonstrated", False)
        # An addressed-but-not-demonstrated element is treated as weak regardless of
        # the answer's overall quality -- the student didn't show understanding of it.
        quality = overall_quality if demonstrated else EvaluationQuality.WEAK

        row = (
            db.query(ElementProgress)
            .filter(ElementProgress.user_id == user_id, ElementProgress.element_code == element_code)
            .first()
        )
        if row is None:
            row = ElementProgress(
                user_id=user_id,
                element_code=element_code,
                task_code=task_code,
                last_quality=quality,
                best_quality=quality,
                times_addressed=1,
            )
            db.add(row)
        else:
            row.last_quality = quality
            if QUALITY_RANK[quality] > QUALITY_RANK[row.best_quality]:
                row.best_quality = quality
            row.times_addressed += 1
    db.commit()

    return task_progress(db, user_id, task_code)


def task_progress(db: Session, user_id: uuid.UUID, task_code: str) -> dict:
    task = acs_store.get_task(task_code)
    if task is None:
        raise ValueError(f"Unknown ACS task code: {task_code}")

    rows = {
        row.element_code: row
        for row in db.query(ElementProgress).filter(
            ElementProgress.user_id == user_id, ElementProgress.task_code == task_code
        )
    }
    total = len(task.elements)
    good = sum(1 for e in task.elements if e.code in rows and rows[e.code].best_quality in GOOD_QUALITIES)
    touched = sum(1 for e in task.elements if e.code in rows)

    return {
        "task_code": task.code,
        "task_title": task.title,
        "progress_pct": round(good / total * 100, 1) if total else 0.0,
        "elements_touched": touched,
        "elements_total": total,
        "elements": [
            {
                "element_code": e.code,
                "kind": e.kind.value,
                "best_quality": rows[e.code].best_quality.value if e.code in rows else None,
                "last_quality": rows[e.code].last_quality.value if e.code in rows else None,
                "times_addressed": rows[e.code].times_addressed if e.code in rows else 0,
            }
            for e in task.elements
        ],
    }


def all_task_progress(db: Session, user_id: uuid.UUID) -> list[dict]:
    results = []
    for area in acs_store.iter_all_areas():
        for task in area.tasks:
            summary = task_progress(db, user_id, task.code)
            del summary["elements"]
            results.append(summary)
    return results
