"""Plan-of-action session tests: deterministic advancement, key-point id
sanitization, and completion when the plan is exhausted. Uses a controlled fake
bank/plan so the tests don't depend on the generated bank on disk."""
import json
import uuid

import pytest

from pipeline.schema import BankQuestion, KeyPoint

from tests.test_chat_api import TestingSessionLocal, client  # reuse the wired app/client


FAKE_QUESTIONS = {
    "IR.T.A.K1-q1": BankQuestion(
        id="IR.T.A.K1-q1",
        element_code="IR.T.A.K1",
        question="Q1?",
        key_points=[
            KeyPoint(id="IR.T.A.K1-q1-kp1", text="point one", source_chunk_id="c-1"),
            KeyPoint(id="IR.T.A.K1-q1-kp2", text="point two", source_chunk_id="c-2"),
        ],
        follow_ups=["probe one"],
        difficulty="standard",
    ),
    "IR.T.A.K2-q1": BankQuestion(
        id="IR.T.A.K2-q1",
        element_code="IR.T.A.K2",
        question="Q2?",
        key_points=[KeyPoint(id="IR.T.A.K2-q1-kp1", text="point", source_chunk_id="c-3")],
        follow_ups=["probe"],
        difficulty="basic",
    ),
}

FAKE_PLAN = [
    {"element_code": "IR.T.A.K1", "question_id": "IR.T.A.K1-q1"},
    {"element_code": "IR.T.A.K2", "question_id": "IR.T.A.K2-q1"},
]


@pytest.fixture()
def plan_session(monkeypatch):
    """A session created against the fake two-element plan."""
    from api.routers import chat as chat_router

    monkeypatch.setattr(chat_router.session_plan, "build_plan", lambda db, user_id, task_code: FAKE_PLAN)
    monkeypatch.setattr(chat_router.question_store, "get_question", FAKE_QUESTIONS.get)
    from api import chat_llm

    monkeypatch.setattr(chat_llm.question_store, "get_question", FAKE_QUESTIONS.get)

    resp = client.post("/chat/sessions", json={"task_code": "IR.I.A"})
    assert resp.status_code == 200
    return resp.json()["id"]


def _evaluation(element_code, quality, hit=(), missed=(), checkride_result=None):
    ev = {
        "elements_addressed": [{"element_code": element_code, "demonstrated": quality in ("strong", "adequate")}],
        "overall_quality": quality,
        "missed_concepts": [],
        "key_points_hit": list(hit),
        "key_points_missed": list(missed),
    }
    if checkride_result:
        ev["checkride_result"] = checkride_result
    return ev


def _respond_with(monkeypatch, evaluations):
    """Patch stream_turn to pop evaluations off a list, one per call."""
    from api import chat_llm

    queue = list(evaluations)

    def fake_stream_turn(session, user_message):
        evaluation = queue.pop(0)

        def gen():
            yield "graded"
            return ("graded", evaluation, [])

        return gen()

    monkeypatch.setattr(chat_llm, "stream_turn", fake_stream_turn)


def _last_done_event(resp):
    lines = [line for line in resp.text.split("\n") if line.startswith("data: ")]
    return json.loads(lines[-1][len("data: ") :])


def test_plan_is_stored_on_session(plan_session):
    body = client.get(f"/chat/sessions/{plan_session}").json()
    assert body["plan"] == FAKE_PLAN
    assert body["plan_index"] == 0


