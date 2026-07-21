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

import functools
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
JUDGE_MODEL = "claude-haiku-4-5"  # ~1k judge calls per full run; swap to opus if judging quality disappoints
MAX_TOKENS = 6000
JUDGE_MAX_TOKENS = 3000
RETRIEVE_K = 20  # over-retrieve; the generator selects the relevant subset in-context
EXCERPT_CHARS = 800
MAX_ATTEMPTS_PER_ELEMENT = 3
CONCURRENCY = 6

# Folded into every element's manifest hash: bumping it invalidates the whole
# bank, so a recipe change (prompt, retrieval, validators) triggers clean
# regeneration on the next `questions` run without --force bookkeeping.
GENERATION_VERSION = 2

QUESTIONS_DIR = PROCESSED_DIR / "questions"
DOCTRINE_PATH = PROCESSED_DIR / "doctrine" / "examiner_doctrine.md"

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
    selected_chunk_ids: list[str] = Field(
        description=(
            "The chunk_ids of the reference excerpts that are genuinely relevant to this "
            "element for this certificate/rating. Select before writing; ground every "
            "question ONLY in the selected excerpts."
        )
    )
    questions: list[_GenQuestion]


# -- Judge output (entailment + doctrine-realism validation) --

class _JudgedKeyPoint(BaseModel):
    question_index: int = Field(description="1-based index of the question this key point belongs to.")
    key_point_index: int = Field(description="1-based index of the key point within its question.")
    supported: bool = Field(description="Does the cited excerpt's text actually support this key point's claim?")


class _JudgedQuestion(BaseModel):
    question_index: int
    level: Literal["rote", "understanding", "application", "correlation"] = Field(
        description="Highest level of learning this question tests, per the doctrine."
    )
    plausibility: int = Field(description="1-5: how plausibly a DPE would ask this in a real oral.")


class _JudgeOutput(BaseModel):
    element_is_definitional: bool = Field(
        description="Is this ACS element inherently definitional (so a rote-level question is acceptable)?"
    )
    key_points: list[_JudgedKeyPoint]
    questions: list[_JudgedQuestion]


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


def _validate(output: _GenOutput, retrieved_chunk_ids: set[str], element_text: str) -> list[str]:
    """Deterministic checks; returns a list of problems; empty list = accepted.
    Citation discipline is two-layer: selected_chunk_ids must be a subset of what
    was actually retrieved, and every key-point citation must come from the
    selected set (the model may only ground in excerpts it explicitly chose)."""
    problems: list[str] = []
    selected = set(output.selected_chunk_ids)
    bogus = selected - retrieved_chunk_ids
    if bogus:
        problems.append(f"selected_chunk_ids not in the provided excerpts: {sorted(bogus)}")
    if not selected:
        problems.append("selected_chunk_ids is empty -- select the relevant excerpts first")
    if not 1 <= len(output.questions) <= 3:
        problems.append(f"expected 1-3 questions, got {len(output.questions)}")
    for i, q in enumerate(output.questions):
        if not 2 <= len(q.key_points) <= 6:
            problems.append(f"question {i + 1}: expected 2-6 key points, got {len(q.key_points)}")
        if not q.follow_ups:
            problems.append(f"question {i + 1}: needs at least one follow-up probe")
        for kp in q.key_points:
            if kp.source_chunk_id not in selected:
                problems.append(
                    f"question {i + 1}: key point cites chunk {kp.source_chunk_id!r} "
                    "which is not in your selected_chunk_ids"
                )
            if _leaks(q.question, kp.text, element_text):
                problems.append(
                    f"question {i + 1}: the question text leaks key-point content "
                    f"({kp.text[:60]!r}) -- ask for the substance, don't recite it"
                )
    return problems


def _judge_problems(judged: _JudgeOutput, output: _GenOutput) -> list[str]:
    """Turns judge scores into retryable problems. Rules: every key point must be
    supported by its cited excerpt; a question is rejected when its DPE
    plausibility is <= 2, or when it tests at rote level and the element is not
    inherently definitional."""
    problems: list[str] = []
    for jk in judged.key_points:
        if not jk.supported:
            problems.append(
                f"question {jk.question_index}: key point {jk.key_point_index} is NOT supported "
                "by its cited excerpt -- restate it from the excerpt's actual text or cite the "
                "excerpt that does support it"
            )
    for jq in judged.questions:
        if jq.plausibility <= 2:
            problems.append(
                f"question {jq.question_index}: implausible as a real DPE oral question "
                f"(judged {jq.plausibility}/5) -- rewrite per the examiner doctrine"
            )
        elif jq.level == "rote" and not judged.element_is_definitional:
            problems.append(
                f"question {jq.question_index}: tests only rote recall but this element is not "
                "inherently definitional -- rewrite at application or correlation level "
                "(scenario-based, applied to a concrete flight situation)"
            )
    return problems


