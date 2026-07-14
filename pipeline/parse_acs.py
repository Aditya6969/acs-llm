"""Parses FAA ACS PDFs (Private FAA-S-ACS-6C, Commercial FAA-S-ACS-7B,
Instrument FAA-S-ACS-8C -- all share the modern ACS layout) into the
Area of Operation -> Task -> Element tree defined in pipeline.schema.

Calibrated against the actual document layout:
  - Running header / section title: "Area of Operation I. Preflight Preparation"
  - Task header: "Task A. Pilot Qualifications"
  - "References: ..." / "Objective: ..." / "Note: ..." (may wrap across lines)
  - "Knowledge: The applicant demonstrates understanding of:"
  - "Risk" / "Management: The applicant is able to identify, assess, and mitigate risk..."
    (these two words are split across lines by the PDF's column layout)
  - "Skills: The applicant exhibits the skill to:"
  - Element lines coded like "IR.I.C.K1", with sub-bullets like "IR.I.C.K1a"

Each rating uses its own code prefix (IR., PA., CA., ...); rather than hardcode
the mapping, the parser auto-detects the prefix from the document's own element
lines in a first pass (see _detect_prefix).

The documents also contain a Table of Contents (which repeats "Area of
Operation"/"Task" headers with dot-leader page numbers, no References/
Knowledge/etc.) and Appendices after the last Area of Operation. TOC-derived
tasks are dropped because they never accumulate elements; parsing stops
outright at the first "Appendix N:" marker.
"""
from __future__ import annotations

import re
from collections import Counter

import pdfplumber

from pipeline.schema import AcsDocument, AreaOfOperation, Element, ElementKind, Task

AREA_RE = re.compile(r"^Area of Operation ([IVXLC]+)\.\s+(.+)$")
TASK_RE = re.compile(r"^Task ([A-Z])\.\s+(.+)$")
REFERENCES_RE = re.compile(r"^References:\s*(.*)$")
OBJECTIVE_RE = re.compile(r"^Objective:\s*(.*)$")
NOTE_RE = re.compile(r"^Note:\s*(.*)$")
KNOWLEDGE_RE = re.compile(r"^Knowledge:\s*(.*)$")
SKILLS_RE = re.compile(r"^Skills:\s*(.*)$")
RISK_STANDALONE_RE = re.compile(r"^Risk\s*$")
MANAGEMENT_RE = re.compile(r"^Management:\s*(.*)$")
GENERIC_ELEMENT_RE = re.compile(r"^([A-Z]{2,4})\.[IVXLC]+\.[A-Z]\.[KRS]\d+[a-z]?\s")
APPENDIX_RE = re.compile(r"^Appendix \d+:")
# The parenthesized doc number, e.g. "(FAA-S-ACS-8C)" -- present in every page
# footer (and nowhere in task content, where references cite the bare number).
DOC_NUMBER_RE = re.compile(r"\(FAA-S-ACS-\w+\)")

_KIND_BY_LETTER = {"K": ElementKind.KNOWLEDGE, "R": ElementKind.RISK_MANAGEMENT, "S": ElementKind.SKILL}


def clean_text(text: str) -> str:
    """Fixes the FAA PDFs' mojibake replacement character (should be an apostrophe
    mid-word, or an en-dash/hyphen elsewhere)."""
    text = re.sub(r"(?<=\w)�(?=\w)", "’", text)  # mid-word -> apostrophe
    text = re.sub(r"�", "-", text)  # else -> hyphen/en-dash
    return text.strip()


def _extract_lines(pdf_path) -> list[str]:
    lines: list[str] = []
    with pdfplumber.open(pdf_path) as pdf:
        for page in pdf.pages:
            text = page.extract_text() or ""
            for raw_line in text.split("\n"):
                line = clean_text(raw_line)
                # Page footers ("Instrument Rating ... (FAA-S-ACS-8C) 5-2") are the
                # only lines carrying the parenthesized doc number; drop them so they
                # don't get appended to whatever element/references buffer is open.
                if line and not DOC_NUMBER_RE.search(line):
                    lines.append(line)
    return lines


def _detect_prefix(lines: list[str]) -> str:
    """Discovers the rating's element-code prefix (IR, PA, CA, ...) from the
    document's own element lines instead of hardcoding a doc-number -> prefix map."""
    counts = Counter()
    for line in lines:
        m = GENERIC_ELEMENT_RE.match(line)
        if m:
            counts[m.group(1)] += 1
    if not counts:
        raise ValueError("No ACS element codes found -- is this an ACS PDF?")
    return counts.most_common(1)[0][0]


