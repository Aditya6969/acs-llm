"""Unit tests for the generator's deterministic validation and judge-rejection
rules -- pure functions, no API calls."""
from pipeline.generate_questions import (
    _GenKeyPoint,
    _GenOutput,
    _GenQuestion,
    _JudgedKeyPoint,
    _JudgedQuestion,
    _JudgeOutput,
    _judge_problems,
    _leaks,
    _validate,
)


def _q(question="Explain the thing in a scenario.", kp_chunks=("c-1", "c-2"), follow_ups=("probe?",)):
    return _GenQuestion(
        question=question,
        key_points=[_GenKeyPoint(text=f"fact {i}", source_chunk_id=c) for i, c in enumerate(kp_chunks)],
        follow_ups=list(follow_ups),
        difficulty="standard",
    )


RETRIEVED = {"c-1", "c-2", "c-3"}


def test_validate_accepts_clean_output():
    out = _GenOutput(selected_chunk_ids=["c-1", "c-2"], questions=[_q()])
    assert _validate(out, RETRIEVED, "element text") == []


def test_validate_rejects_selection_outside_retrieved():
    out = _GenOutput(selected_chunk_ids=["c-1", "c-99"], questions=[_q()])
    problems = _validate(out, RETRIEVED, "element text")
    assert any("c-99" in p for p in problems)


def test_validate_rejects_citation_outside_selection():
    # c-3 was retrieved but NOT selected -- citing it must fail
    out = _GenOutput(selected_chunk_ids=["c-1"], questions=[_q(kp_chunks=("c-1", "c-3"))])
    problems = _validate(out, RETRIEVED, "element text")
    assert any("not in your selected_chunk_ids" in p for p in problems)


def test_validate_rejects_empty_selection():
    out = _GenOutput(selected_chunk_ids=[], questions=[_q(kp_chunks=("c-1", "c-2"))])
    problems = _validate(out, RETRIEVED, "element text")
    assert any("selected_chunk_ids is empty" in p for p in problems)


def test_leak_lint_exempts_element_topic_words():
    element = "Windshear and microburst hazards"
    question = "You're on final and encounter windshear from a microburst -- what do you do?"
    key_point = "A microburst is the most severe type of low-level windshear"
    # topic words (windshear, microburst) exempted -> remaining distinctive words don't overlap enough
    assert not _leaks(question, key_point, element)


def test_judge_rejects_unsupported_key_point_and_implausible_question():
    out = _GenOutput(selected_chunk_ids=["c-1"], questions=[_q(kp_chunks=("c-1",)), _q(kp_chunks=("c-1",))])
    judged = _JudgeOutput(
        element_is_definitional=False,
        key_points=[
            _JudgedKeyPoint(question_index=1, key_point_index=1, supported=False),
            _JudgedKeyPoint(question_index=2, key_point_index=1, supported=True),
        ],
        questions=[
            _JudgedQuestion(question_index=1, level="application", plausibility=4),
            _JudgedQuestion(question_index=2, level="understanding", plausibility=2),
        ],
    )
    problems = _judge_problems(judged, out)
    assert any("NOT supported" in p for p in problems)
    assert any("implausible" in p for p in problems)


def test_judge_rejects_rote_unless_definitional():
    out = _GenOutput(selected_chunk_ids=["c-1"], questions=[_q(kp_chunks=("c-1",))])
    judged_rote = _JudgeOutput(
        element_is_definitional=False,
        key_points=[_JudgedKeyPoint(question_index=1, key_point_index=1, supported=True)],
        questions=[_JudgedQuestion(question_index=1, level="rote", plausibility=4)],
    )
    assert any("rote" in p for p in _judge_problems(judged_rote, out))

    judged_ok = judged_rote.model_copy(update={"element_is_definitional": True})
    assert _judge_problems(judged_ok, out) == []
