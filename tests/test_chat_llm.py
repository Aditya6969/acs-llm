"""Unit tests for api/chat_llm.py. The Anthropic client and system-prompt/context
building are mocked out so these run fully offline -- no live API calls."""
from __future__ import annotations

import os
import uuid
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from api import chat_llm
from api.models import ChatMessage, ChatSession, MessageRole


def _fake_session(messages: list[tuple[MessageRole, str]]) -> ChatSession:
    session = ChatSession(id=uuid.uuid4(), user_id=uuid.uuid4(), task_code="IR.I.A")
    session.messages = [ChatMessage(role=role, content=content) for role, content in messages]
    return session


@pytest.mark.parametrize(
    "task_code,expected_label",
    [
        ("PA.I.A", "private pilot applicant"),
        ("IR.I.A", "instrument rating student"),
        ("CA.I.A", "commercial pilot applicant"),
        ("XX.I.A", "pilot certification student"),  # unknown rating falls back
    ],
)
def test_system_prompt_student_label_matches_rating(task_code, expected_label):
    session = ChatSession(id=uuid.uuid4(), user_id=uuid.uuid4(), task_code=task_code)
    session.messages = []
    prompt = chat_llm._system_prompt(session, "CTX")
    assert expected_label in prompt


def test_to_api_messages_includes_history_then_new_message():
    session = _fake_session([(MessageRole.ASSISTANT, "What are your certification requirements?")])
    result = chat_llm._to_api_messages(session, "I need a current medical and BasicMed or a class 3.")

    assert result == [
        {"role": "assistant", "content": "What are your certification requirements?"},
        {"role": "user", "content": "I need a current medical and BasicMed or a class 3."},
    ]


def test_to_api_messages_empty_session_defaults_to_kickoff():
    session = _fake_session([])
    result = chat_llm._to_api_messages(session, None)
    assert result == [{"role": "user", "content": "Begin the session with your first question."}]


class _FakeTextStream:
    def __init__(self, chunks: list[str]):
        self._chunks = chunks

    def __iter__(self):
        return iter(self._chunks)


class _FakeStream:
    def __init__(self, chunks: list[str], final_message):
        self.text_stream = _FakeTextStream(chunks)
        self._final_message = final_message

    def get_final_message(self):
        return self._final_message


_FAKE_SOURCE_MAP = {
    "S1": {
        "source_id": "ifh-15b",
        "doc_title": "Instrument Flying Handbook (FAA-H-8083-15B)",
        "section_path": "Chapter 5",
        "page_start": 5,
        "page_end": 6,
        "url": "https://example.com/ifh.pdf#page=5",
        "locator": "Some locator text.",
    }
}


def test_stream_turn_yields_deltas_and_parses_record_progress(monkeypatch):
    monkeypatch.setattr(chat_llm, "build_context", lambda task_code: ("MOCKED CONTEXT", _FAKE_SOURCE_MAP))

    final_message = SimpleNamespace(
        content=[
            SimpleNamespace(type="text", text="Good answer, but you missed BasicMed limitations."),
            SimpleNamespace(
                type="tool_use",
                name="record_progress",
                input={
                    "elements_addressed": [{"element_code": "IR.I.A.K1", "demonstrated": True}],
                    "overall_quality": "adequate",
                    "missed_concepts": ["BasicMed altitude/passenger limits"],
                },
            ),
            SimpleNamespace(type="tool_use", name="cite_sources", input={"tags": ["S1"]}),
        ]
    )

    @contextmanager
    def fake_stream(**kwargs):
        assert "MOCKED CONTEXT" in kwargs["system"]
        assert kwargs["tools"][0]["name"] == "record_progress"
        assert kwargs["tools"][1]["name"] == "cite_sources"
        yield _FakeStream(["Good answer, ", "but you missed BasicMed limitations."], final_message)

    fake_client = SimpleNamespace(messages=SimpleNamespace(stream=fake_stream))
    monkeypatch.setattr(chat_llm, "_get_client", lambda: fake_client)

    session = _fake_session([(MessageRole.ASSISTANT, "What are your certification requirements?")])

    gen = chat_llm.stream_turn(session, "I need a class 3 medical.")
    chunks = []
    try:
        while True:
            chunks.append(next(gen))
    except StopIteration as stop:
        full_text, evaluation, sources = stop.value

    assert chunks == ["Good answer, ", "but you missed BasicMed limitations."]
    assert full_text == "Good answer, but you missed BasicMed limitations."
    assert evaluation == {
        "elements_addressed": [{"element_code": "IR.I.A.K1", "demonstrated": True}],
        "overall_quality": "adequate",
        "missed_concepts": ["BasicMed altitude/passenger limits"],
    }
    assert sources == [_FAKE_SOURCE_MAP["S1"]]


