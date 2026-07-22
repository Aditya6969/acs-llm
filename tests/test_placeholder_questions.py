"""Placeholder PA/CA banks must stay structurally valid but invisible to the
runtime -- these tests lock in the two invariants that make that true."""
import pytest

from pipeline.schema import QuestionBank
from pipeline.sources import PROCESSED_DIR

_PLACEHOLDER_DIR = PROCESSED_DIR / "questions_placeholder"
_BANK_PATHS = sorted(_PLACEHOLDER_DIR.glob("*.json")) if _PLACEHOLDER_DIR.exists() else []

if not _BANK_PATHS:
    pytest.skip("no placeholder question banks on disk", allow_module_level=True)


@pytest.fixture(scope="module", params=[p.name for p in _BANK_PATHS])
def bank(request):
    path = _PLACEHOLDER_DIR / request.param
    return QuestionBank.model_validate_json(path.read_text(encoding="utf-8"))


def test_bank_is_flagged_as_placeholder(bank):
    assert bank.is_placeholder is True


def test_covers_every_element(bank):
    from api import acs_store

    element_codes = {
        e.code
        for area in acs_store.get_areas(bank.source_id)
        for t in area.tasks
        for e in t.elements
    }
    covered = {q.element_code for q in bank.questions}
    assert covered == element_codes


def test_not_loaded_by_runtime_question_store():
    from api import question_store

    assert question_store.has_bank("acs-6c") is False
    assert question_store.has_bank("acs-7b") is False


def test_verify_skips_citation_check_for_placeholders():
    from pipeline import verify

    problems = verify.check_question_banks()
    assert not any("cites nonexistent chunk" in p for p in problems)
