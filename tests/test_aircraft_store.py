from api import aircraft_store


def test_list_profiles_includes_none_sentinel():
    profiles = aircraft_store.list_profiles()
    ids = [p["id"] for p in profiles]
    assert "none" in ids
    assert ids[-1] == "none"  # sentinel always listed last
    for p in profiles:
        assert p["id"]
        assert p["display_name"]


def test_is_valid_selection_none_always_valid():
    assert aircraft_store.is_valid_selection("none")


def test_is_valid_selection_rejects_unknown_id():
    assert not aircraft_store.is_valid_selection("not-a-real-aircraft")


def test_get_profile_unknown_id_returns_none():
    assert aircraft_store.get_profile("not-a-real-aircraft") is None


def test_known_profiles_load_if_present():
    """If the distilled profiles are committed, they should load with the shape
    the rest of the app expects (non-empty topics/facts)."""
    for aircraft_id in ("pa28-181", "pa28-181-g1000"):
        profile = aircraft_store.get_profile(aircraft_id)
        if profile is None:
            continue  # not generated in this environment -- not a failure
        assert profile.display_name
        assert profile.topics
        for topic in profile.topics:
            assert topic.facts
