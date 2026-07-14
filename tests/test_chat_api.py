import json
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from api.auth import get_current_user
from api.db import get_db
from api.main import app
from api.models import Base, User

engine = create_engine(
    "sqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
Base.metadata.create_all(bind=engine)

FAKE_USER_ID = uuid.uuid4()


def _override_get_db():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


def _override_get_current_user():
    db = TestingSessionLocal()
    try:
        user = db.query(User).filter(User.id == FAKE_USER_ID).first()
        if user is None:
            user = User(id=FAKE_USER_ID, clerk_user_id="test-clerk-user", email="test@example.com")
            db.add(user)
            db.commit()
            db.refresh(user)
        return user
    finally:
        db.close()


app.dependency_overrides[get_db] = _override_get_db
app.dependency_overrides[get_current_user] = _override_get_current_user

client = TestClient(app)


@pytest.fixture(autouse=True)
def no_plan_by_default(monkeypatch):
    """Sessions in these tests run the improvised (plan=None) flow regardless of
    whether a real question bank exists on disk -- plan-mode behavior gets its
    own explicit tests with a controlled fake bank below."""
    from api.routers import chat as chat_router

    monkeypatch.setattr(chat_router.session_plan, "build_plan", lambda db, user_id, task_code: None)


def test_create_and_list_session():
    resp = client.post("/chat/sessions", json={"task_code": "IR.I.A"})
    assert resp.status_code == 200
    session_id = resp.json()["id"]

    resp = client.get("/chat/sessions")
    assert resp.status_code == 200
    assert any(s["id"] == session_id for s in resp.json())


def test_create_session_unknown_task_code():
    resp = client.post("/chat/sessions", json={"task_code": "NOPE"})
    assert resp.status_code == 404


def test_create_session_defaults_to_tutor_mode():
    resp = client.post("/chat/sessions", json={"task_code": "IR.I.A"})
    assert resp.json()["mode"] == "tutor"


def test_create_checkride_session_persists_mode():
    resp = client.post("/chat/sessions", json={"task_code": "IR.I.A", "mode": "checkride"})
    assert resp.json()["mode"] == "checkride"


def test_checkride_session_auto_ends_on_full_coverage(monkeypatch):
    from api import chat_llm
    from api.acs_store import get_task

    task = get_task("IR.VIII.A")
    element_codes = [e.code for e in task.elements]
    assert len(element_codes) >= 2

    evaluations = [
        {
            "elements_addressed": [{"element_code": code, "demonstrated": True}],
            "overall_quality": "strong",
            "missed_concepts": [],
            "checkride_result": "pass",
        }
        for code in element_codes
    ]
    call_count = {"n": 0}

    def fake_stream_turn(session, user_message):
        idx = call_count["n"]
        call_count["n"] += 1

        def gen():
            yield "graded"
            return ("graded", evaluations[idx], [])

        return gen()

    monkeypatch.setattr(chat_llm, "stream_turn", fake_stream_turn)

    session_id = client.post("/chat/sessions", json={"task_code": "IR.VIII.A", "mode": "checkride"}).json()["id"]

    last_event = None
    for _ in element_codes:
        resp = client.post(f"/chat/sessions/{session_id}/respond", json={"content": "my answer"})
        assert resp.status_code == 200
        data_lines = [line for line in resp.text.split("\n") if line.startswith("data: ")]
        last_event = json.loads(data_lines[-1][len("data: ") :])

    assert last_event["session_complete"] is True
    assert last_event["task_progress"]["elements_touched"] == last_event["task_progress"]["elements_total"]

    resp = client.get(f"/chat/sessions/{session_id}")
    assert resp.json()["ended_at"] is not None


def test_respond_sources_round_trip(monkeypatch):
    from api import chat_llm

    fake_sources = [
        {
            "source_id": "ifh-15b",
            "doc_title": "Instrument Flying Handbook (FAA-H-8083-15B)",
            "section_path": "Chapter 5",
            "page_start": 42,
            "page_end": 43,
            "url": "https://example.com/ifh.pdf#page=42",
            "locator": "Some locator text.",
        }
    ]

    def fake_stream_turn(session, user_message):
        def gen():
            yield "here is a question"
            return ("here is a question", None, fake_sources)

        return gen()

    monkeypatch.setattr(chat_llm, "stream_turn", fake_stream_turn)

    session_id = client.post("/chat/sessions", json={"task_code": "IR.I.A"}).json()["id"]
    resp = client.post(f"/chat/sessions/{session_id}/respond", json={})
    assert resp.status_code == 200
    data_lines = [line for line in resp.text.split("\n") if line.startswith("data: ")]
    done_event = json.loads(data_lines[-1][len("data: ") :])
    assert done_event["sources"] == fake_sources

    resp = client.get(f"/chat/sessions/{session_id}/messages")
    assert resp.json()[0]["sources"] == fake_sources


def test_post_and_list_messages():
    session_id = client.post("/chat/sessions", json={"task_code": "IR.I.B"}).json()["id"]

    client.post(f"/chat/sessions/{session_id}/messages", json={"content": "first message"})
    client.post(f"/chat/sessions/{session_id}/messages", json={"content": "second message"})

    resp = client.get(f"/chat/sessions/{session_id}/messages")
    assert resp.status_code == 200
    messages = resp.json()
    assert [m["content"] for m in messages] == ["first message", "second message"]
    assert all(m["role"] == "user" for m in messages)


def test_session_detail_includes_messages():
    session_id = client.post("/chat/sessions", json={"task_code": "IR.I.C"}).json()["id"]
    client.post(f"/chat/sessions/{session_id}/messages", json={"content": "hello"})

    resp = client.get(f"/chat/sessions/{session_id}")
    assert resp.status_code == 200
    body = resp.json()
    assert body["task_code"] == "IR.I.C"
    assert len(body["messages"]) == 1


def test_end_session_sets_ended_at():
    session_id = client.post("/chat/sessions", json={"task_code": "IR.II.B"}).json()["id"]

    resp = client.get(f"/chat/sessions/{session_id}")
    assert resp.json()["ended_at"] is None

    resp = client.post(f"/chat/sessions/{session_id}/end")
    assert resp.status_code == 200
    assert resp.json()["ended_at"] is not None

    # ending again is a no-op, not an error
    resp = client.post(f"/chat/sessions/{session_id}/end")
    assert resp.status_code == 200


def test_respond_on_ended_session_is_409():
    session_id = client.post("/chat/sessions", json={"task_code": "IR.II.C"}).json()["id"]
    client.post(f"/chat/sessions/{session_id}/end")

    resp = client.post(f"/chat/sessions/{session_id}/respond", json={"content": "hello?"})
    assert resp.status_code == 409


def test_delete_session_removes_it_and_its_messages():
    from api.models import ChatMessage

    session_id = client.post("/chat/sessions", json={"task_code": "IR.II.A"}).json()["id"]
    client.post(f"/chat/sessions/{session_id}/messages", json={"content": "hello"})

    resp = client.delete(f"/chat/sessions/{session_id}")
    assert resp.status_code == 204

    assert client.get(f"/chat/sessions/{session_id}").status_code == 404

    db = TestingSessionLocal()
    try:
        assert db.query(ChatMessage).filter(ChatMessage.session_id == uuid.UUID(session_id)).count() == 0
    finally:
        db.close()


def test_delete_other_users_session_is_not_found():
    other_user_id = uuid.uuid4()
    db = TestingSessionLocal()
    other_user = User(id=other_user_id, clerk_user_id="other-clerk-user-2", email="other2@example.com")
    db.add(other_user)
    db.commit()

    from api.models import ChatSession

    other_session = ChatSession(user_id=other_user_id, task_code="IR.II.A")
    db.add(other_session)
    db.commit()
    db.refresh(other_session)
    other_session_id = other_session.id
    db.close()

    resp = client.delete(f"/chat/sessions/{other_session_id}")
    assert resp.status_code == 404


def test_other_users_session_is_not_found():
    other_user_id = uuid.uuid4()
    db = TestingSessionLocal()
    other_user = User(id=other_user_id, clerk_user_id="other-clerk-user", email="other@example.com")
    db.add(other_user)
    db.commit()

    from api.models import ChatSession

    other_session = ChatSession(user_id=other_user_id, task_code="IR.II.A")
    db.add(other_session)
    db.commit()
    db.refresh(other_session)
    other_session_id = other_session.id
    db.close()

    resp = client.get(f"/chat/sessions/{other_session_id}")
    assert resp.status_code == 404
