"""Allow-list of approved FAA / eCFR sources for the Instrument Rating - Airplane track.

Nothing is ever fetched by this pipeline unless it is listed here. This module is the
single point of control for "approved sources only".
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
RAW_DIR = DATA_DIR / "raw"
PROCESSED_DIR = DATA_DIR / "processed"
MANIFEST_PATH = DATA_DIR / "sources" / "manifest.yaml"


@dataclass(frozen=True)
class Source:
    id: str
    title: str
    category: str  # "acs" | "handbook" | "regulation"
    parser: str  # "acs" | "handbook" | "ecfr"
    raw_path: Path
    url: str | None = None  # None for eCFR sources, which resolve their URL dynamically
    ecfr_part: int | None = None


SOURCES: list[Source] = [
    Source(
        id="acs-8c",
        title="Instrument Rating - Airplane Airman Certification Standards (FAA-S-ACS-8C)",
        category="acs",
        parser="acs",
        url="https://www.faa.gov/training_testing/testing/acs/instrument_rating_airplane_acs_8.pdf",
        raw_path=RAW_DIR / "acs" / "FAA-S-ACS-8C.pdf",
    ),
    Source(
        id="acs-6c",
        title="Private Pilot for Airplane Category Airman Certification Standards (FAA-S-ACS-6C)",
        category="acs",
        parser="acs",
        url="https://www.faa.gov/training_testing/testing/acs/private_airplane_acs_6.pdf",
        raw_path=RAW_DIR / "acs" / "FAA-S-ACS-6C.pdf",
    ),
    Source(
        id="acs-7b",
        title="Commercial Pilot for Airplane Category Airman Certification Standards (FAA-S-ACS-7B)",
        category="acs",
        parser="acs",
        url="https://www.faa.gov/training_testing/testing/acs/commercial_airplane_acs_7.pdf",
        raw_path=RAW_DIR / "acs" / "FAA-S-ACS-7B.pdf",
    ),
    Source(
        id="afh-3c",
        title="Airplane Flying Handbook (FAA-H-8083-3C)",
        category="handbook",
        parser="handbook",
        url="https://www.faa.gov/sites/faa.gov/files/regulations_policies/handbooks_manuals/aviation/airplane_handbook/00_afh_full.pdf",
        raw_path=RAW_DIR / "handbooks" / "FAA-H-8083-3C.pdf",
    ),
    Source(
        id="phak-25c",
        title="Pilot's Handbook of Aeronautical Knowledge (FAA-H-8083-25C)",
        category="handbook",
        parser="handbook",
        url="https://www.faa.gov/regulations_policies/handbooks_manuals/aviation/faa-h-8083-25c.pdf",
        raw_path=RAW_DIR / "handbooks" / "FAA-H-8083-25C.pdf",
    ),
    Source(
        id="acs-companion",
        title="Airman Certification Standards Companion Guide for Pilots (FAA-G-ACS-2)",
        category="handbook",
        parser="handbook",
        url="https://www.faa.gov/training_testing/testing/acs/acs_companion_guide_pilots.pdf",
        raw_path=RAW_DIR / "handbooks" / "FAA-G-ACS-2.pdf",
    ),
    Source(
        id="ifh-15b",
        title="Instrument Flying Handbook (FAA-H-8083-15B)",
        category="handbook",
        parser="handbook",
        url="https://www.faa.gov/sites/faa.gov/files/regulations_policies/handbooks_manuals/aviation/FAA-H-8083-15B.pdf",
        raw_path=RAW_DIR / "handbooks" / "FAA-H-8083-15B.pdf",
    ),
    Source(
        id="iph-16b",
        title="Instrument Procedures Handbook (FAA-H-8083-16B)",
        category="handbook",
        parser="handbook",
        url="https://www.faa.gov/sites/faa.gov/files/regulations_policies/handbooks_manuals/aviation/instrument_procedures_handbook/FAA-H-8083-16B.pdf",
        raw_path=RAW_DIR / "handbooks" / "FAA-H-8083-16B.pdf",
    ),
    Source(
        id="aim",
        title="Aeronautical Information Manual",
        category="handbook",
        parser="handbook",
        url="https://www.faa.gov/air_traffic/publications/media/aim.pdf",
        raw_path=RAW_DIR / "regulations" / "AIM.pdf",
    ),
    Source(
        id="acug",
        title="FAA Aeronautical Chart Users' Guide",
        category="handbook",
        parser="handbook",
        url="https://aeronav.faa.gov/user_guide/cug-complete_20260122.pdf",
        raw_path=RAW_DIR / "handbooks" / "Chart-Users-Guide.pdf",
    ),
    Source(
        id="awh-28b",
        title="Aviation Weather Handbook (FAA-H-8083-28B)",
        category="handbook",
        parser="handbook",
        url="https://www.faa.gov/sites/faa.gov/files/FAA-H-8083-28B.pdf",
        raw_path=RAW_DIR / "handbooks" / "FAA-H-8083-28B.pdf",
    ),
    Source(
        id="rmh-2a",
        title="Risk Management Handbook (FAA-H-8083-2A)",
        category="handbook",
        parser="handbook",
        url="https://www.faa.gov/sites/faa.gov/files/2022-06/risk_management_handbook_2A.pdf",
        raw_path=RAW_DIR / "handbooks" / "FAA-H-8083-2A.pdf",
    ),
    Source(
        id="ac-61-98e",
        title="AC 61-98E - Currency Requirements and Guidance for the Flight Review and Instrument Proficiency Check",
        category="handbook",
        parser="handbook",
        url="https://www.faa.gov/documentLibrary/media/Advisory_Circular/AC_61-98E.pdf",
        raw_path=RAW_DIR / "handbooks" / "AC-61-98E.pdf",
    ),
    Source(
        id="ac-91-74b",
        title="AC 91-74B - Pilot Guide: Flight in Icing Conditions",
        category="handbook",
        parser="handbook",
        url="https://www.faa.gov/documentlibrary/media/advisory_circular/ac_91-74b.pdf",
        raw_path=RAW_DIR / "handbooks" / "AC-91-74B.pdf",
    ),
    # -- Doctrine sources: define HOW examiners test (question style, oral conduct).
    # Parsed to data/processed/doctrine/, which is deliberately outside the dirs
    # that embed/tag glob -- doctrine text must never surface as a student-facing
    # citation. Consumed only by the examiner-doctrine distillation (see
    # pipeline/distill_doctrine.py) that shapes question generation and judging.
    Source(
        id="aih-9b",
        title="Aviation Instructor's Handbook (FAA-H-8083-9B)",
        category="doctrine",
        parser="handbook",
        url="https://www.faa.gov/sites/faa.gov/files/regulations_policies/handbooks_manuals/aviation/aviation_instructors_handbook/aviation_instructors_handbook.pdf",
        raw_path=RAW_DIR / "doctrine" / "FAA-H-8083-9B.pdf",
    ),
    Source(
        id="ptc-8900",
        title="FAA Order 8900.2C - General Aviation Airman Designee Handbook (cancelled order; used as practical-test-conduct reference)",
        category="doctrine",
        parser="handbook",
        url="https://www.faa.gov/documentLibrary/media/Order/FAA_Order_8900.2C.pdf",
        raw_path=RAW_DIR / "doctrine" / "FAA-Order-8900.2C.pdf",
    ),
    Source(
        id="cfr-61",
        title="14 CFR Part 61 - Certification: Pilots, Flight Instructors, and Ground Instructors",
        category="regulation",
        parser="ecfr",
        raw_path=RAW_DIR / "regulations" / "14-CFR-Part-61.xml",
        ecfr_part=61,
    ),
    Source(
        id="cfr-91",
        title="14 CFR Part 91 - General Operating and Flight Rules",
        category="regulation",
        parser="ecfr",
        raw_path=RAW_DIR / "regulations" / "14-CFR-Part-91.xml",
        ecfr_part=91,
    ),
]

_BY_ID = {s.id: s for s in SOURCES}


def get_source(source_id: str) -> Source:
    try:
        return _BY_ID[source_id]
    except KeyError:
        raise KeyError(f"Unknown source id: {source_id!r}. Not on the approved source list.")
