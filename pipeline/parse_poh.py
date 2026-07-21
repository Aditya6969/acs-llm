"""Local-only chunker for the two Piper PA-28-181 POH PDFs.

Unlike pipeline/parse_handbook.py, this does NOT feed the app's citable
corpus. POHs are manufacturer-copyrighted documents (unlike the public-domain
FAA sources everything else in pipeline/ is built on) -- their exact prose must
never be stored, embedded, or shown to a student. This module's output
(data/local_only/poh_raw/*.json) is a transient, gitignored scratch artifact:
it exists only so pipeline/distill_aircraft.py can read it once, on the
machine that has the source PDFs, and rewrite it into original wording. It is
never committed, never embedded, and never served by any endpoint. Delete and
re-run any time -- it's fully regenerable from data/raw/aircraft/*.pdf.

Chunking mirrors parse_handbook.py's word-window approach, but section
detection targets the POH's actual running header ("SECTION N" appears on one
of a page's first two lines) instead of "Chapter N". Section *titles* come
from a fixed lookup rather than parsing the noisy OCR'd header text, since
Piper's 10-section POH layout is standardized and confirmed against both PDFs.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import pdfplumber

from pipeline.parse_acs import clean_text
from pipeline.schema import Chunk, ChunkedDocument
from pipeline.sources import DATA_DIR, RAW_DIR

LOCAL_ONLY_DIR = DATA_DIR / "local_only" / "poh_raw"

CHUNK_WORDS = 700
OVERLAP_WORDS = 100

SECTION_RE = re.compile(r"SECTION\s+(\d+)")

# Standard Piper PA-28-181 POH section layout -- confirmed against both the
# steam-gauge and G1000 NXi editions' tables of contents.
SECTION_TITLES = {
    1: "General",
    2: "Limitations",
    3: "Emergency Procedures",
    4: "Normal Procedures",
    5: "Performance",
    6: "Weight and Balance",
    7: "Description and Operation of the Airplane and Its Systems",
    8: "Handling, Service and Maintenance",
    9: "Supplements",
    10: "Operating Tips",
}


@dataclass(frozen=True)
class AircraftSource:
    id: str
    title: str
    raw_path: Path


AIRCRAFT_SOURCES: list[AircraftSource] = [
    AircraftSource(
        id="pa28-181",
        title="Piper PA-28-181 Archer III (steam-gauge)",
        raw_path=RAW_DIR / "aircraft" / "Archer-III-POH.pdf",
    ),
    AircraftSource(
        id="pa28-181-g1000",
        title="Piper PA-28-181 Archer III (G1000 NXi)",
        raw_path=RAW_DIR / "aircraft" / "Archer-III-G1000-NXi-POH.pdf",
    ),
]

_BY_ID = {a.id: a for a in AIRCRAFT_SOURCES}


def get_aircraft_source(aircraft_id: str) -> AircraftSource:
    try:
        return _BY_ID[aircraft_id]
    except KeyError:
        raise KeyError(f"Unknown aircraft id: {aircraft_id!r}")


def _extract_pdf_pages(pdf_path: Path) -> list[tuple[int, str]]:
    pages: list[tuple[int, str]] = []
    with pdfplumber.open(pdf_path) as pdf:
        for i, page in enumerate(pdf.pages, start=1):
            text = page.extract_text() or ""
            pages.append((i, clean_text(text)))
    return pages


def _tagged_words(pages: list[tuple[int, str]]) -> list[tuple[str, int, int]]:
    """Flattens pages into (word, page_num, section_num) tuples. Table-of-
    contents pages (section mini-TOCs, front matter) are skipped entirely --
    they're page-number listings, not real content, and would just add noise
    to the distillation input."""
    tagged: list[tuple[str, int, int]] = []
    current_section = 0
    for page_num, text in pages:
        lines = text.split("\n")
        header_lines = " ".join(lines[:2])
        m = SECTION_RE.search(header_lines)
        if m:
            current_section = int(m.group(1))
        if lines and lines[0].strip().upper() == "TABLE OF CONTENTS":
            continue
        for line in lines:
            for word in line.strip().split():
                tagged.append((word, page_num, current_section))
    return tagged


def _chunk_tagged_words(tagged: list[tuple[str, int, int]], source_id: str, doc_title: str) -> list[Chunk]:
    chunks: list[Chunk] = []
    i = 0
    n = len(tagged)
    idx = 0
    while i < n:
        window = tagged[i : i + CHUNK_WORDS]
        if not window:
            break
        words = [w for w, _, _ in window]
        page_start = window[0][1]
        page_end = window[-1][1]
        section_num = window[0][2]
        section_title = SECTION_TITLES.get(section_num, f"Section {section_num}")
        idx += 1
        chunks.append(
            Chunk(
                id=f"{source_id}-{idx:04d}",
                source_id=source_id,
                doc_title=doc_title,
                section_path=[f"Section {section_num} - {section_title}"],
                page_start=page_start,
                page_end=page_end,
                text=" ".join(words),
            )
        )
        if len(window) < CHUNK_WORDS:
            break
        i += CHUNK_WORDS - OVERLAP_WORDS
    return chunks


def parse_aircraft_pdf(aircraft_id: str) -> ChunkedDocument:
    source = get_aircraft_source(aircraft_id)
    pages = _extract_pdf_pages(source.raw_path)
    tagged = _tagged_words(pages)
    chunks = _chunk_tagged_words(tagged, source.id, source.title)
    return ChunkedDocument(source_id=source.id, title=source.title, chunks=chunks)


def run(aircraft_id: str) -> ChunkedDocument:
    doc = parse_aircraft_pdf(aircraft_id)
    LOCAL_ONLY_DIR.mkdir(parents=True, exist_ok=True)
    out_path = LOCAL_ONLY_DIR / f"{aircraft_id}.json"
    out_path.write_text(doc.model_dump_json(indent=2), encoding="utf-8")
    return doc


def run_all() -> list[ChunkedDocument]:
    return [run(a.id) for a in AIRCRAFT_SOURCES]
