"""Examiner-grading evals: replay hand-written golden student answers through
the REAL grading path (live claude call, real system prompt, real bank
question/rubric) and check the grades agree with human labels.

Run explicitly with:  pytest -m eval -v
(excluded from the default suite via pytest.ini; requires ANTHROPIC_API_KEY and
OPENAI_API_KEY since grading retrieves grounding context.)

Golden case format (evals/golden_answers.json):
[
  {
    "question_id": "IR.I.A.K1-q1",
    "student_answer": "...",
    "expected_quality": "strong" | "adequate" | "weak" | "incorrect",
    "expected_points_hit": ["IR.I.A.K1-q1-kp1", ...]
  },
  ...
]
"""
import json
import os
import uuid
from pathlib import Path

import pytest
from dotenv import load_dotenv

load_dotenv()

pytestmark = pytest.mark.eval

GOLDENS_PATH = Path(__file__).resolve().parent.parent / "evals" / "golden_answers.json"

# Grades that agree on the pass/fail boundary count as binary agreement.
_GOOD = {"strong", "adequate"}

QUALITY_AGREEMENT_THRESHOLD = 0.85  # binary (good vs not-good)
POINT_RECALL_THRESHOLD = 0.75


def _skip_reasons():
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return "ANTHROPIC_API_KEY not set"
    if not os.environ.get("OPENAI_API_KEY"):
        return "OPENAI_API_KEY not set"
    if not GOLDENS_PATH.exists():
        return f"{GOLDENS_PATH} not written yet"
    return None


def _grade(question, student_answer: str) -> dict | None:
    """Run one golden through the real tutor grading path."""
    from api import chat_llm
    from api.models import ChatMessage, ChatSession, MessageRole

    task_code = ".".join(question.element_code.split(".")[:3])
    session = ChatSession(id=uuid.uuid4(), user_id=uuid.uuid4(), task_code=task_code)
    session.plan = [{"element_code": question.element_code, "question_id": question.id}]
    session.plan_index = 0
    session.messages = [ChatMessage(role=MessageRole.ASSISTANT, content=question.question)]

    gen = chat_llm.stream_turn(session, student_answer)
    try:
        while True:
            next(gen)
    except StopIteration as stop:
        _, evaluation, _ = stop.value
    return evaluation


def test_examiner_grading_agrees_with_goldens():
    reason = _skip_reasons()
    if reason:
        pytest.skip(reason)

    from api import question_store

    goldens = json.loads(GOLDENS_PATH.read_text(encoding="utf-8"))
    assert goldens, "no golden cases"

    exact = binary = 0
    point_recalls: list[float] = []
    failures: list[str] = []

    for case in goldens:
        question = question_store.get_question(case["question_id"])
        assert question is not None, f"unknown question {case['question_id']}"
        evaluation = _grade(question, case["student_answer"])
        if not evaluation:
            failures.append(f"{case['question_id']}: no evaluation returned")
            continue

        got = evaluation.get("overall_quality")
        want = case["expected_quality"]
        if got == want:
            exact += 1
        if (got in _GOOD) == (want in _GOOD):
            binary += 1
        else:
            failures.append(f"{case['question_id']}: expected {want}, got {got}")

        expected_hit = set(case.get("expected_points_hit", []))
        if expected_hit:
            got_hit = set(evaluation.get("key_points_hit") or [])
            point_recalls.append(len(expected_hit & got_hit) / len(expected_hit))

    n = len(goldens)
    binary_rate = binary / n
    exact_rate = exact / n
    recall = sum(point_recalls) / len(point_recalls) if point_recalls else None
    print(f"\nquality agreement: binary {binary_rate:.0%} ({binary}/{n}), exact {exact_rate:.0%}")
    if recall is not None:
        print(f"key-point recall: {recall:.0%}")
    for f in failures:
        print(" -", f)

    assert binary_rate >= QUALITY_AGREEMENT_THRESHOLD, failures
    if recall is not None:
        assert recall >= POINT_RECALL_THRESHOLD
