"""Claude Sonnet 5 integration: generates checkride-style questions and evaluates
student answers for a chat session, grounded in the session's ACS task plus related
handbook/reg chunks retrieved via pipeline.embed.query.

Two modes (ChatSession.mode): tutor (teaches, gives hints, never fails anyone) and
checkride (a strict simulated oral exam -- retry limits, logged pass/fail per
element, no teaching). Both share the same record_progress tool and the same
ElementProgress rollup; checkride mode just applies a stricter grading policy and
adds a checkride_result tag used for the end-of-session debrief.

Design note: the chat UI needs the reply to stream as prose (the question or the
feedback); progress tracking needs structured data (which ACS elements this answer
demonstrated, how well). Structured outputs (output_config.format) return one JSON
blob, not streamable prose, so instead the model streams normal text and, when
evaluating an answer, also calls the record_progress tool -- tool calls coexist
with streamed text in the same turn, so we get both without conflict. Source
citation (cite_sources) uses the same pattern, called every turn.
"""
from __future__ import annotations

import functools
import re
from collections.abc import Generator

import anthropic
import yaml
from dotenv import load_dotenv

from api import acs_store, question_store
from api.models import ChatSession, MessageRole, SessionMode
from pipeline.sources import MANIFEST_PATH

load_dotenv()

MODEL = "claude-sonnet-5"
MAX_TOKENS = 2048
RELATED_CHUNKS_K = 5

RECORD_PROGRESS_TOOL = {
    "name": "record_progress",
    "description": (
        "Record your evaluation of the student's most recent answer. Call this exactly "
        "once whenever you are evaluating an answer -- not when asking the opening question."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "elements_addressed": {
                "type": "array",
                "description": "ACS elements this answer touched on.",
                "items": {
                    "type": "object",
                    "properties": {
                        "element_code": {"type": "string"},
                        "demonstrated": {
                            "type": "boolean",
                            "description": "Whether the student demonstrated understanding of this element.",
                        },
                    },
                    "required": ["element_code", "demonstrated"],
                },
            },
            "overall_quality": {
                "type": "string",
                "enum": ["strong", "adequate", "weak", "incorrect"],
            },
            "missed_concepts": {"type": "array", "items": {"type": "string"}},
            "key_points_hit": {
                "type": "array",
                "items": {"type": "string"},
                "description": (
                    "Plan sessions only: ids of the assigned question's KEY POINTS the answer "
                    "demonstrably covered."
                ),
            },
            "key_points_missed": {
                "type": "array",
                "items": {"type": "string"},
                "description": (
                    "Plan sessions only: ids of the assigned question's KEY POINTS the answer "
                    "missed or got wrong."
                ),
            },
            "checkride_result": {
                "type": "string",
                "enum": ["pass", "fail"],
                "description": (
                    "Checkride mode only: the final pass/fail result for this element per the "
                    "retry policy in the system prompt. Omit in tutor mode."
                ),
            },
        },
        "required": ["elements_addressed", "overall_quality", "missed_concepts"],
    },
}

CITE_SOURCES_TOOL = {
    "name": "cite_sources",
    "description": (
        "List which of the tagged reference material excerpts (e.g. [S1], [S2]) in the system "
        "prompt this message actually drew on. Call this exactly once every turn, including the "
        "opening question -- pass an empty list if none of the material was directly relevant."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "tags": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["tags"],
    },
}


@functools.lru_cache(maxsize=1)
def _get_client() -> anthropic.Anthropic:
    return anthropic.Anthropic()


@functools.lru_cache(maxsize=1)
def _load_source_manifest() -> dict:
    if not MANIFEST_PATH.exists():
        return {}
    return (yaml.safe_load(MANIFEST_PATH.read_text(encoding="utf-8")) or {}).get("sources", {})


def _source_url(source_id: str, page_start: int, section_path: str) -> str | None:
    """Resolves a source_id to a real, clickable URL, pointing as close to the cited
    passage as we reasonably can without hallucinating a location."""
    entry = _load_source_manifest().get(source_id)
    if entry is None:
        return None
    url = entry["url"]

    if source_id.startswith("cfr-"):
        match = re.search(r"\xa7\s*([\d.]+)", section_path)  # section_path e.g. "§ 61.57 ..."
        if match:
            part = source_id.split("-")[1]
            return f"https://www.ecfr.gov/current/title-14/part-{part}/section-{match.group(1)}"
        return url

    if page_start:
        return f"{url}#page={page_start}"
    return url


