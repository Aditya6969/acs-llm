"""Offline question-bank generator: for every ACS element of a rating, produce
checkride-style oral questions with explicit grading key points, each key point
tied to a real retrieved source chunk.

This is the deterministic backbone that Task-2 runtime orchestration grades
against -- the LLM at chat time presents/evaluates against these stored rubrics
instead of improvising both the question and the grading criteria.

Every generated element passes three deterministic checks before being accepted
(retrying the generation call on failure):
  1. citation check -- every key_point.source_chunk_id must be one of the chunk
     ids actually retrieved for that element (no hallucinated citations);
  2. answer-leak lint -- a question may not share most of its own key points'
     keywords (the question must ask for the substance, not recite it);
  3. shape check -- 1-3 questions, each with 2-6 key points and >=1 follow-up.

A content-hash manifest (data/processed/questions/manifest-{rating}.json,
mirroring embed.py's pattern) makes re-runs incremental: only elements whose
text changed since the last run are regenerated. The bank file itself is
rewritten after every element so an interrupted run loses nothing.
"""
from __future__ import annotations

import hashlib
import json
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Literal

import anthropic
from dotenv import load_dotenv
from pydantic import BaseModel, Field

from pipeline.schema import AcsDocument, BankQuestion, KeyPoint, QuestionBank
from pipeline.sources import PROCESSED_DIR

load_dotenv()

GENERATION_MODEL = "claude-opus-4-8"
MAX_TOKENS = 6000
CHUNKS_PER_ELEMENT = 6
MAX_ATTEMPTS_PER_ELEMENT = 3
CONCURRENCY = 6

QUESTIONS_DIR = PROCESSED_DIR / "questions"

# Same keyword logic family as tag_acs_links: meaningful words only.
_STOPWORDS = {
    "the", "and", "for", "with", "from", "that", "this", "into", "onto", "during",
    "including", "which", "what", "when", "where", "must", "shall", "will", "each",
    "their", "your", "under", "than", "then", "them", "these", "those", "have",
    "has", "been", "are", "was", "were", "may", "can", "not", "any", "all",
}
_MIN_KEYWORD_LEN = 4
# 0.75: scenario-framed questions legitimately share setup vocabulary with
# descriptive key points (chart/line/points/measured...); an actual recitation
# of a key point overlaps nearly completely.
_LEAK_OVERLAP_THRESHOLD = 0.75
_LEAK_MIN_KEYWORDS = 3


# -- What the model returns (ids get assigned deterministically afterwards) --

class _GenKeyPoint(BaseModel):
    text: str = Field(description="One gradable fact/concept a correct answer must contain.")
    source_chunk_id: str = Field(description="The id of the reference excerpt this point comes from.")


class _GenQuestion(BaseModel):
    question: str = Field(description="A realistic DPE oral-exam question. Must NOT contain or hint at the key-point content.")
    key_points: list[_GenKeyPoint]
    follow_ups: list[str] = Field(description="1-3 probe questions to use when the student misses a key point.")
    difficulty: Literal["basic", "standard", "advanced"]


class _GenOutput(BaseModel):
    questions: list[_GenQuestion]


def _keywords(text: str) -> set[str]:
    words = re.findall(r"[a-zA-Z]+", text.lower())
    return {w for w in words if len(w) >= _MIN_KEYWORD_LEN and w not in _STOPWORDS}


def _leaks(question: str, key_point_text: str, element_text: str) -> bool:
    """A question leaks a key point when it shares most of the key point's
    *distinctive* keywords. Words that appear in the ACS element text itself are
    the question's legitimate topic (a wind-shear element's question may say
    "wind shear") and don't count toward the overlap."""
    topic_words = _keywords(element_text)
    kp_words = _keywords(key_point_text) - topic_words
    if len(kp_words) < _LEAK_MIN_KEYWORDS:
        return False
    q_words = _keywords(question)
    overlap = len(kp_words & q_words) / len(kp_words)
    return overlap >= _LEAK_OVERLAP_THRESHOLD


