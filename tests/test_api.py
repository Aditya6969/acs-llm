import os

import pytest
from fastapi.testclient import TestClient

from api.main import app

client = TestClient(app)


def test_health():
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_list_ratings():
    resp = client.get("/acs/ratings")
    assert resp.status_code == 200
    ratings = resp.json()
    assert [r["id"] for r in ratings] == ["acs-6c", "acs-8c", "acs-7b"]
    assert all(r["title"] for r in ratings)


def test_list_areas_requires_rating():
    resp = client.get("/acs/areas")
    assert resp.status_code == 422  # missing required query param


def test_list_areas_unknown_rating():
    resp = client.get("/acs/areas", params={"rating": "acs-nope"})
    assert resp.status_code == 404


def test_list_areas_instrument():
    resp = client.get("/acs/areas", params={"rating": "acs-8c"})
    assert resp.status_code == 200
    areas = resp.json()
    assert len(areas) == 8
    assert all(a["code"].startswith("IR.") for a in areas)


def test_list_areas_private_and_commercial():
    for rating, prefix in (("acs-6c", "PA."), ("acs-7b", "CA.")):
        resp = client.get("/acs/areas", params={"rating": rating})
        assert resp.status_code == 200
        areas = resp.json()
        assert len(areas) > 0
        assert all(a["code"].startswith(prefix) for a in areas)


def test_get_task():
    resp = client.get("/acs/tasks/IR.I.A")
    assert resp.status_code == 200
    assert resp.json()["title"] == "Pilot Qualifications"


def test_get_task_not_found():
    resp = client.get("/acs/tasks/NOPE")
    assert resp.status_code == 404


def test_get_element():
    resp = client.get("/acs/elements/IR.I.A.K1")
    assert resp.status_code == 200
    assert "recency of experience" in resp.json()["text"].lower()


def test_get_element_not_found():
    resp = client.get("/acs/elements/NOPE")
    assert resp.status_code == 404


@pytest.mark.skipif(not os.environ.get("OPENAI_API_KEY"), reason="OPENAI_API_KEY not set")
def test_search_holding_pattern():
    resp = client.post("/search", json={"query": "holding pattern entry procedures", "k": 3})
    assert resp.status_code == 200
    body = resp.json()
    assert body["query"] == "holding pattern entry procedures"
    assert len(body["results"]) == 3
    assert body["results"][0]["id"].startswith("IR.III.B")
