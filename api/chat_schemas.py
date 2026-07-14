from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel

from api.models import MessageRole, SessionMode


class CreateSessionRequest(BaseModel):
    task_code: str
    mode: SessionMode = SessionMode.TUTOR


class ChatSessionOut(BaseModel):
    id: uuid.UUID
    task_code: str
    mode: SessionMode
    created_at: datetime
    updated_at: datetime
    ended_at: datetime | None = None

    model_config = {"from_attributes": True}


class CreateMessageRequest(BaseModel):
    content: str


class RespondRequest(BaseModel):
    content: str | None = None


class ChatMessageOut(BaseModel):
    id: uuid.UUID
    role: MessageRole
    content: str
    evaluation: dict | None = None
    sources: list[dict] | None = None
    created_at: datetime

    model_config = {"from_attributes": True}


class ChatSessionDetailOut(ChatSessionOut):
    messages: list[ChatMessageOut] = []
    # Plan of action (null for pre-bank sessions / ratings without a bank).
    # Contains element codes + bank question ids only -- never answer content.
    plan: list[dict] | None = None
    plan_index: int = 0
