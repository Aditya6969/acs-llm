"""Turns record_progress tool payloads (api/chat_llm.py) into ElementProgress rows,
and derives task-level readiness from them.

Readiness formula (supersedes the MVP coverage formula; resolves product.md's
open decisions #7/#8):

    element_score = base * recency_factor
    task_readiness_pct = mean(element_score over ALL of the task's elements) * 100

where base is:
  - points_hit / points_total when rubric-point results exist (plan sessions
    grading against the question bank's key points -- the richest signal);
  - else 1.0 if best-ever quality is strong/adequate, 0.0 otherwise (the
    original coverage rule, still used for pre-bank rows and improvised
    sessions);

and recency_factor decays stale knowledge: 1.0 within 30 days of the last
attempt, linearly down to a 0.5 floor at 90+ days. Best-ever (not most-recent)
results drive `base`, so one off day doesn't erase demonstrated knowledge --
staleness only ever halves it.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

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

RECENCY_FULL_DAYS = 30
RECENCY_FLOOR_DAYS = 90
RECENCY_FLOOR = 0.5


def _recency_factor(updated_at: datetime | None, now: datetime | None = None) -> float:
    if updated_at is None:
        return 1.0
    if updated_at.tzinfo is None:  # SQLite in tests stores naive datetimes
        updated_at = updated_at.replace(tzinfo=timezone.utc)
    now = now or datetime.now(timezone.utc)
    age_days = (now - updated_at).total_seconds() / 86400
    if age_days <= RECENCY_FULL_DAYS:
        return 1.0
    if age_days >= RECENCY_FLOOR_DAYS:
        return RECENCY_FLOOR
    span = RECENCY_FLOOR_DAYS - RECENCY_FULL_DAYS
    return 1.0 - (1.0 - RECENCY_FLOOR) * (age_days - RECENCY_FULL_DAYS) / span


def element_score(row: ElementProgress | None) -> float:
    """0..1 readiness for one element (0 when never addressed)."""
    if row is None:
        return 0.0
    if row.points_total:
        base = (row.points_hit or 0) / row.points_total
    else:
        base = 1.0 if row.best_quality in GOOD_QUALITIES else 0.0
    return base * _recency_factor(row.updated_at)


def apply_evaluation(db: Session, user_id: uuid.UUID, task_code: str, evaluation: dict) -> dict:
    """Upserts ElementProgress rows for this evaluation, then returns the task's
    updated task_progress() snapshot (saves the caller a second query)."""
    overall_quality = EvaluationQuality(evaluation["overall_quality"])

    # Rubric-point results (plan sessions): the assigned question targets one
    # element, so the point counts apply to every element this evaluation
    # addressed (normally exactly one).
    hit = len(evaluation.get("key_points_hit") or [])
    missed = len(evaluation.get("key_points_missed") or [])
    total = hit + missed
    missed_concepts = evaluation.get("missed_concepts") or []

    for entry in evaluation.get("elements_addressed", []):
        element_code = entry["element_code"]
        demonstrated = entry.get("demonstrated", False)
        # An addressed-but-not-demonstrated element is treated as weak regardless of
        # the answer's overall quality -- the student didn't show understanding of it.
        quality = overall_quality if demonstrated else EvaluationQuality.WEAK

        # Derive the element's own task from its code ("IR.I.A.K1" -> "IR.I.A"):
        # mock-oral sessions span many tasks, so the session's task_code isn't
        # necessarily the right bucket for this element.
        derived = ".".join(element_code.split(".")[:3])
        element_task_code = derived if acs_store.get_task(derived) is not None else task_code

        row = (
            db.query(ElementProgress)
            .filter(ElementProgress.user_id == user_id, ElementProgress.element_code == element_code)
            .first()
        )
        if row is None:
            row = ElementProgress(
                user_id=user_id,
                element_code=element_code,
                task_code=element_task_code,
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

        row.last_missed_concepts = missed_concepts
        if total:
            # Keep the best-ever ratio (same philosophy as best_quality).
            old_ratio = (row.points_hit / row.points_total) if row.points_total else -1.0
            if hit / total > old_ratio:
                row.points_hit = hit
                row.points_total = total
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
    score_sum = sum(element_score(rows.get(e.code)) for e in task.elements)
    touched = sum(1 for e in task.elements if e.code in rows)

    return {
        "task_code": task.code,
        "task_title": task.title,
        "progress_pct": round(score_sum / total * 100, 1) if total else 0.0,
        "elements_touched": touched,
        "elements_total": total,
        "elements": [
            {
                "element_code": e.code,
                "kind": e.kind.value,
                "best_quality": rows[e.code].best_quality.value if e.code in rows else None,
                "last_quality": rows[e.code].last_quality.value if e.code in rows else None,
                "times_addressed": rows[e.code].times_addressed if e.code in rows else 0,
                "score": round(element_score(rows.get(e.code)), 3),
                "points_hit": rows[e.code].points_hit if e.code in rows else None,
                "points_total": rows[e.code].points_total if e.code in rows else None,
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


def review_queue(db: Session, user_id: uuid.UUID, limit: int = 20) -> list[dict]:
    """Touched elements that still need work, worst-first: anything scoring
    below full credit, with the missed concepts from the latest attempt."""
    rows = db.query(ElementProgress).filter(ElementProgress.user_id == user_id).all()
    entries = []
    for row in rows:
        score = element_score(row)
        if score >= 0.999:
            continue
        element = acs_store.get_element(row.element_code)
        task = acs_store.get_task(row.task_code)
        entries.append(
            {
                "element_code": row.element_code,
                "element_text": element.text if element else "",
                "kind": element.kind.value if element else None,
                "task_code": row.task_code,
                "task_title": task.title if task else "",
                "score": round(score, 3),
                "best_quality": row.best_quality.value,
                "last_quality": row.last_quality.value,
                "missed_concepts": row.last_missed_concepts or [],
                "times_addressed": row.times_addressed,
            }
        )
    entries.sort(key=lambda e: e["score"])
    return entries[:limit]


def next_task(db: Session, user_id: uuid.UUID) -> dict | None:
    """Recommended next task: the lowest-readiness task in the rating the
    student most recently worked in (or the first rating if they haven't
    started anywhere)."""
    latest = (
        db.query(ElementProgress)
        .filter(ElementProgress.user_id == user_id)
        .order_by(ElementProgress.updated_at.desc())
        .first()
    )
    if latest is not None:
        rating = acs_store.get_rating_for_task(latest.task_code)
    else:
        ratings = acs_store.get_ratings()
        rating = ratings[0] if ratings else None
    if rating is None:
        return None

    areas = acs_store.get_areas(rating["id"]) or []
    best = None
    for area in areas:
        for task in area.tasks:
            summary = task_progress(db, user_id, task.code)
            if best is None or summary["progress_pct"] < best["progress_pct"]:
                best = summary
    if best is None:
        return None
    del best["elements"]
    best["rating_id"] = rating["id"]
    best["rating_title"] = rating["title"]
    return best
