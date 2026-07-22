"""Structural-only placeholder question banks for the Private and Commercial
ratings, which don't have a real generated bank yet (only the Instrument
rating's recipe has been proven -- see pipeline/generate_questions.py).

This fills the "no bank" gap with schema-valid, clearly-marked non-content: one
placeholder BankQuestion per element, so the data shape and tooling (verify,
questions-export-style inspection, future real generation) can be exercised
end-to-end without spending on generation before the recipe is proven, and
WITHOUT going live -- these banks are written to
data/processed/questions_placeholder/, a directory api/question_store.py never
globs, so has_question_bank() stays False and real tutor/checkride/mock-oral
sessions for PA/CA keep using today's working improvised-question flow,
completely untouched.

Free, deterministic, no API calls. Re-run any time; fully overwritten by real
`pipeline.cli questions --rating <id>` output once that's ready for these
ratings (which writes to data/processed/questions/, a different directory).
"""
from __future__ import annotations

from pipeline.schema import AcsDocument, BankQuestion, KeyPoint, QuestionBank
from pipeline.sources import PROCESSED_DIR

PLACEHOLDER_DIR = PROCESSED_DIR / "questions_placeholder"
PLACEHOLDER_CHUNK_ID = "PLACEHOLDER"


def run(rating: str) -> QuestionBank:
    acs_path = PROCESSED_DIR / "acs" / f"{rating}.json"
    if not acs_path.exists():
        raise FileNotFoundError(f"{acs_path} not found -- run `parse` first (unknown rating id?)")
    doc = AcsDocument.model_validate_json(acs_path.read_text(encoding="utf-8"))

    questions: list[BankQuestion] = []
    for area in doc.areas:
        for task in area.tasks:
            for element in task.elements:
                qid = f"{element.code}-q1"
                questions.append(
                    BankQuestion(
                        id=qid,
                        element_code=element.code,
                        question=f"[PLACEHOLDER -- not yet generated] {element.text}",
                        key_points=[
                            KeyPoint(
                                id=f"{qid}-kp1",
                                text="[PLACEHOLDER] Grading rubric pending real question-bank generation.",
                                source_chunk_id=PLACEHOLDER_CHUNK_ID,
                            )
                        ],
                        follow_ups=["[PLACEHOLDER]"],
                        difficulty="standard",
                    )
                )

    bank = QuestionBank(source_id=rating, questions=questions, is_placeholder=True)
    PLACEHOLDER_DIR.mkdir(parents=True, exist_ok=True)
    out_path = PLACEHOLDER_DIR / f"{rating}.json"
    out_path.write_text(bank.model_dump_json(indent=2), encoding="utf-8")
    return bank


def run_all() -> list[QuestionBank]:
    return [run(r) for r in ("acs-6c", "acs-7b")]
