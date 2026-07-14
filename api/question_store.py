"""In-memory read-only index over the generated question banks (one per rating).

Loaded once at import time from data/processed/questions/*.json (the output of
`python -m pipeline.cli questions`). Ratings without a bank simply have no
entries here -- session creation falls back to the pre-bank improvised behavior
for those (see api/session_plan.py).
"""
from __future__ import annotations

from pipeline.schema import BankQuestion, QuestionBank
from pipeline.sources import PROCESSED_DIR

_QUESTIONS_DIR = PROCESSED_DIR / "questions"

_BANKS: dict[str, QuestionBank] = {}
_BY_ID: dict[str, BankQuestion] = {}
_BY_ELEMENT: dict[str, list[BankQuestion]] = {}

if _QUESTIONS_DIR.exists():
    for _path in sorted(_QUESTIONS_DIR.glob("*.json")):
        if _path.name.startswith("manifest-"):
            continue
        _bank = QuestionBank.model_validate_json(_path.read_text(encoding="utf-8"))
        _BANKS[_bank.source_id] = _bank
        for _q in _bank.questions:
            _BY_ID[_q.id] = _q
            _BY_ELEMENT.setdefault(_q.element_code, []).append(_q)


_SCENARIOS_DIR = PROCESSED_DIR / "scenarios"
_SCENARIOS: dict[str, list[dict]] = {}

if _SCENARIOS_DIR.exists():
    import json as _json

    for _spath in sorted(_SCENARIOS_DIR.glob("*.json")):
        _sdoc = _json.loads(_spath.read_text(encoding="utf-8"))
        _SCENARIOS[_sdoc["source_id"]] = _sdoc.get("scenarios", [])


def has_bank(rating_id: str) -> bool:
    return rating_id in _BANKS


def scenario_for(rating_id: str, seed: int) -> dict | None:
    """A fixed mock-oral scenario for the rating, picked deterministically by
    seed (e.g. the session id) so the same session always sees the same one."""
    scenarios = _SCENARIOS.get(rating_id)
    if not scenarios:
        return None
    return scenarios[seed % len(scenarios)]


def get_question(question_id: str) -> BankQuestion | None:
    return _BY_ID.get(question_id)


def questions_for_element(element_code: str) -> list[BankQuestion]:
    return _BY_ELEMENT.get(element_code, [])
