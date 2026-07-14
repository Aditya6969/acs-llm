import uuid

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from api import progress_service
from api.auth import get_current_user
from api.db import get_db
from api.main import app
from api.models import Base, ElementProgress, EvaluationQuality, User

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


def test_task_progress_empty_before_any_evaluation():
    resp = client.get("/progress/tasks/IR.I.A")
    assert resp.status_code == 200
    body = resp.json()
    assert body["progress_pct"] == 0.0
    assert body["elements_touched"] == 0
    assert body["elements_total"] == 8


def test_task_progress_reflects_adequate_evaluations():
    db = TestingSessionLocal()
    db.add(
        ElementProgress(
            user_id=FAKE_USER_ID,
            element_code="IR.I.A.K1",
            task_code="IR.I.A",
            last_quality=EvaluationQuality.ADEQUATE,
            best_quality=EvaluationQuality.ADEQUATE,
            times_addressed=1,
        )
    )
    db.add(
        ElementProgress(
            user_id=FAKE_USER_ID,
            element_code="IR.I.A.K2",
            task_code="IR.I.A",
            last_quality=EvaluationQuality.STRONG,
            best_quality=EvaluationQuality.STRONG,
            times_addressed=2,
        )
    )
    db.add(
        ElementProgress(
            user_id=FAKE_USER_ID,
            element_code="IR.I.A.R1",
            task_code="IR.I.A",
            last_quality=EvaluationQuality.WEAK,
            best_quality=EvaluationQuality.WEAK,
            times_addressed=1,
        )
    )
    db.commit()
    db.close()

    resp = client.get("/progress/tasks/IR.I.A")
    assert resp.status_code == 200
    body = resp.json()
    # 8 elements total; 2 are strong/adequate (K1, K2); R1 is "weak" so doesn't count.
    assert body["progress_pct"] == 25.0
    assert body["elements_touched"] == 3
    assert body["elements_total"] == 8

    k1 = next(e for e in body["elements"] if e["element_code"] == "IR.I.A.K1")
    assert k1["best_quality"] == "adequate"
    assert k1["last_quality"] == "adequate"
    assert k1["times_addressed"] == 1


def test_apply_evaluation_best_quality_does_not_regress():
    db = TestingSessionLocal()
    user_id = uuid.uuid4()
    db.add(User(id=user_id, clerk_user_id="best-quality-user", email=""))
    db.commit()

    # First answer: strong. Second answer on the same element: weak.
    progress_service.apply_evaluation(
        db,
        user_id,
        "IR.I.B",
        {
            "elements_addressed": [{"element_code": "IR.I.B.K1", "demonstrated": True}],
            "overall_quality": "strong",
            "missed_concepts": [],
        },
    )
    progress_service.apply_evaluation(
        db,
        user_id,
        "IR.I.B",
        {
            "elements_addressed": [{"element_code": "IR.I.B.K1", "demonstrated": True}],
            "overall_quality": "weak",
            "missed_concepts": [],
        },
    )

    row = (
        db.query(ElementProgress)
        .filter(ElementProgress.user_id == user_id, ElementProgress.element_code == "IR.I.B.K1")
        .first()
    )
    assert row.last_quality == EvaluationQuality.WEAK
    assert row.best_quality == EvaluationQuality.STRONG  # best-ever, doesn't regress
    assert row.times_addressed == 2
    db.close()


def test_recency_factor_boundaries():
    from datetime import datetime, timedelta, timezone

    now = datetime(2026, 7, 14, tzinfo=timezone.utc)

    def at(days):
        return progress_service._recency_factor(now - timedelta(days=days), now=now)

    assert at(0) == 1.0
    assert at(30) == 1.0
    assert abs(at(60) - 0.75) < 1e-9  # midpoint of the linear decay
    assert at(90) == 0.5
    assert at(365) == 0.5  # floor


def test_points_based_score_beats_quality_fallback():
    from api.models import ElementProgress

    quality_only = ElementProgress(
        user_id=FAKE_USER_ID, element_code="X", task_code="T",
        last_quality=EvaluationQuality.ADEQUATE, best_quality=EvaluationQuality.ADEQUATE,
        times_addressed=1,
    )
    assert progress_service.element_score(quality_only) == 1.0

    partial_points = ElementProgress(
        user_id=FAKE_USER_ID, element_code="X", task_code="T",
        last_quality=EvaluationQuality.ADEQUATE, best_quality=EvaluationQuality.ADEQUATE,
        times_addressed=1, points_hit=3, points_total=4,
    )
    assert progress_service.element_score(partial_points) == 0.75


def test_apply_evaluation_keeps_best_points_ratio():
    db = TestingSessionLocal()
    user_id = uuid.uuid4()
    db.add(User(id=user_id, clerk_user_id="points-user", email=""))
    db.commit()

    def ev(quality, hit, missed):
        return {
            "elements_addressed": [{"element_code": "IR.I.B.K2", "demonstrated": True}],
            "overall_quality": quality,
            "missed_concepts": ["thing"],
            "key_points_hit": hit,
            "key_points_missed": missed,
        }

    progress_service.apply_evaluation(db, user_id, "IR.I.B", ev("adequate", ["a", "b", "c"], ["d"]))  # 3/4
    progress_service.apply_evaluation(db, user_id, "IR.I.B", ev("weak", ["a"], ["b", "c", "d"]))      # 1/4 -> keep 3/4

    row = (
        db.query(ElementProgress)
        .filter(ElementProgress.user_id == user_id, ElementProgress.element_code == "IR.I.B.K2")
        .first()
    )
    assert (row.points_hit, row.points_total) == (3, 4)
    assert row.last_missed_concepts == ["thing"]
    db.close()


def test_review_queue_and_next_task():
    resp = client.get("/progress/review-queue")
    assert resp.status_code == 200
    queue = resp.json()
    # the seeded weak IR.I.A.R1 row must be in the queue; strong/adequate fresh rows must not
    codes = [e["element_code"] for e in queue]
    assert "IR.I.A.R1" in codes
    assert "IR.I.A.K2" not in codes
    assert queue == sorted(queue, key=lambda e: e["score"])

    resp = client.get("/progress/next")
    assert resp.status_code == 200
    body = resp.json()
    assert body is not None
    # most recent activity is in the IR rating, so the recommendation stays there
    assert body["task_code"].startswith("IR.")
    assert body["rating_id"] == "acs-8c"


def test_task_progress_unknown_task_404():
    resp = client.get("/progress/tasks/NOPE")
    assert resp.status_code == 404


def test_list_task_progress_covers_every_acs_task():
    resp = client.get("/progress/tasks")
    assert resp.status_code == 200
    body = resp.json()
    # Cross-rating rollup: 61 Private + 22 Instrument + 60 Commercial tasks
    # (counts match tests/test_parse_acs.py).
    by_prefix = {}
    for t in body:
        by_prefix.setdefault(t["task_code"].split(".")[0], 0)
        by_prefix[t["task_code"].split(".")[0]] += 1
    assert by_prefix == {"PA": 61, "IR": 22, "CA": 60}
    ir_i_a = next(t for t in body if t["task_code"] == "IR.I.A")
    assert ir_i_a["progress_pct"] == 25.0