def _validate(output: _GenOutput, allowed_chunk_ids: set[str], element_text: str) -> list[str]:
    """Returns a list of problems; empty list = accepted."""
    problems: list[str] = []
    if not 1 <= len(output.questions) <= 3:
        problems.append(f"expected 1-3 questions, got {len(output.questions)}")
    for i, q in enumerate(output.questions):
        if not 2 <= len(q.key_points) <= 6:
            problems.append(f"question {i + 1}: expected 2-6 key points, got {len(q.key_points)}")
        if not q.follow_ups:
            problems.append(f"question {i + 1}: needs at least one follow-up probe")
        for kp in q.key_points:
            if kp.source_chunk_id not in allowed_chunk_ids:
                problems.append(
                    f"question {i + 1}: key point cites chunk {kp.source_chunk_id!r} "
                    "which was not in the provided reference excerpts"
                )
            if _leaks(q.question, kp.text, element_text):
                problems.append(
                    f"question {i + 1}: the question text leaks key-point content "
                    f"({kp.text[:60]!r}) -- ask for the substance, don't recite it"
                )
    return problems


def _retrieve_chunks(task, element) -> list[dict]:
    from pipeline import embed as embed_mod  # local: avoid Chroma/OpenAI import cost at module load

    from api import acs_store

    query = f"{task.title}: {element.text}"
    return embed_mod.query(
        query, k=CHUNKS_PER_ELEMENT, exclude_source_ids=acs_store.get_acs_source_ids()
    )


def _generation_prompt(area, task, element, hits: list[dict]) -> str:
    excerpts = "\n\n".join(
        f"[chunk_id: {h['id']}] ({h['metadata'].get('doc_title')})\n{h['text'][:1200]}"
        for h in hits
    )
    return (
        "You are building a question bank for an FAA checkride oral-exam prep app.\n\n"
        f"Area of Operation: {area.code} - {area.title}\n"
        f"Task: {task.code} - {task.title}\n"
        f"Element ({element.kind.value}): [{element.code}] {element.text}\n\n"
        f"Reference excerpts from official FAA sources:\n{excerpts}\n\n"
        "Write 2-3 realistic DPE-style oral exam questions testing this specific element, "
        "mixing difficulties (at least one 'standard'). The excerpts come from semantic search "
        "and some may be off-target for this element or aimed at a different certificate/role "
        "(e.g. flight instructor or air-carrier rules) -- ignore those entirely and ground every "
        "question in what THIS applicant for THIS rating must know. For each question:\n"
        "- key_points: the 2-6 distinct facts/concepts a correct answer must contain. Every key "
        "point MUST be grounded in one of the reference excerpts above, and its source_chunk_id "
        "MUST be that excerpt's chunk_id exactly as given. Do not invent facts not present in "
        "the excerpts.\n"
        "- The question must ask for the substance WITHOUT revealing it: never name a mnemonic, "
        "list structure, count ('what are the three...'), or key phrase that appears in the key "
        "points.\n"
        "- follow_ups: 1-3 short probe questions an examiner would use when the student misses a "
        "key point, each targeting a specific key point without giving away its answer.\n"
        "- Scenario framing is encouraged for risk-management and skill elements ('You're on the "
        "RNAV 27 approach and...')."
    )


def _element_hash(task, element) -> str:
    return hashlib.sha256(f"{task.title}|{element.code}|{element.text}".encode()).hexdigest()


