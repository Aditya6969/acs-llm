from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from api import acs_store, chat_llm, progress_service
from api.auth import get_current_user
from api.chat_schemas import (
    ChatMessageOut,
    ChatSessionDetailOut,
    ChatSessionOut,
    CreateMessageRequest,
    CreateSessionRequest,
    RespondRequest,
)
from api.db import get_db
from api.models import ChatMessage, ChatSession, MessageRole, SessionMode, User

router = APIRouter(prefix="/chat", tags=["chat"])


def _get_owned_session(session_id: uuid.UUID, user: User, db: Session) -> ChatSession:
    session = (
        db.query(ChatSession)
        .filter(ChatSession.id == session_id, ChatSession.user_id == user.id)
        .first()
    )
    if session is None:
        raise HTTPException(status_code=404, detail="Chat session not found")
    return session


@router.post("/sessions", response_model=ChatSessionOut)
def create_session(
    request: CreateSessionRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if acs_store.get_task(request.task_code) is None:
        raise HTTPException(status_code=404, detail=f"Unknown ACS task code: {request.task_code}")

    session = ChatSession(user_id=user.id, task_code=request.task_code, mode=request.mode)
    db.add(session)
    db.commit()
    db.refresh(session)
    return session


@router.get("/sessions", response_model=list[ChatSessionOut])
def list_sessions(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return db.query(ChatSession).filter(ChatSession.user_id == user.id).order_by(ChatSession.created_at.desc()).all()


@router.get("/sessions/{session_id}", response_model=ChatSessionDetailOut)
def get_session(session_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return _get_owned_session(session_id, user, db)


@router.post("/sessions/{session_id}/messages", response_model=ChatMessageOut)
def post_message(
    session_id: uuid.UUID,
    request: CreateMessageRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    session = _get_owned_session(session_id, user, db)
    message = ChatMessage(session_id=session.id, role=MessageRole.USER, content=request.content)
    db.add(message)
    db.commit()
    db.refresh(message)
    return message


@router.get("/sessions/{session_id}/messages", response_model=list[ChatMessageOut])
def list_messages(session_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    session = _get_owned_session(session_id, user, db)
    return session.messages


@router.delete("/sessions/{session_id}", status_code=204)
def delete_session(session_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    session = _get_owned_session(session_id, user, db)
    db.query(ChatMessage).filter(ChatMessage.session_id == session.id).delete()
    db.delete(session)
    db.commit()


@router.post("/sessions/{session_id}/end", response_model=ChatSessionOut)
def end_session(session_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    session = _get_owned_session(session_id, user, db)
    if session.ended_at is None:
        session.ended_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(session)
    return session


@router.post("/sessions/{session_id}/respond")
def respond(
    session_id: uuid.UUID,
    request: RespondRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Streams the AI's next turn (SSE). Body content omitted/empty -> the session's
    opening question. Otherwise: evaluates `content` as the student's answer, then
    asks a follow-up or moves to the next element. See api/chat_llm.py for the
    streaming-text + record_progress-tool design.

    The final "done" event carries a live task_progress snapshot and a
    session_complete flag so the frontend can update its progress bar and show a
    completion banner without a follow-up fetch. Reaching 100% auto-ends the
    session (ended_at set here, same as POST .../end)."""
    session = _get_owned_session(session_id, user, db)
    if session.ended_at is not None:
        raise HTTPException(status_code=409, detail="This session has already ended")
    user_content = request.content or None

    def event_stream():
        turn = chat_llm.stream_turn(session, user_content)
        full_text, evaluation, sources = "", None, []
        try:
            while True:
                chunk = next(turn)
                yield f"data: {json.dumps({'type': 'delta', 'text': chunk})}\n\n"
        except StopIteration as stop:
            full_text, evaluation, sources = stop.value

        if user_content:
            db.add(ChatMessage(session_id=session.id, role=MessageRole.USER, content=user_content))

        assistant_message = ChatMessage(
            session_id=session.id,
            role=MessageRole.ASSISTANT,
            content=full_text,
            evaluation=evaluation,
            sources=sources,
        )
        db.add(assistant_message)
        db.commit()
        db.refresh(assistant_message)

        task_progress = None
        session_complete = False
        if evaluation:
            task_progress = progress_service.apply_evaluation(db, user.id, session.task_code, evaluation)
            # Tutor sessions auto-end once every element is "good"; checkride sessions
            # auto-end once every element has been addressed at all (pass or fail --
            # a fail shouldn't count toward "good" and leave the session hanging open).
            if session.mode == SessionMode.CHECKRIDE:
                complete = task_progress["elements_touched"] >= task_progress["elements_total"]
            else:
                complete = task_progress["progress_pct"] >= 100.0
            if complete:
                session.ended_at = datetime.now(timezone.utc)
                db.commit()
                session_complete = True

        yield (
            "data: "
            + json.dumps(
                {
                    "type": "done",
                    "message_id": str(assistant_message.id),
                    "evaluation": evaluation,
                    "checkride_result": evaluation.get("checkride_result") if evaluation else None,
                    "sources": sources,
                    "task_progress": (
                        {
                            "progress_pct": task_progress["progress_pct"],
                            "elements_touched": task_progress["elements_touched"],
                            "elements_total": task_progress["elements_total"],
                        }
                        if task_progress
                        else None
                    ),
                    "session_complete": session_complete,
                }
            )
            + "\n\n"
        )

    return StreamingResponse(event_stream(), media_type="text/event-stream")
