"""In-memory read-only index over the parsed ACS trees (one per rating).

Loaded once at import time from data/processed/acs/*.json (pipeline.parse_acs's
output, one file per rating). There's no need for a database -- this is static
reference data, not user/session state.

Task/element codes are globally unique across ratings (each rating has its own
FAA-standard prefix: PA., IR., CA., ...), so the merged code->task/element maps
need no per-rating namespacing, and a bare task_code fully identifies which
rating a chat session belongs to.
"""
from __future__ import annotations

from pipeline.schema import AcsDocument, Element, Task
from pipeline.sources import PROCESSED_DIR

_ACS_DIR = PROCESSED_DIR / "acs"

# Display order for rating pickers: the natural training progression.
_RATING_ORDER = ["acs-6c", "acs-8c", "acs-7b"]

_paths = sorted(_ACS_DIR.glob("*.json"))
if not _paths:
    raise RuntimeError(
        f"No parsed ACS documents in {_ACS_DIR} -- run `python -m pipeline.cli parse` before starting the API."
    )

_DOCS: dict[str, AcsDocument] = {}
for _path in _paths:
    _doc = AcsDocument.model_validate_json(_path.read_text(encoding="utf-8"))
    _DOCS[_doc.source_id] = _doc

_TASKS_BY_CODE: dict[str, Task] = {t.code: t for d in _DOCS.values() for a in d.areas for t in a.tasks}
_ELEMENTS_BY_CODE: dict[str, Element] = {
    e.code: e for d in _DOCS.values() for a in d.areas for t in a.tasks for e in t.elements
}
_TASK_TO_SOURCE: dict[str, str] = {
    t.code: d.source_id for d in _DOCS.values() for a in d.areas for t in a.tasks
}


def _ordered_docs() -> list[AcsDocument]:
    known = [_DOCS[rid] for rid in _RATING_ORDER if rid in _DOCS]
    extras = [d for rid, d in sorted(_DOCS.items()) if rid not in _RATING_ORDER]
    return known + extras


def get_ratings() -> list[dict]:
    from api import question_store  # local: question_store imports lazily-built bank files

    return [
        {
            "id": d.source_id,
            "title": d.title,
            "has_question_bank": question_store.has_bank(d.source_id),
        }
        for d in _ordered_docs()
    ]


def get_acs_source_ids() -> list[str]:
    return [d.source_id for d in _ordered_docs()]


def get_areas(rating_id: str):
    """Areas for one rating; None if the rating id is unknown."""
    doc = _DOCS.get(rating_id)
    return doc.areas if doc else None


def iter_all_areas():
    """Every area across every rating -- for cross-rating rollups (progress)."""
    for doc in _ordered_docs():
        yield from doc.areas


def get_task(code: str) -> Task | None:
    return _TASKS_BY_CODE.get(code)


def get_element(code: str) -> Element | None:
    return _ELEMENTS_BY_CODE.get(code)


def get_rating_for_task(task_code: str) -> dict | None:
    source_id = _TASK_TO_SOURCE.get(task_code)
    if source_id is None:
        return None
    doc = _DOCS[source_id]
    return {"id": doc.source_id, "title": doc.title}