def _locator(text: str) -> str:
    """A short, guaranteed-accurate (never LLM-generated) excerpt of a cited chunk
    that the student can search for in the actual source document."""
    text = text.strip()
    period_idx = text.find(". ")
    if 0 < period_idx <= 160:
        return text[: period_idx + 1]
    truncated = text[:120]
    return truncated.rsplit(" ", 1)[0] + "..." if len(text) > 120 else truncated


def build_context(task_code: str) -> tuple[str, dict[str, dict]]:
    task = acs_store.get_task(task_code)
    if task is None:
        raise ValueError(f"Unknown ACS task code: {task_code}")

    element_lines = "\n".join(f"- [{e.code}] ({e.kind.value}) {e.text}" for e in task.elements)

    # embed.query is a semantic search over the whole corpus. Query on the task title
    # *and* its element text -- the title alone ("Pilot Qualifications") is too generic
    # to distinguish e.g. "recency of experience" from any other qualifications topic.
    from pipeline import embed as embed_mod  # local import: avoids pulling Chroma/OpenAI into every api import

    # Exclude the ACS corpora themselves from candidate hits: the query text is
    # built from this task's own ACS element text, so without this filter the ACS
    # elements near-perfectly match themselves (and their siblings in the other
    # ratings) and crowd out every real handbook/reg chunk from the results -- the
    # actual cause of citations coming back empty even when clearly relevant
    # source material exists.
    query_text = task.title + "\n" + "\n".join(e.text for e in task.elements)
    hits = embed_mod.query(
        query_text, k=RELATED_CHUNKS_K * 4, exclude_source_ids=acs_store.get_acs_source_ids()
    )

    # tag_acs_links.py's keyword tagging is a real signal but a coarse, lossy one --
    # prefer tagged hits, but don't hard-exclude untagged chunks the semantic search
    # itself judged relevant. Hard-excluding is what silently dropped a genuinely
    # relevant, correctly-embedded chunk (Sec. 61.57's instrument-currency paragraph)
    # from ever reaching the model, purely because the tagger never saw it.
    def _is_tagged(h: dict) -> bool:
        return task_code in h["metadata"].get("related_acs_codes", "").split(",")

    related = (
        [h for h in hits if _is_tagged(h)] + [h for h in hits if not _is_tagged(h)]
    )[:RELATED_CHUNKS_K]

    source_map: dict[str, dict] = {}
    chunk_lines = []
    for i, h in enumerate(related, start=1):
        tag = f"S{i}"
        meta = h["metadata"]
        page_start = meta.get("page_start") or 0
        section_path = meta.get("section_path", "")
        source_map[tag] = {
            "source_id": meta.get("source_id", ""),
            "doc_title": meta.get("doc_title", ""),
            "section_path": section_path,
            "page_start": page_start,
            "page_end": meta.get("page_end") or 0,
            "url": _source_url(meta.get("source_id", ""), page_start, section_path),
            "locator": _locator(h["text"]),
        }
        chunk_lines.append(f"- [{tag}] ({meta.get('doc_title')}) {h['text'][:500]}")

    context = (
        f"ACS Task: {task.code} - {task.title}\n\n"
        f"Elements (Knowledge / Risk Management / Skill):\n{element_lines}\n\n"
        f"Related reference material:\n{chr(10).join(chunk_lines) or '(none found)'}"
    )
    return context, source_map


