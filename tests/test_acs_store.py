"""Tests for the multi-rating ACS store (runs against the committed
data/processed/acs/*.json artifacts)."""
from api import acs_store


def test_get_ratings_ordered():
    ratings = [r["id"] for r in acs_store.get_ratings()]
    assert ratings == ["acs-6c", "acs-8c", "acs-7b"]


def test_get_acs_source_ids_matches_ratings():
    assert acs_store.get_acs_source_ids() == [r["id"] for r in acs_store.get_ratings()]


def test_get_areas_scoped_to_rating():
    ir_areas = acs_store.get_areas("acs-8c")
    assert all(a.code.startswith("IR.") for a in ir_areas)
    pa_areas = acs_store.get_areas("acs-6c")
    assert all(a.code.startswith("PA.") for a in pa_areas)


def test_get_areas_unknown_rating_is_none():
    assert acs_store.get_areas("acs-nope") is None


def test_task_lookup_across_ratings():
    for code, rating_id in (("PA.I.A", "acs-6c"), ("IR.I.A", "acs-8c"), ("CA.I.A", "acs-7b")):
        task = acs_store.get_task(code)
        assert task is not None and task.code == code
        rating = acs_store.get_rating_for_task(code)
        assert rating is not None and rating["id"] == rating_id


def test_get_rating_for_unknown_task_is_none():
    assert acs_store.get_rating_for_task("XX.I.A") is None


def test_iter_all_areas_covers_every_rating():
    prefixes = {a.code.split(".")[0] for a in acs_store.iter_all_areas()}
    assert prefixes == {"PA", "IR", "CA"}
