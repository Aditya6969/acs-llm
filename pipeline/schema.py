"""Structured data contracts produced by the pipeline and consumed by the rest of the app."""
from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field


class ElementKind(str, Enum):
    KNOWLEDGE = "knowledge"
    RISK_MANAGEMENT = "risk_management"
    SKILL = "skill"


class Element(BaseModel):
    code: str  # e.g. "IR.I.A.K1"
    kind: ElementKind
    text: str


class Task(BaseModel):
    code: str  # e.g. "IR.I.A"
    title: str
    references: list[str] = Field(default_factory=list)
    elements: list[Element] = Field(default_factory=list)


class AreaOfOperation(BaseModel):
    code: str  # e.g. "IR.I"
    title: str
    tasks: list[Task] = Field(default_factory=list)


class AcsDocument(BaseModel):
    source_id: str
    title: str
    areas: list[AreaOfOperation] = Field(default_factory=list)


class Chunk(BaseModel):
    id: str
    source_id: str
    doc_title: str
    section_path: list[str] = Field(default_factory=list)
    page_start: int
    page_end: int
    text: str
    related_acs_codes: list[str] = Field(default_factory=list)


class ChunkedDocument(BaseModel):
    source_id: str
    title: str
    chunks: list[Chunk] = Field(default_factory=list)


class KeyPoint(BaseModel):
    """One gradable fact/concept a correct answer must contain, tied to the real
    source chunk it came from (anti-hallucination: the generator rejects any key
    point whose chunk id wasn't actually retrieved for that element)."""

    id: str  # "{question_id}-kp{n}"
    text: str
    source_chunk_id: str


class BankQuestion(BaseModel):
    id: str  # "{element_code}-q{n}"
    element_code: str
    question: str  # oral-exam phrasing; must not leak key-point content
    key_points: list[KeyPoint]
    follow_ups: list[str] = Field(default_factory=list)  # probes for missed points
    difficulty: Literal["basic", "standard", "advanced"]


class QuestionBank(BaseModel):
    source_id: str  # rating, e.g. "acs-8c"
    questions: list[BankQuestion] = Field(default_factory=list)
    # True only for pipeline/placeholder_questions.py output: schema-valid but
    # non-real content (see that module's docstring). Lets verify.py skip the
    # citation-existence check, which placeholders deliberately fail.
    is_placeholder: bool = False


AircraftTopicName = Literal[
    "systems", "limitations", "performance", "weight_balance",
    "normal_procedures", "emergency_procedures",
]


class AircraftTopic(BaseModel):
    """One topic's worth of facts/procedure-steps, restated in the app's own
    words from the aircraft's POH -- never the manual's original prose (see
    pipeline/distill_aircraft.py for why). Nothing here cites a source chunk;
    there's nothing citable to point at."""

    topic: AircraftTopicName
    facts: list[str] = Field(default_factory=list)


class AircraftProfile(BaseModel):
    id: str  # "pa28-181", "pa28-181-g1000"
    display_name: str
    avionics: str
    topics: list[AircraftTopic] = Field(default_factory=list)
