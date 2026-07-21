"""General-purpose chunker for the FAA handbooks/regs that don't have ACS-style
machine-readable codes (Instrument Flying Handbook, Instrument Procedures Handbook,
AIM, ACS Companion Guide -- all PDFs -- and the eCFR XML parts).

Produces Chunk records (schema.Chunk): ~700 words with ~100-word overlap, tagged
with the best-effort chapter/section heading in scope and the page range each
chunk came from, so later retrieval can cite "IFH Ch 5, p.5-12" rather than a
bare blob of text.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET

import pdfplumber

from pipeline.parse_acs import clean_text
from pipeline.schema import Chunk, ChunkedDocument
from pipeline.sources import PROCESSED_DIR, Source, get_source

CHUNK_WORDS = 700
OVERLAP_WORDS = 100

# Two heading styles across the handbooks: IFH/IPH use a bare "Chapter N" line
# with the title on the next line; AFH uses "Chapter N: Title" on one line.
CHAPTER_RE = re.compile(r"^Chapter (\d+)(?::\s*(.+))?\s*$")


def _extract_pdf_pages(pdf_path) -> list[tuple[int, str]]:
    """Returns [(1-indexed page number, cleaned page text)]."""
    pages: list[tuple[int, str]] = []
    with pdfplumber.open(pdf_path) as pdf:
        for i, page in enumerate(pdf.pages, start=1):
            text = page.extract_text() or ""
            pages.append((i, clean_text(text)))
    return pages


def _tagged_words(pages: list[tuple[int, str]]) -> list[tuple[str, int, str]]:
    """Flattens pages into (word, page_num, chapter_label) tuples, tracking the
    most recent bare 'Chapter N' heading seen (best-effort chapter title taken
    from the next non-empty line)."""
    tagged: list[tuple[str, int, str]] = []
    current_chapter = "Front Matter"
    for page_num, text in pages:
        lines = text.split("\n")
        for idx, line in enumerate(lines):
            stripped = line.strip()
            m = CHAPTER_RE.match(stripped)
            if m:
                title = m.group(2) or ""
                if not title:
                    for lookahead in lines[idx + 1 : idx + 3]:
                        lookahead = lookahead.strip()
                        if lookahead and not CHAPTER_RE.match(lookahead):
                            title = lookahead
                            break
                current_chapter = f"Chapter {m.group(1)}" + (f" - {title}" if title else "")
                continue
            for word in stripped.split():
                tagged.append((word, page_num, current_chapter))
    return tagged


def _chunk_tagged_words(tagged: list[tuple[str, int, str]], source_id: str, doc_title: str) -> list[Chunk]:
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
        chapter = window[0][2]
        idx += 1
        chunks.append(
            Chunk(
                id=f"{source_id}-{idx:04d}",
                source_id=source_id,
                doc_title=doc_title,
                section_path=[chapter],
                page_start=page_start,
                page_end=page_end,
                text=" ".join(words),
            )
        )
        if len(window) < CHUNK_WORDS:
            break
        i += CHUNK_WORDS - OVERLAP_WORDS
    return chunks


def parse_handbook_pdf(source: Source) -> ChunkedDocument:
    pages = _extract_pdf_pages(source.raw_path)
    tagged = _tagged_words(pages)
    chunks = _chunk_tagged_words(tagged, source.id, source.title)
    return ChunkedDocument(source_id=source.id, title=source.title, chunks=chunks)


SUBSECTION_RE = re.compile(r"^\(([a-z])\)\s")
ECFR_SUBSECTION_CHUNK_WORDS = 700
ECFR_SUBSECTION_OVERLAP_WORDS = 100


def _ecfr_paragraphs(elem: ET.Element) -> list[str]:
    return [clean_text("".join(t for t in p.itertext() if t)) for p in elem.findall("P")]


def _group_by_subsection(paragraphs: list[str]) -> list[tuple[str, str]]:
    """Groups a section's paragraphs by top-level lettered subsection marker
    ("(a)", "(b)", ...), so e.g. Sec. 61.57's "(c) Instrument experience" chunks
    separately from its unrelated "(a) General experience" / "(b) Night
    experience" paragraphs. Long CFR sections mix several distinct sub-topics in
    one <DIV8>; embedding them as a single chunk dilutes the semantic signal for
    any one sub-topic.

    A new group starts only when a paragraph's leading "(x)" is the *next*
    letter in strict a, b, c, ... sequence -- not merely single-letter-shaped.
    CFR sections nest paragraphs several levels deep ("(c)(1)(i)"), and each
    nesting level is its own <P>, so a naive "(x)" regex also matches nested
    roman-numeral items ("(i)", "(ii)", "(v)", ...) and would wrongly split a
    subsection's intro sentence away from the very list it introduces (this bit
    us on 61.57(c): "(c) Instrument experience..." got separated from its own
    "(i) Six instrument approaches / (ii) Holding / (iii) Intercepting and
    tracking" list). Requiring strict sequence keeps those nested items folded
    into their parent subsection. Sections that don't open with "(a)" have no
    top-level lettered structure at all and fall back to one group, unchanged
    from before."""
    groups: list[tuple[str, list[str]]] = []
    current_label = ""
    current_texts: list[str] = []
    expected = "a"
    for para in paragraphs:
        m = SUBSECTION_RE.match(para)
        if m and m.group(1) == expected:
            if current_texts:
                groups.append((current_label, current_texts))
            current_label = f"({m.group(1)})"
            current_texts = [para]
            expected = chr(ord(expected) + 1)
        else:
            current_texts.append(para)
    if current_texts:
        groups.append((current_label, current_texts))

    if len(groups) > 1 and groups[0][0] == "":
        preamble_label, preamble_texts = groups.pop(0)
        groups[0] = (groups[0][0], preamble_texts + groups[0][1])

    return [(label, " ".join(texts)) for label, texts in groups]


def _split_oversized_group(text: str) -> list[str]:
    """Safety net: word-windows a subsection group that's still too long for a
    single embedding to represent well. Not expected to trigger on the current
    eCFR corpus (largest observed group is ~650 words) but guards against a
    future eCFR update introducing a denser section."""
    words = text.split()
    if len(words) <= ECFR_SUBSECTION_CHUNK_WORDS:
        return [text]
    pieces: list[str] = []
    i = 0
    n = len(words)
    while i < n:
        window = words[i : i + ECFR_SUBSECTION_CHUNK_WORDS]
        pieces.append(" ".join(window))
        if len(window) < ECFR_SUBSECTION_CHUNK_WORDS:
            break
        i += ECFR_SUBSECTION_CHUNK_WORDS - ECFR_SUBSECTION_OVERLAP_WORDS
    return pieces


def parse_ecfr_xml(source: Source) -> ChunkedDocument:
    """eCFR's bulk XML (GPO DIV format) marks each numbered section as a
    <DIV8 TYPE="SECTION" N="61.7"> with a <HEAD> and one or more <P> children.
    Short sections are one citation-sized chunk each, same as before. Long
    sections are split by their top-level lettered subsection ("(a)", "(b)",
    ...) since those mark genuinely distinct sub-topics (e.g. Sec. 61.57 covers
    90-day passenger currency, night currency, instrument currency, and IPC
    requirements as separate lettered paragraphs) -- see _group_by_subsection."""
    tree = ET.parse(source.raw_path)
    root = tree.getroot()

    chunks: list[Chunk] = []
    idx = 0
    for section in root.iter("DIV8"):
        if section.get("TYPE") != "SECTION":
            continue
        number = section.get("N", "")
        head = section.find("HEAD")
        heading = clean_text(head.text) if head is not None and head.text else number

        paragraphs = _ecfr_paragraphs(section)
        groups = [(label, text) for label, text in _group_by_subsection(paragraphs) if text.strip()]
        if not groups:
            continue

        for label, group_text in groups:
            section_path = [f"{heading} {label}"] if label else [heading]
            for piece in _split_oversized_group(group_text):
                idx += 1
                chunks.append(
                    Chunk(
                        id=f"{source.id}-{idx:04d}",
                        source_id=source.id,
                        doc_title=source.title,
                        section_path=section_path,
                        page_start=0,
                        page_end=0,
                        text=piece,
                    )
                )
    return ChunkedDocument(source_id=source.id, title=source.title, chunks=chunks)


def run(source_id: str) -> ChunkedDocument:
    source = get_source(source_id)
    if source.parser == "ecfr":
        doc = parse_ecfr_xml(source)
        out_dir = PROCESSED_DIR / "regulations"
    elif source.category == "regulation":
        doc = parse_handbook_pdf(source)
        out_dir = PROCESSED_DIR / "regulations"
    elif source.category == "doctrine":
        # Examiner-doctrine docs: kept OUT of handbooks/regulations so the
        # embed/tag globs never pick them up as student-citable corpus.
        doc = parse_handbook_pdf(source)
        out_dir = PROCESSED_DIR / "doctrine"
    else:
        doc = parse_handbook_pdf(source)
        out_dir = PROCESSED_DIR / "handbooks"

    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{source_id}.json"
    out_path.write_text(doc.model_dump_json(indent=2), encoding="utf-8")
    return doc