def test_stream_turn_no_evaluation_on_opening_question(monkeypatch):
    monkeypatch.setattr(chat_llm, "build_context", lambda task_code: ("MOCKED CONTEXT", {}))

    final_message = SimpleNamespace(
        content=[
            SimpleNamespace(type="text", text="What are your certification requirements?"),
            SimpleNamespace(type="tool_use", name="cite_sources", input={"tags": []}),
        ]
    )

    @contextmanager
    def fake_stream(**kwargs):
        yield _FakeStream(["What are your certification requirements?"], final_message)

    fake_client = SimpleNamespace(messages=SimpleNamespace(stream=fake_stream))
    monkeypatch.setattr(chat_llm, "_get_client", lambda: fake_client)

    session = _fake_session([])
    gen = chat_llm.stream_turn(session, None)
    try:
        while True:
            next(gen)
    except StopIteration as stop:
        full_text, evaluation, sources = stop.value

    assert full_text == "What are your certification requirements?"
    assert evaluation is None
    assert sources == []


def _fake_evaluation(element_code: str, quality: str) -> dict:
    return {
        "elements_addressed": [{"element_code": element_code, "demonstrated": quality in ("strong", "adequate")}],
        "overall_quality": quality,
        "missed_concepts": [],
    }


def _graded_message(element_code: str, quality: str) -> ChatMessage:
    return ChatMessage(role=MessageRole.ASSISTANT, content="feedback", evaluation=_fake_evaluation(element_code, quality))


def test_attempt_context_empty_with_no_prior_evaluations():
    session = _fake_session([(MessageRole.ASSISTANT, "What are your certification requirements?")])
    assert chat_llm._attempt_context(session) == ""


def test_attempt_context_empty_on_first_attempt():
    session = _fake_session([])
    session.messages = [_graded_message("IR.I.A.K1", "weak")]
    assert chat_llm._attempt_context(session) == ""


def test_attempt_context_reports_repeated_attempts():
    session = _fake_session([])
    session.messages = [
        _graded_message("IR.I.A.K1", "weak"),
        _graded_message("IR.I.A.K1", "weak"),
    ]
    context = chat_llm._attempt_context(session)
    assert "IR.I.A.K1" in context
    assert "attempted 2 time(s)" in context
    assert "weak, weak" in context


def test_source_url_appends_page_anchor_for_pdf_sources():
    url = chat_llm._source_url("ifh-15b", page_start=42, section_path="Chapter 5")
    assert url is not None
    assert url.endswith("#page=42")
    assert url.startswith("https://www.faa.gov")


def test_source_url_builds_friendly_ecfr_link():
    url = chat_llm._source_url("cfr-61", page_start=0, section_path="\xa7 61.57 Recent flight experience.")
    assert url == "https://www.ecfr.gov/current/title-14/part-61/section-61.57"


def test_source_url_falls_back_when_ecfr_section_not_parseable():
    url = chat_llm._source_url("cfr-61", page_start=0, section_path="")
    assert url is not None
    assert "ecfr.gov/api/versioner" in url  # raw manifest URL, not a friendly link


def test_source_url_unknown_source_returns_none():
    assert chat_llm._source_url("not-a-real-source", page_start=1, section_path="") is None


@pytest.mark.skipif(not os.environ.get("OPENAI_API_KEY"), reason="OPENAI_API_KEY not set")
def test_build_context_returns_tagged_source_map():
    context, source_map = chat_llm.build_context("IR.III.B")
    assert "IR.III.B" in context
    assert len(source_map) > 0
    tag, entry = next(iter(source_map.items()))
    assert tag in context  # the tag actually appears in the prompt text
    assert entry["doc_title"]
    assert entry["locator"]