def _retrieve_chunks(task, element) -> list[dict]:
    from pipeline import embed as embed_mod  # local: avoid Chroma/OpenAI import cost at module load

    from api import acs_store

    query = f"{task.title}: {element.text}"
    return embed_mod.query(
        query, k=RETRIEVE_K, exclude_source_ids=acs_store.get_acs_source_ids()
    )


@functools.lru_cache(maxsize=1)
def _load_doctrine() -> str:
    if not DOCTRINE_PATH.exists():
        raise FileNotFoundError(
            f"{DOCTRINE_PATH} not found -- run `python -m pipeline.cli doctrine` (and review "
            "the distilled file) before generating questions."
        )
    return DOCTRINE_PATH.read_text(encoding="utf-8")


def _generation_prompt(area, task, element, hits: list[dict]) -> str:
    excerpts = "\n\n".join(
        f"[chunk_id: {h['id']}] ({h['metadata'].get('doc_title')})\n{h['text'][:EXCERPT_CHARS]}"
        for h in hits
    )
    return (
        "You are building the question bank for an FAA checkride oral-exam prep app. Questions "
        "must be the kind a Designated Pilot Examiner actually asks, per the examiner doctrine "
        "below -- not textbook comprehension questions.\n\n"
        f"=== EXAMINER DOCTRINE (how real orals test) ===\n{_load_doctrine()}\n"
        "=== END DOCTRINE ===\n\n"
        f"Area of Operation: {area.code} - {area.title}\n"
        f"Task: {task.code} - {task.title}\n"
        f"Element ({element.kind.value}): [{element.code}] {element.text}\n\n"
        f"Reference excerpts from official FAA sources (over-retrieved; many are off-target):\n"
        f"{excerpts}\n\n"
        "STEP 1 -- SELECT: list in selected_chunk_ids only the excerpts genuinely relevant to "
        "this element for THIS applicant and rating. Discard excerpts about other certificates "
        "or roles (flight instructor renewal, air-carrier ops, etc.) and tangents.\n\n"
        "STEP 2 -- WRITE: 2-3 oral-exam questions testing this element, mixing difficulties "
        "(at least one 'standard'), grounded ONLY in your selected excerpts:\n"
        "- Test at the APPLICATION or CORRELATION level per the doctrine: put the student in a "
        "concrete flight situation and make them use the knowledge, or make them connect it to "
        "consequences and decisions. Purely definitional (rote) phrasing is acceptable only if "
        "this element is inherently definitional.\n"
        "- Real-oral question forms to draw on where they fit: decode drills (you MAY embed a "
        "short synthetic artifact to interpret -- e.g. a METAR line or a clearance -- if every "
        "grading fact stays grounded in the excerpts), 'where would you find X' "
        "document-navigation asks, and what-if scenario probes.\n"
        "- key_points: the 2-6 distinct facts/concepts a correct answer must contain. Every key "
        "point MUST be grounded in a selected excerpt, its source_chunk_id MUST be that "
        "excerpt's chunk_id exactly, and the claim must be supported by that excerpt's text -- "
        "do not invent or embellish beyond what the excerpt says.\n"
        "- The question must ask for the substance WITHOUT revealing it: never name a mnemonic, "
        "list structure, count ('what are the three...'), or key phrase from the key points.\n"
        "- follow_ups: 1-3 short probes an examiner would use when the student misses a key "
        "point, each targeting a specific key point without giving its answer away."
    )


def _judge_prompt(element, output: _GenOutput, hits_by_id: dict[str, dict]) -> str:
    blocks = []
    for qi, q in enumerate(output.questions, start=1):
        kp_blocks = []
        for ki, kp in enumerate(q.key_points, start=1):
            excerpt = hits_by_id.get(kp.source_chunk_id, {}).get("text", "")[:EXCERPT_CHARS]
            kp_blocks.append(
                f"  key point {ki}: {kp.text}\n  cited excerpt ({kp.source_chunk_id}): {excerpt}"
            )
        blocks.append(f"QUESTION {qi}: {q.question}\n" + "\n".join(kp_blocks))
    joined = "\n\n".join(blocks)
    return (
        "You are auditing generated checkride oral-exam questions against FAA examiner "
        "doctrine.\n\n"
        f"=== EXAMINER DOCTRINE ===\n{_load_doctrine()}\n=== END DOCTRINE ===\n\n"
        f"ACS element under test: [{element.code}] ({element.kind.value}) {element.text}\n\n"
        f"{joined}\n\n"
        "Judge strictly:\n"
        "1. element_is_definitional: is the element itself inherently definitional?\n"
        "2. For EVERY key point: supported = does the cited excerpt's text actually support the "
        "claim (not merely mention the topic)? Paraphrase is fine; embellishment or facts "
        "absent from the excerpt are not.\n"
        "3. For EVERY question: the highest level of learning it tests (rote / understanding / "
        "application / correlation) and plausibility 1-5 that a real DPE would ask it in an "
        "instrument-rating oral."
    )