def test_plan_advances_only_when_element_complete(monkeypatch, plan_session):
    _respond_with(
        monkeypatch,
        [
            _evaluation("IR.T.A.K1", "weak", missed=["IR.T.A.K1-q1-kp1"]),      # stays
            _evaluation("IR.T.A.K1", "adequate", hit=["IR.T.A.K1-q1-kp1"]),    # advances
            _evaluation("IR.T.A.K2", "strong", hit=["IR.T.A.K2-q1-kp1"]),      # advances -> complete
        ],
    )

    resp = client.post(f"/chat/sessions/{plan_session}/respond", json={"content": "a1"})
    assert _last_done_event(resp)["session_complete"] is False
    assert client.get(f"/chat/sessions/{plan_session}").json()["plan_index"] == 0

    resp = client.post(f"/chat/sessions/{plan_session}/respond", json={"content": "a2"})
    assert _last_done_event(resp)["session_complete"] is False
    assert client.get(f"/chat/sessions/{plan_session}").json()["plan_index"] == 1

    resp = client.post(f"/chat/sessions/{plan_session}/respond", json={"content": "a3"})
    assert _last_done_event(resp)["session_complete"] is True
    body = client.get(f"/chat/sessions/{plan_session}").json()
    assert body["plan_index"] == 2
    assert body["ended_at"] is not None


def test_tutor_advances_after_three_failed_attempts(monkeypatch, plan_session):
    _respond_with(
        monkeypatch,
        [
            _evaluation("IR.T.A.K1", "weak"),
            _evaluation("IR.T.A.K1", "incorrect"),
            _evaluation("IR.T.A.K1", "weak"),  # 3rd graded attempt -> advance anyway
        ],
    )
    client.post(f"/chat/sessions/{plan_session}/respond", json={"content": "a1"})
    client.post(f"/chat/sessions/{plan_session}/respond", json={"content": "a2"})
    client.post(f"/chat/sessions/{plan_session}/respond", json={"content": "a3"})
    assert client.get(f"/chat/sessions/{plan_session}").json()["plan_index"] == 1


def test_invalid_key_point_ids_are_dropped(monkeypatch, plan_session):
    _respond_with(
        monkeypatch,
        [
            _evaluation(
                "IR.T.A.K1",
                "adequate",
                hit=["IR.T.A.K1-q1-kp1", "hallucinated-kp"],
                missed=["IR.T.A.K1-q1-kp2", "also-fake"],
            )
        ],
    )
    client.post(f"/chat/sessions/{plan_session}/respond", json={"content": "a1"})
    messages = client.get(f"/chat/sessions/{plan_session}/messages").json()
    evaluation = messages[-1]["evaluation"]
    assert evaluation["key_points_hit"] == ["IR.T.A.K1-q1-kp1"]
    assert evaluation["key_points_missed"] == ["IR.T.A.K1-q1-kp2"]


def test_checkride_plan_advances_on_result(monkeypatch):
    from api.routers import chat as chat_router

    # single-element plan in checkride mode
    plan = [FAKE_PLAN[0]]

    from api import chat_llm

    chat_router_patch = pytest.MonkeyPatch()
    try:
        chat_router_patch.setattr(chat_router.session_plan, "build_plan", lambda db, u, t: plan)
        chat_router_patch.setattr(chat_router.question_store, "get_question", FAKE_QUESTIONS.get)
        chat_router_patch.setattr(chat_llm.question_store, "get_question", FAKE_QUESTIONS.get)
        session_id = client.post(
            "/chat/sessions", json={"task_code": "IR.I.A", "mode": "checkride"}
        ).json()["id"]

        queue = [
            _evaluation("IR.T.A.K1", "incorrect"),  # mid-retry: no result yet -> stays
            _evaluation("IR.T.A.K1", "incorrect", checkride_result="fail"),  # fail -> advance -> complete
        ]

        def fake_stream_turn(session, user_message):
            evaluation = queue.pop(0)

            def gen():
                yield "graded"
                return ("graded", evaluation, [])

            return gen()

        chat_router_patch.setattr(chat_llm, "stream_turn", fake_stream_turn)

        resp = client.post(f"/chat/sessions/{session_id}/respond", json={"content": "a1"})
        assert _last_done_event(resp)["session_complete"] is False

        resp = client.post(f"/chat/sessions/{session_id}/respond", json={"content": "a2"})
        assert _last_done_event(resp)["session_complete"] is True
    finally:
        chat_router_patch.undo()
