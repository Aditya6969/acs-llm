"""Offline lints for the generated question banks: id consistency, answer-leak
checks, and follow-up presence for every question that exists on disk.

Deliberately does NOT assert full element coverage here -- that would fail
mid-regeneration; release-time coverage is enforced by `pipeline.cli verify`
(pipeline/verify.py::check_question_banks) and by the `questions` command's own
exit code."""
import pytest

from pipeline.generate_questions import _leaks
from pipeline.schema import QuestionBank
from pipeline.sources import PROCESSED_DIR

_QUESTIONS_DIR = PROCESSED_DIR / "questions"
_BANK_PATHS = sorted(_QUESTIONS_DIR.glob("*.json")) if _QUESTIONS_DIR.exists() else []
_BANK_PATHS = [p for p in _BANK_PATHS if not p.name.startswith("manifest-")]

if not _BANK_PATHS:
    pytest.skip("no generated question banks on disk", allow_module_level=True)


@pytest.fixture(scope="module", params=[p.name for p in _BANK_PATHS])
def bank(request):
    path = _QUESTIONS_DIR / request.param
    return QuestionBank.model_validate_json(path.read_text(encoding="utf-8"))


def _element_text(code: str) -> str:
    from api import acs_store

    element = acs_store.get_element(code)
    return element.text if element else ""


def test_question_ids_are_consistent(bank):
    seen = set()
    for q in bank.questions:
        assert q.id not in seen, f"duplicate id {q.id}"
        seen.add(q.id)
        assert q.id.startswith(q.element_code + "-"), q.id
        for kp in q.key_points:
            assert kp.id.startswith(q.id + "-"), kp.id


def test_every_question_has_rubric_and_follow_ups(bank):
    for q in bank.questions:
        assert 2 <= len(q.key_points) <= 6, f"{q.id}: {len(q.key_points)} key points"
        assert q.follow_ups, f"{q.id}: no follow-up probes"


def test_no_question_leaks_its_own_key_points(bank):
    for q in bank.questions:
        element_text = _element_text(q.element_code)
        for kp in q.key_points:
            assert not _leaks(q.question, kp.text, element_text), (
                f"{q.id} leaks key point {kp.id}: {kp.text[:80]!r}"
            )
