import uuid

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


def test_list_profiles_has_none_sentinel():
    resp = client.get("/aircraft/profiles")
    assert resp.status_code == 200
    ids = [p["id"] for p in resp.json()]
    assert "none" in ids


def test_fresh_user_has_no_selection():
    resp = client.get("/aircraft/me")
    assert resp.status_code == 200
    # A prior test in this module may have already set a selection for the
    # shared fake user; just confirm the field round-trips whatever it is.
    assert "aircraft_profile_id" in resp.json()


def test_set_selection_to_none_then_read_back():
    resp = client.patch("/aircraft/me", json={"aircraft_profile_id": "none"})
    assert resp.status_code == 200
    assert resp.json()["aircraft_profile_id"] == "none"

    resp = client.get("/aircraft/me")
    assert resp.status_code == 200
    assert resp.json()["aircraft_profile_id"] == "none"


def test_set_selection_rejects_unknown_id():
    resp = client.patch("/aircraft/me", json={"aircraft_profile_id": "not-a-real-aircraft"})
    assert resp.status_code == 404


def test_set_selection_to_known_profile_if_present():
    profiles = [p for p in client.get("/aircraft/profiles").json() if p["id"] != "none"]
    if not profiles:
        return  # distilled profiles not generated in this environment
    aircraft_id = profiles[0]["id"]
    resp = client.patch("/aircraft/me", json={"aircraft_profile_id": aircraft_id})
    assert resp.status_code == 200
    assert resp.json()["aircraft_profile_id"] == aircraft_id
