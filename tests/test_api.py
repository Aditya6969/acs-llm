import os

import pytest
from fastapi.testclient import TestClient

from api.main import app

client = TestClient(app)


def test_health():
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_list_areas():
    resp = client.get("/acs/areas")
    assert resp.status_code == 200
    areas = resp.json()
    assert len(areas) == 8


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