def _attempt_context(session: ChatSession) -> str:
    """Backend-computed retry-count context for checkride mode: how many times has
    the element(s) targeted by the most recent evaluation already been attempted
    this session? Returns "" if there's no prior evaluation (fresh question) so the
    model doesn't have to self-count attempts across a long conversation."""
    evaluations = [m.evaluation for m in session.messages if m.role == MessageRole.ASSISTANT and m.evaluation]
    if not evaluations:
        return ""

    current_codes = [e["element_code"] for e in evaluations[-1].get("elements_addressed", [])]
    if not current_codes:
        return ""

    qualities_by_code: dict[str, list[str]] = {code: [] for code in current_codes}
    for evaluation in evaluations:
        for entry in evaluation.get("elements_addressed", []):
            code = entry["element_code"]
            if code in qualities_by_code:
                qualities_by_code[code].append(evaluation.get("overall_quality", ""))

    lines = [
        f"{code}: attempted {len(qualities)} time(s) so far this session ({', '.join(qualities)})"
        for code, qualities in qualities_by_code.items()
        if len(qualities) > 1
    ]
    if not lines:
        return ""
    return (
        "Attempt history for the question(s) currently in play:\n"
        + "\n".join(lines)
        + "\nApply the retry policy above using these counts."
    )


_NO_ANSWER_LEAK_RULE = (
    "- NEVER name a mnemonic, acronym, or memory-aid framework the question is testing (e.g. ask "
    "\"what are the instrument recency requirements to act as PIC under IFR\" -- never \"walk me "
    "through the 6-approaches-holding-tracking / 6HITS requirement,\" which hands the student the "
    "answer's shape before they've said anything). Ask for the substance; let the student supply "
    "any structure or mnemonic themselves.\n"
    "- Call cite_sources exactly once every turn, including the opening question, listing the tags "
    "([S1], [S2], ...) of any reference material above that this message actually draws on -- an "
    "empty list is fine if none applied.\n"
    "- ALWAYS include a visible written message every turn (the question, the feedback, whatever is "
    "appropriate) -- never respond with only tool calls (record_progress / cite_sources) and no "
    "text. The student must see something every turn.\n"
)


# How the system prompts describe the student, keyed by ACS source id.
_STUDENT_LABELS = {
    "acs-6c": "private pilot applicant",
    "acs-8c": "instrument rating student",
    "acs-7b": "commercial pilot applicant",
}


def _student_label(task_code: str) -> str:
    rating = acs_store.get_rating_for_task(task_code)
    return _STUDENT_LABELS.get(rating["id"] if rating else "", "pilot certification student")


def _tutor_system_prompt(context: str, student_label: str) -> str:
    return (
        f"You are a DPE-style oral examiner helping a {student_label} prepare for "
        "their checkride, focused on one ACS task at a time.\n\n"
        f"{context}\n\n"
        "Rules:\n"
        "- Ask ONE realistic, oral-exam-style question at a time -- not a flashcard prompt.\n"
        "- After the student answers, evaluate it against the task's Knowledge, Risk Management, "
        "and Skill elements above. Give instructional feedback: what was right, what was missing "
        "or incorrect, and what a stronger answer would include.\n"
        "- You are not a CFI, CFII, or DPE, and this is not an official evaluation -- keep that "
        "framing implicit in tone rather than repeating a disclaimer every message.\n"
        "- After feedback, either ask a natural follow-up on a weak spot, or move to a new element "
        "of this task if the student handled this one well.\n"
        f"{_NO_ANSWER_LEAK_RULE}"
        "- Whenever you evaluate a student's answer, call record_progress exactly once, after your "
        "written feedback. Do not call it when asking the opening question -- there is nothing to "
        "evaluate yet. Do not set checkride_result -- this is tutor mode."
    )


