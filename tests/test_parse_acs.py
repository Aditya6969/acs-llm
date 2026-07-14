"""Structural regression tests for the ACS parser, run against the real downloaded
FAA ACS PDFs (each skipped if it hasn't been fetched yet)."""
import pytest

from pipeline.parse_acs import parse_acs_pdf
from pipeline.schema import ElementKind
from pipeline.sources import get_source

ACS_SOURCE_IDS = ["acs-6c", "acs-8c", "acs-7b"]
EXPECTED_PREFIX = {"acs-6c": "PA", "acs-8c": "IR", "acs-7b": "CA"}


def _parse(source_id):
    source = get_source(source_id)
    if not source.raw_path.exists():
        pytest.skip(f"{source_id} PDF not fetched -- run `python -m pipeline.cli fetch {source_id}` first")
    return parse_acs_pdf(source.raw_path, source.id, source.title)


@pytest.fixture(scope="module", params=ACS_SOURCE_IDS)
def any_doc(request):
    return _parse(request.param)


@pytest.fixture(scope="module")
def ir_doc():
    return _parse("acs-8c")


# -- Generic structural invariants, every rating --

def test_detected_prefix_matches_rating(any_doc):
    prefix = EXPECTED_PREFIX[any_doc.source_id]
    assert all(a.code.startswith(f"{prefix}.") for a in any_doc.areas)


def test_every_task_has_knowledge_and_risk_elements(any_doc):
    # Skills is legitimately absent from a few tasks (e.g. Spin Awareness:
    # "Skills: [Intentionally left blank]"), so only K and R are universal.
    for area in any_doc.areas:
        assert area.tasks, f"{area.code} has no tasks"
        for task in area.tasks:
            kinds = {e.kind for e in task.elements}
            for kind in (ElementKind.KNOWLEDGE, ElementKind.RISK_MANAGEMENT):
                assert kind in kinds, f"{task.code} ({task.title}) missing {kind.value} elements"


def test_element_codes_are_well_formed(any_doc):
    for area in any_doc.areas:
        for task in area.tasks:
            assert task.code.startswith(area.code + ".")
            for element in task.elements:
                assert element.code.startswith(task.code + ".")


# -- Rating-specific spot checks --

def test_instrument_areas_of_operation_count(ir_doc):
    # Instrument Rating - Airplane ACS defines 8 Areas of Operation (I-VIII).
    assert len(ir_doc.areas) == 8
    assert [a.code for a in ir_doc.areas] == [f"IR.{r}" for r in
        ("I", "II", "III", "IV", "V", "VI", "VII", "VIII")]


def test_instrument_known_task_codes_exist(ir_doc):
    all_task_codes = {t.code for a in ir_doc.areas for t in a.tasks}
    for expected in ("IR.I.A", "IR.I.B", "IR.I.C", "IR.VI.B", "IR.VIII.A"):
        assert expected in all_task_codes


def test_instrument_known_element_present_with_expected_text(ir_doc):
    task = next(t for a in ir_doc.areas for t in a.tasks if t.code == "IR.I.A")
    element = next(e for e in task.elements if e.code == "IR.I.A.K1")
    assert "recency of experience" in element.text.lower()


def test_private_has_twelve_areas():
    doc = _parse("acs-6c")
    assert len(doc.areas) == 12


def test_commercial_has_eleven_areas():
    doc = _parse("acs-7b")
    assert len(doc.areas) == 11