def _element_hash(task, element) -> str:
    return hashlib.sha256(
        f"v{GENERATION_VERSION}|{task.title}|{element.code}|{element.text}".encode()
    ).hexdigest()


def _generate_element(client, area, task, element) -> list[BankQuestion]:
    hits = _retrieve_chunks(task, element)
    retrieved_ids = {h["id"] for h in hits}
    hits_by_id = {h["id"]: h for h in hits}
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
        problems = _validate(output, retrieved_ids, element.text)
        if not problems:
            # Deterministic checks passed; now the judge pass: entailment of every
            # key point against its cited excerpt + doctrine realism per question.
            judged = client.messages.parse(
                model=JUDGE_MODEL,
                max_tokens=JUDGE_MAX_TOKENS,
                messages=[{"role": "user", "content": _judge_prompt(element, output, hits_by_id)}],
                output_format=_JudgeOutput,
            ).parsed_output
            problems = _judge_problems(judged, output)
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


def export_markdown(rating: str, tasks: list[str] | None = None, out_path=None):
    """Writes a human-review markdown doc for the bank (or a task subset): each
    question with its difficulty, key points side-by-side with the cited source
    excerpt (grounding made visible), and follow-ups. This is the artifact to
    put in front of pilots during calibration."""
    from pipeline.schema import ChunkedDocument

    bank_path = QUESTIONS_DIR / f"{rating}.json"
    bank = QuestionBank.model_validate_json(bank_path.read_text(encoding="utf-8"))
    acs_path = PROCESSED_DIR / "acs" / f"{rating}.json"
    doc = AcsDocument.model_validate_json(acs_path.read_text(encoding="utf-8"))
    element_by_code = {e.code: e for a in doc.areas for t in a.tasks for e in t.elements}
    task_title = {t.code: f"{t.code} - {t.title}" for a in doc.areas for t in a.tasks}

    chunks: dict[str, tuple[str, str]] = {}  # id -> (doc_title, text)
    for sub in ("handbooks", "regulations"):
        for path in (PROCESSED_DIR / sub).glob("*.json"):
            cdoc = ChunkedDocument.model_validate_json(path.read_text(encoding="utf-8"))
            for c in cdoc.chunks:
                chunks[c.id] = (c.doc_title, c.text)

    out_path = out_path or (f"question_review_{rating}.md")
    lines = [f"# Question bank review -- {rating}", ""]
    current_task = None
    for q in sorted(bank.questions, key=lambda q: q.id):
        t_code = ".".join(q.element_code.split(".")[:3])
        if tasks and t_code not in tasks:
            continue
        if t_code != current_task:
            current_task = t_code
            lines += [f"\n## {task_title.get(t_code, t_code)}", ""]
        element = element_by_code.get(q.element_code)
        lines += [
            f"### {q.id}  `{q.difficulty}`",
            f"*Element:* [{q.element_code}] {element.text if element else ''}",
            "",
            f"**Q: {q.question}**",
            "",
        ]
        for kp in q.key_points:
            title, text = chunks.get(kp.source_chunk_id, ("MISSING CHUNK", ""))
            lines += [
                f"- **{kp.id.rsplit('-', 1)[1]}**: {kp.text}",
                f"  - *source ({title}, `{kp.source_chunk_id}`):* {text[:400]}...",
            ]
        lines += ["", "Follow-ups: " + " | ".join(q.follow_ups), ""]

    from pathlib import Path

    out = Path(out_path)
    out.write_text("\n".join(lines), encoding="utf-8")
    return out


def run(
    rating: str,
    force: bool = False,
    concurrency: int = CONCURRENCY,
    tasks: list[str] | None = None,
) -> dict:
    """Generate (or update) the bank. `tasks` limits generation to those task
    codes -- the calibration workflow: generate a few tasks cheaply, review the
    export, tune the recipe, and only then run the full rating."""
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
            if tasks and task.code not in tasks:
                continue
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
    # Coverage is judged over the requested scope: the whole rating normally,
    # or just the filtered tasks in a calibration run.
    scope_codes = {
        e.code
        for a in doc.areas
        for t in a.tasks
        if not tasks or t.code in tasks
        for e in t.elements
    }
    missing = sorted(scope_codes - covered)
    return {
        "rating": rating,
        "elements_total": len(scope_codes),
        "generated_this_run": done,
        "questions_total": len(bank.questions),
        "failures": failures,
        "missing_elements": missing,
    }
