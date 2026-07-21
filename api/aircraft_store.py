"""In-memory read-only index over the distilled aircraft profiles (one per
aircraft variant). Loaded once at import time from data/processed/aircraft/*.json
(pipeline.distill_aircraft's output -- restated facts, never the POH's own
text; see that module's docstring for why). Same pattern as api/acs_store.py:
this is static reference data, no database needed.

Missing the directory/files entirely is not an error -- the aircraft-picker
feature degrades to "no profiles available" rather than blocking API startup,
since (unlike the ACS corpus) it's optional content."""
from __future__ import annotations

from pipeline.schema import AircraftProfile
from pipeline.sources import PROCESSED_DIR

_AIRCRAFT_DIR = PROCESSED_DIR / "aircraft"

NONE_ID = "none"
NONE_DISPLAY_NAME = "None / other aircraft"

_PROFILES: dict[str, AircraftProfile] = {}
if _AIRCRAFT_DIR.exists():
    for _path in sorted(_AIRCRAFT_DIR.glob("*.json")):
        _profile = AircraftProfile.model_validate_json(_path.read_text(encoding="utf-8"))
        _PROFILES[_profile.id] = _profile


def list_profiles() -> list[dict]:
    """[{id, display_name}, ...] plus the synthetic "none" choice, for the picker."""
    return [{"id": p.id, "display_name": p.display_name} for p in _PROFILES.values()] + [
        {"id": NONE_ID, "display_name": NONE_DISPLAY_NAME}
    ]


def get_profile(aircraft_id: str) -> AircraftProfile | None:
    return _PROFILES.get(aircraft_id)


def is_valid_selection(aircraft_id: str) -> bool:
    return aircraft_id == NONE_ID or aircraft_id in _PROFILES