def parse_acs_pdf(pdf_path, source_id: str, title: str) -> AcsDocument:
    lines = _extract_lines(pdf_path)
    prefix = _detect_prefix(lines)
    element_re = re.compile(rf"^({re.escape(prefix)}\.[IVXLC]+\.[A-Z]\.([KRS])\d+[a-z]?)\s+(.*)$")

    areas: dict[str, AreaOfOperation] = {}
    area_order: list[str] = []
    current_area_code: str | None = None
    current_task: Task | None = None
    current_element: Element | None = None
    open_field: str | None = None  # "references" | "objective" | "note" | "element"
    references_buf: list[str] = []
    objective_buf: list[str] = []
    parsed_any_element = False

    def flush_task():
        nonlocal current_task
        if current_task is not None and current_task.elements:
            current_task.references = [
                r.strip() for r in " ".join(references_buf).split(";") if r.strip()
            ]
            areas[current_area_code].tasks.append(current_task)
        current_task = None
        references_buf.clear()
        objective_buf.clear()

    for line in lines:
        if parsed_any_element and APPENDIX_RE.match(line):
            flush_task()
            break

        m = AREA_RE.match(line)
        if m:
            roman, area_title = m.group(1), m.group(2)
            code = f"{prefix}.{roman}"
            if code != current_area_code:
                flush_task()
                current_area_code = code
                if code not in areas:
                    areas[code] = AreaOfOperation(code=code, title=area_title)
                    area_order.append(code)
            open_field = None
            continue

        m = TASK_RE.match(line)
        if m and current_area_code:
            flush_task()
            letter, task_title = m.group(1), m.group(2)
            current_task = Task(code=f"{current_area_code}.{letter}", title=task_title)
            open_field = None
            continue

        if current_task is None:
            continue  # TOC / intro noise before the first real task

        m = REFERENCES_RE.match(line)
        if m:
            open_field = "references"
            if m.group(1):
                references_buf.append(m.group(1))
            continue

        m = OBJECTIVE_RE.match(line)
        if m:
            open_field = "objective"
            objective_buf.append(m.group(1))
            continue

        m = NOTE_RE.match(line)
        if m:
            open_field = "note"
            continue

        if KNOWLEDGE_RE.match(line):
            open_field = None
            continue

        if RISK_STANDALONE_RE.match(line):
            open_field = None
            continue

        if MANAGEMENT_RE.match(line):
            open_field = None
            continue

        if SKILLS_RE.match(line):
            open_field = None
            continue

        m = element_re.match(line)
        if m:
            code, letter, text = m.group(1), m.group(2), m.group(3)
            current_element = Element(code=code, kind=_KIND_BY_LETTER[letter], text=text)
            current_task.elements.append(current_element)
            open_field = "element"
            parsed_any_element = True
            continue

        # continuation line: append to whichever field is currently open
        if open_field == "references":
            references_buf.append(line)
        elif open_field == "objective":
            objective_buf.append(line)
        elif open_field == "element" and current_element is not None:
            current_element.text = f"{current_element.text} {line}"
        # "note" continuations and anything with no open field are dropped

    return AcsDocument(
        source_id=source_id,
        title=title,
        areas=[areas[c] for c in area_order if areas[c].tasks],
    )


def run() -> list[AcsDocument]:
    from pipeline.sources import PROCESSED_DIR, SOURCES

    out_dir = PROCESSED_DIR / "acs"
    out_dir.mkdir(parents=True, exist_ok=True)

    # One output file per rating, named by source id. (The pre-multi-rating name
    # for acs-8c was instrument_rating_acs.json; clear it so acs/*.json globs
    # elsewhere don't double-load the instrument corpus.)
    legacy = out_dir / "instrument_rating_acs.json"
    if legacy.exists():
        legacy.unlink()

    docs = []
    for source in SOURCES:
        if source.category != "acs":
            continue
        doc = parse_acs_pdf(source.raw_path, source.id, source.title)
        (out_dir / f"{source.id}.json").write_text(doc.model_dump_json(indent=2), encoding="utf-8")
        docs.append(doc)
    return docs
