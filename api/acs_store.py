"""In-memory read-only index over the parsed ACS tree.

Loaded once at import time from data/processed/acs/instrument_rating_acs.json
(pipeline.parse_acs's output). There's no need for a database yet -- this is
~338 elements of static reference data, not user/session state.
"""
from __future__ import annotations

from pipeline.schema import AcsDocument, Element, Task
from pipeline.sources import PROCESSED_DIR

_ACS_PATH = PROCESSED_DIR / "acs" / "instrument_rating_acs.json"

if not _ACS_PATH.exists():
    raise RuntimeError(
        f"{_ACS_PATH} not found -- run `python -m pipeline.cli parse` before starting the API."
    )

_DOC: AcsDocument = AcsDocument.model_validate_json(_ACS_PATH.read_text(encoding="utf-8"))
_TASKS_BY_CODE: dict[str, Task] = {t.code: t for a in _DOC.areas for t in a.tasks}
_ELEMENTS_BY_CODE: dict[str, Element] = {
    e.code: e for a in _DOC.areas for t in a.tasks for e in t.elements
}


def get_areas():
    return _DOC.areas


def get_task(code: str) -> Task | None:
    return _TASKS_BY_CODE.get(code)


def get_element(code: str) -> Element | None:
    return _ELEMENTS_BY_CODE.get(code)
