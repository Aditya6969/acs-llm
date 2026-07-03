"""Structural regression tests for the ACS parser, run against the real downloaded
FAA-S-ACS-8C PDF (skipped if it hasn't been fetched yet)."""
import pytest

from pipeline.parse_acs import parse_acs_pdf
from pipeline.schema import ElementKind
from pipeline.sources import get_source

ACS_SOURCE = get_source("acs-8c")


@pytest.fixture(scope="module")
def doc():
    if not ACS_SOURCE.raw_path.exists():
        pytest.skip("acs-8c PDF not fetched -- run `python -m pipeline.cli fetch acs-8c` first")
    return parse_acs_pdf(ACS_SOURCE.raw_path)


def test_areas_of_operation_count(doc):
    # Instrument Rating - Airplane ACS defines 8 Areas of Operation (I-VIII).
    assert len(doc.areas) == 8
    assert [a.code for a in doc.areas] == [f"IR.{r}" for r in
        ("I", "II", "III", "IV", "V", "VI", "VII", "VIII")]


def test_every_task_has_all_element_kinds(doc):
    for area in doc.areas:
        assert area.tasks, f"{area.code} has no tasks"
        for task in area.tasks:
            kinds = {e.kind for e in task.elements}
            for kind in ElementKind:
                assert kind in kinds, f"{task.code} ({task.title}) missing {kind.value} elements"


def test_known_task_codes_exist(doc):
    all_task_codes = {t.code for a in doc.areas for t in a.tasks}
    for expected in ("IR.I.A", "IR.I.B", "IR.I.C", "IR.VI.B", "IR.VIII.A"):
        assert expected in all_task_codes


def test_known_element_present_with_expected_text(doc):
    task = next(t for a in doc.areas for t in a.tasks if t.code == "IR.I.A")
    element = next(e for e in task.elements if e.code == "IR.I.A.K1")
    assert "recency of experience" in element.text.lower()


def test_element_codes_are_well_formed(doc):
    for area in doc.areas:
        for task in area.tasks:
            for element in task.elements:
                assert element.code.startswith(task.code + ".")
