"""SQLAlchemy ORM models for the app's user-facing state (accounts, chat sessions
and messages). The ACS corpus itself stays out of the database -- it's static
reference data served from data/processed/ via api/acs_store.py."""
from __future__ import annotations

import enum
import uuid
from datetime import datetime

from sqlalchemy import DateTime, Enum, ForeignKey, Integer, JSON, String, Text, UniqueConstraint, Uuid, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    clerk_user_id: Mapped[str] = mapped_column(String, unique=True, index=True)
    email: Mapped[str] = mapped_column(String)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # Null = never chosen (frontend gates to the picker before dashboard); the
    # literal string "none" = explicitly opted out of aircraft-specific grounding.
    # Otherwise an api.aircraft_store profile id (e.g. "pa28-181-g1000").
    aircraft_profile_id: Mapped[str | None] = mapped_column(String, nullable=True)

    sessions: Mapped[list["ChatSession"]] = relationship(back_populates="user")


class MessageRole(str, enum.Enum):
    USER = "user"
    ASSISTANT = "assistant"


class SessionMode(str, enum.Enum):
    TUTOR = "tutor"
    CHECKRIDE = "checkride"
    # Full simulated oral: a plan of action spanning every Area of Operation of
    # the rating (not one task), checkride-strict grading, scenario-framed.
    MOCK_ORAL = "mock_oral"


class ChatSession(Base):
    __tablename__ = "chat_sessions"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    # References an ACS task code (e.g. "IR.III.B") from the static corpus, validated
    # against api.acs_store at creation time -- not a DB foreign key, since the ACS
    # tree isn't stored in Postgres.
    task_code: Mapped[str] = mapped_column(String)
    mode: Mapped[SessionMode] = mapped_column(Enum(SessionMode), default=SessionMode.TUTOR)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    # Set when the student explicitly ends the session (POST .../end) or the task
    # reaches 100% progress (auto-terminated in POST .../respond). Null = still open.
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Plan of action: ordered [{element_code, question_id}, ...] built at session
    # creation from the rating's question bank (api/session_plan.py). Null = no
    # bank for this rating; the session runs the older improvised-question flow.
    plan: Mapped[list | None] = mapped_column(JSON, nullable=True)
    plan_index: Mapped[int] = mapped_column(Integer, default=0)

    user: Mapped[User] = relationship(back_populates="sessions")
    messages: Mapped[list["ChatMessage"]] = relationship(
        back_populates="session", order_by="ChatMessage.created_at"
    )


class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("chat_sessions.id"), index=True)
    role: Mapped[MessageRole] = mapped_column(Enum(MessageRole))
    content: Mapped[str] = mapped_column(Text)
    # Raw record_progress tool payload, present only on assistant messages that
    # evaluated a student answer (not on opening questions). See api/chat_llm.py.
    evaluation: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # Resolved cite_sources tool output: [{source_id, doc_title, section_path,
    # page_start, page_end, url, locator}, ...]. Present on any assistant message
    # that cited reference material (may be an empty list). See api/chat_llm.py.
    sources: Mapped[list | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    session: Mapped[ChatSession] = relationship(back_populates="messages")


class EvaluationQuality(str, enum.Enum):
    STRONG = "strong"
    ADEQUATE = "adequate"
    WEAK = "weak"
    INCORRECT = "incorrect"


class ElementProgress(Base):
    """Per-user rollup of the most recent evaluation for each ACS element the
    student has actually been asked about. GET /progress/tasks derives the
    task-level progress percentage from these rows (see api/routers/progress.py)."""

    __tablename__ = "element_progress"
    __table_args__ = (UniqueConstraint("user_id", "element_code", name="uq_element_progress_user_element"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    element_code: Mapped[str] = mapped_column(String, index=True)
    task_code: Mapped[str] = mapped_column(String, index=True)
    last_quality: Mapped[EvaluationQuality] = mapped_column(Enum(EvaluationQuality))
    # Highest quality ever recorded for this element -- drives the progress
    # percentage (see progress_service.QUALITY_RANK); last_quality is kept for
    # "what did they just do" context in the UI.
    best_quality: Mapped[EvaluationQuality] = mapped_column(Enum(EvaluationQuality))
    times_addressed: Mapped[int] = mapped_column(Integer, default=1)
    # Rubric-point results from plan sessions: the best key-point ratio ever
    # achieved on this element (null until a bank question has been graded).
    points_hit: Mapped[int | None] = mapped_column(Integer, nullable=True)
    points_total: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # missed_concepts from the most recent evaluation -- feeds the review queue.
    last_missed_concepts: Mapped[list | None] = mapped_column(JSON, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