def _generate_element(client, area, task, element) -> list[BankQuestion]:
    hits = _retrieve_chunks(task, element)
    allowed_ids = {h["id"] for h in hits}
    prompt = _generation_prompt(area, task, element, hits)

    feedback = ""
    for attempt in range(MAX_ATTEMPTS_PER_ELEMENT):
        response = client.messages.parse(
            model=GENERATION_MODEL,
            max_tokens=MAX_TOKENS,
            thinking={"type": "adaptive"},
            messages=[{"role": "user", "content": prompt + feedback}],
            output_format=_GenOutput,
        )
        output = response.parsed_output
        problems = _validate(output, allowed_ids, element.text)
        if not problems:
            questions = []
            for qi, q in enumerate(output.questions, start=1):
                qid = f"{element.code}-q{qi}"
                questions.append(
                    BankQuestion(
                        id=qid,
                        element_code=element.code,
                        question=q.question,
                        key_points=[
                            KeyPoint(id=f"{qid}-kp{ki}", text=kp.text, source_chunk_id=kp.source_chunk_id)
                            for ki, kp in enumerate(q.key_points, start=1)
                        ],
                        follow_ups=q.follow_ups,
                        difficulty=q.difficulty,
                    )
                )
            return questions
        feedback = (
            "\n\nYour previous attempt was rejected by automated validation. Problems:\n- "
            + "\n- ".join(problems)
            + "\nFix these and produce the full corrected output."
        )
    raise RuntimeError(f"{element.code}: failed validation after {MAX_ATTEMPTS_PER_ELEMENT} attempts: {problems}")


def _load_json(path, default):
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return default


def run(rating: str, force: bool = False, concurrency: int = CONCURRENCY) -> dict:
    acs_path = PROCESSED_DIR / "acs" / f"{rating}.json"
    if not acs_path.exists():
        raise FileNotFoundError(f"{acs_path} not found -- run `parse` first (unknown rating id?)")
    doc = AcsDocument.model_validate_json(acs_path.read_text(encoding="utf-8"))

    QUESTIONS_DIR.mkdir(parents=True, exist_ok=True)
    bank_path = QUESTIONS_DIR / f"{rating}.json"
    manifest_path = QUESTIONS_DIR / f"manifest-{rating}.json"

    bank = QuestionBank.model_validate(_load_json(bank_path, {"source_id": rating, "questions": []}))
    manifest: dict[str, str] = _load_json(manifest_path, {})
    questions_by_element: dict[str, list[BankQuestion]] = {}
    for q in bank.questions:
        questions_by_element.setdefault(q.element_code, []).append(q)

    todo = []
    for area in doc.areas:
        for task in area.tasks:
            for element in task.elements:
                h = _element_hash(task, element)
                if not force and manifest.get(element.code) == h and element.code in questions_by_element:
                    continue
                todo.append((area, task, element, h))

    total_elements = sum(len(t.elements) for a in doc.areas for t in a.tasks)
    print(f"{rating}: {total_elements} elements total, {len(todo)} to generate", flush=True)

    client = anthropic.Anthropic()
    failures: list[str] = []
    done = 0

    def work(item):
        area, task, element, h = item
        return element.code, h, _generate_element(client, area, task, element)

    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        futures = [pool.submit(work, item) for item in todo]
        for future in as_completed(futures):
            try:
                code, h, questions = future.result()
            except Exception as exc:  # noqa: BLE001 - collect per-element failures, keep going
                failures.append(str(exc))
                print(f"FAILED: {exc}", flush=True)
                continue
            questions_by_element[code] = questions
            manifest[code] = h
            done += 1
            # Rewrite outputs incrementally so an interrupted run loses nothing.
            bank.questions = [q for qs in questions_by_element.values() for q in qs]
            bank.questions.sort(key=lambda q: q.id)
            bank_path.write_text(bank.model_dump_json(indent=2), encoding="utf-8")
            manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
            if done % 10 == 0 or done == len(todo):
                print(f"progress: {done}/{len(todo)}", flush=True)

    covered = {q.element_code for q in bank.questions}
    all_codes = {e.code for a in doc.areas for t in a.tasks for e in t.elements}
    missing = sorted(all_codes - covered)
    return {
        "rating": rating,
        "elements_total": len(all_codes),
        "generated_this_run": done,
        "questions_total": len(bank.questions),
        "failures": failures,
        "missing_elements": missing,
    }