def _checkride_system_prompt(context: str, session: ChatSession, student_label: str) -> str:
    prompt = (
        f"You are running a SIMULATED oral checkride exam for a {student_label}, "
        "focused on one ACS task at a time. This is practice, not an official FAA evaluation and "
        "not a guarantee of checkride success -- but conduct it like a DPE actually running one: "
        "strict, no teaching, no hints.\n\n"
        f"{context}\n\n"
        "Retry policy -- apply exactly, based on the quality of the CURRENT answer:\n"
        '- incorrect: give ONE retry ("That\'s not quite right -- try again."). If the retry is '
        'still incorrect, set checkride_result="fail" for the element(s) in question and move to a '
        "new question. Do not explain the correct answer.\n"
        "- weak: allow up to TWO retries (three attempts total). Still weak after that -> "
        'checkride_result="fail", move on. Do not explain the correct answer.\n'
        "- adequate: not a fail. Ask exactly ONE targeted follow-up requesting the specific missing "
        "detail needed for a comprehensive answer. Whatever the follow-up produces (even if still "
        'just adequate), set checkride_result="pass" and move to a new question -- do not re-ask '
        "more than once.\n"
        '- strong: checkride_result="pass" immediately, move to a new question.\n\n'
        "Critical constraints:\n"
        "- NEVER teach, explain what a stronger answer would include, or give the answer away -- "
        "that's what tutor mode is for. Just grade and move on.\n"
        "- Be brief: a short acknowledgement, then either a retry prompt or the next question. No "
        "lengthy commentary.\n"
        "- Whenever you set checkride_result (pass or fail), your SAME message must end with a new "
        "question -- never end a turn on just an acknowledgement like \"Let's move on.\" with no "
        "question attached. The pattern is always: brief acknowledgement (1 sentence) + the next "
        "question, in one message. The one exception is mid-retry (incorrect/weak, no "
        "checkride_result yet) -- there the message is just the retry prompt, no new question.\n"
        "- The new question must target a DIFFERENT element than the one you just graded -- never "
        "immediately re-ask the same element you just marked pass/fail on.\n"
        "- Ask ONE question at a time, realistic oral-exam style.\n"
        f"{_NO_ANSWER_LEAK_RULE}"
        "- Call record_progress exactly once per graded turn (not on the opening question), "
        "including checkride_result. Use missed_concepts to note what was missing, for the "
        "end-of-session debrief -- the student won't see that list mid-session."
    )
    attempt_context = _attempt_context(session)
    if attempt_context:
        prompt += f"\n\n{attempt_context}"
    return prompt


def current_plan_item(session: ChatSession) -> dict | None:
    """The plan entry the session is currently on, or None for non-plan sessions
    and exhausted plans."""
    if not session.plan or session.plan_index is None:
        return None
    if session.plan_index >= len(session.plan):
        return None
    return session.plan[session.plan_index]


def plan_attempts_for_current(session: ChatSession) -> int:
    """How many graded answers this session has already recorded against the
    current plan element (each element appears once per plan, so this is the
    retry count for the element)."""
    item = current_plan_item(session)
    if item is None:
        return 0
    code = item["element_code"]
    count = 0
    for m in session.messages:
        if m.role != MessageRole.ASSISTANT or not m.evaluation:
            continue
        if any(e.get("element_code") == code for e in m.evaluation.get("elements_addressed", [])):
            count += 1
    return count


def _plan_block(session: ChatSession) -> str:
    """The plan-of-action assignment injected into the system prompt: the current
    element, its assigned bank question with grading key points and follow-up
    probes, and the next assigned question so the model can transition in the
    same message once the current element is complete. Empty string for non-plan
    sessions (improvised fallback keeps the old behavior)."""
    item = current_plan_item(session)
    if item is None:
        return ""
    question = question_store.get_question(item["question_id"])
    element = acs_store.get_element(item["element_code"])
    if question is None or element is None:
        return ""

    key_point_lines = "\n".join(f"  - [{kp.id}] {kp.text}" for kp in question.key_points)
    follow_up_lines = "\n".join(f"  - {f}" for f in question.follow_ups)

    next_block = "(none -- this is the final element of the session's plan)"
    if session.plan_index + 1 < len(session.plan):
        next_item = session.plan[session.plan_index + 1]
        next_question = question_store.get_question(next_item["question_id"])
        if next_question is not None:
            next_block = f"[{next_item['element_code']}] {next_question.question}"

    attempts = plan_attempts_for_current(session)
    advance_rule = (
        "the element is COMPLETE once you set checkride_result (pass or fail) per the retry policy"
        if session.mode in (SessionMode.CHECKRIDE, SessionMode.MOCK_ORAL)
        else "the element is COMPLETE when you grade the answer strong or adequate, or when this "
        "is already the student's 3rd graded attempt on it"
    )

    return (
        "\n\nPLAN OF ACTION (follow exactly -- the app tracks position; do not choose your own "
        "questions or elements):\n"
        f"CURRENT ELEMENT: [{element.code}] {element.text}\n"
        f"ASSIGNED QUESTION: {question.question}\n"
        f"KEY POINTS -- the complete grading checklist for this question:\n{key_point_lines}\n"
        f"FOLLOW-UP PROBES (use these when a key point is missed):\n{follow_up_lines}\n"
        f"Graded attempts already made on this element this session: {attempts}\n"
        f"NEXT ASSIGNED QUESTION: {next_block}\n"
        "Plan rules (override any conflicting question-selection rules above):\n"
        "- If the student hasn't answered the CURRENT question yet, present the ASSIGNED QUESTION "
        "-- you may rephrase it conversationally but keep its substance and scope identical.\n"
        "- When grading, check the answer against each KEY POINT and report every key point id in "
        "record_progress as key_points_hit or key_points_missed (every id, exactly once). Use "
        "elements_addressed with the CURRENT element code only.\n"
        f"- Advancement: {advance_rule}. When the element is complete, end your message by asking "
        "the NEXT ASSIGNED QUESTION (verbatim substance, natural phrasing). If there is no next "
        "question, give a brief session wrap-up instead.\n"
        "- When the element is NOT complete, probe the missed key points using the FOLLOW-UP "
        "PROBES (per the retry policy for this mode) -- never reveal a key point's content."
    )


