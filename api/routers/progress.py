from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from api import progress_service
from api.auth import get_current_user
from api.db import get_db
from api.models import User
from api.progress_schemas import NextTaskOut, ReviewQueueEntry, TaskProgressDetail, TaskProgressSummary

router = APIRouter(prefix="/progress", tags=["progress"])


@router.get("/tasks", response_model=list[TaskProgressSummary])
def list_task_progress(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return progress_service.all_task_progress(db, user.id)


@router.get("/review-queue", response_model=list[ReviewQueueEntry])
def get_review_queue(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return progress_service.review_queue(db, user.id)


@router.get("/next", response_model=NextTaskOut | None)
def get_next_task(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return progress_service.next_task(db, user.id)


@router.get("/tasks/{task_code}", response_model=TaskProgressDetail)
def get_task_progress(task_code: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    try:
        return progress_service.task_progress(db, user.id, task_code)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