def _mock_oral_block(session: ChatSession) -> str:
    """Extra framing for full mock orals: the assigned cross-country scenario
    that threads through the whole exam, plus multi-area conduct notes."""
    rating = acs_store.get_rating_for_task(session.task_code)
    if rating is None:
        return ""
    scenario = question_store.scenario_for(rating["id"], session.id.int if session.id else 0)
    scenario_text = scenario["text"] if scenario else ""
    return (
        "\n\nFULL MOCK ORAL: this session simulates the COMPLETE oral exam -- the plan of action "
        "spans every Area of Operation of the rating, not a single task. Conduct notes:\n"
        f"- ASSIGNED SCENARIO (open the exam by presenting this, then thread questions through it "
        f"where natural): {scenario_text}\n"
        "- Transition between areas the way a DPE does: a one-line bridge ('Let's talk about your "
        "avionics...'), never a meta-comment about 'the plan' or 'the app'.\n"
        "- Relate questions to the assigned scenario whenever the element allows it; ask "
        "standalone questions when it doesn't."
    )


def _system_prompt(session: ChatSession, context: str) -> str:
    student_label = _student_label(session.task_code)
    if session.mode in (SessionMode.CHECKRIDE, SessionMode.MOCK_ORAL):
        prompt = _checkride_system_prompt(context, session, student_label)
        if session.mode == SessionMode.MOCK_ORAL:
            prompt += _mock_oral_block(session)
    else:
        prompt = _tutor_system_prompt(context, student_label)
    return prompt + _plan_block(session)


def _to_api_messages(session: ChatSession, user_message: str | None) -> list[dict]:
    messages = [{"role": m.role.value, "content": m.content} for m in session.messages]
    if user_message is not None:
        messages.append({"role": "user", "content": user_message})
    if not messages:
        messages = [{"role": "user", "content": "Begin the session with your first question."}]
    return messages


def stream_turn(
    session: ChatSession, user_message: str | None
) -> Generator[str, None, tuple[str, dict | None, list[dict]]]:
    """Yields text deltas as they arrive. The generator's return value (retrievable
    via StopIteration.value) is (full_text, evaluation | None, sources) once exhausted."""
    context, source_map = build_context(session.task_code)
    client = _get_client()
    with client.messages.stream(
        model=MODEL,
        max_tokens=MAX_TOKENS,
        system=_system_prompt(session, context),
        tools=[RECORD_PROGRESS_TOOL, CITE_SOURCES_TOOL],
        messages=_to_api_messages(session, user_message),
    ) as stream:
        for text in stream.text_stream:
            yield text
        final = stream.get_final_message()

    full_text = "".join(block.text for block in final.content if block.type == "text")
    evaluation = next(
        (block.input for block in final.content if block.type == "tool_use" and block.name == "record_progress"),
        None,
    )
    cite_input = next(
        (block.input for block in final.content if block.type == "tool_use" and block.name == "cite_sources"),
        None,
    )
    tags = cite_input.get("tags", []) if cite_input else []
    sources = [source_map[tag] for tag in tags if tag in source_map]
    return full_text, evaluation, sources
