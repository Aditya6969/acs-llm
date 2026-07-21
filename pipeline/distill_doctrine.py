"""Distills the examiner-doctrine documents (Aviation Instructor's Handbook,
practical-test-conduct guidance, ACS Companion Guide) into a single short,
cited reference -- data/processed/doctrine/examiner_doctrine.md -- that becomes
the style authority for question generation and judging.

One-time (re-run only when doctrine sources change). The output is meant to be
HUMAN-REVIEWED and committed; pipeline/generate_questions.py refuses to run
without it.
"""
from __future__ import annotations

import re

import anthropic
from dotenv import load_dotenv

from pipeline.schema import ChunkedDocument
from pipeline.sources import PROCESSED_DIR

load_dotenv()

MODEL = "claude-opus-4-8"
MAX_TOKENS = 8000
MAX_INPUT_CHUNKS = 70

OUT_PATH = PROCESSED_DIR / "doctrine" / "examiner_doctrine.md"

# Chunks worth feeding the distillation: anything about how testing/questioning
# is conducted, rather than subject-matter content.
_RELEVANCE_RE = re.compile(
    r"levels? of learning|rote|correlation|application level|effective question|"
    r"oral (portion|test|exam|quiz)|practical test|plan of action|"
    r"satisfactor|unsatisfactor|scenario[- ]based|sbt\b|"
    r"evaluat(e|ion|or)|examiner|assessment|critique|"
    r"open-ended|higher.order thinking|hots\b|aeronautical decision",
    re.IGNORECASE,
)


def _doctrine_chunks() -> list[tuple[str, str]]:
    """(source label, chunk text) for the distillation input, keyword-filtered
    and capped. Draws from data/processed/doctrine/ plus the ACS Companion Guide
    (which lives in the student corpus but is doctrine by nature)."""
    picked: list[tuple[str, str, int]] = []  # (label, text, score)
    paths = list((PROCESSED_DIR / "doctrine").glob("*.json"))
    paths += [PROCESSED_DIR / "handbooks" / "acs-companion.json"]
    for path in paths:
        if not path.exists():
            continue
        doc = ChunkedDocument.model_validate_json(path.read_text(encoding="utf-8"))
        for chunk in doc.chunks:
            matches = _RELEVANCE_RE.findall(chunk.text)
            if matches:
                label = f"{doc.source_id} | {' | '.join(chunk.section_path)} | p.{chunk.page_start}"
                picked.append((label, chunk.text, len(matches)))
    picked.sort(key=lambda t: t[2], reverse=True)
    return [(label, text) for label, text, _ in picked[:MAX_INPUT_CHUNKS]]


PROMPT = """You are distilling FAA doctrine on HOW practical-test oral examinations are \
conducted, for use as the style authority of a checkride-prep question generator.

From the excerpts below (each labeled with its source), produce a compact reference \
(~600-900 words of bullets) titled "Examiner Doctrine". Sections:

1. **Levels of learning & what evaluators test** -- rote/understanding/application/\
correlation, and the requirement to test at application/correlation.
2. **Question craft** -- what makes an effective oral question per the doctrine \
(open-ended, scenario-based, one concept at a time, avoiding trick/leading/rote-recall \
questions, realistic context).
3. **Oral-exam conduct** -- plan of action, how examiners move through areas/tasks, \
probing after weak answers, satisfactory vs. unsatisfactory performance standards.
4. **Anti-patterns** -- question styles the doctrine warns against (the generator must \
avoid these).

Rules: every bullet must be traceable to the excerpts -- end each bullet with its source \
label in parentheses (shortened to source id + page, e.g. "(aih-9b p.147)"). No invented \
guidance. Write for a machine consumer: crisp imperatives, no filler.

EXCERPTS:
"""


def run() -> str:
    chunks = _doctrine_chunks()
    if not chunks:
        raise FileNotFoundError(
            "No doctrine chunks found -- run `python -m pipeline.cli parse` after fetching "
            "the doctrine sources (aih-9b, ptc-8900)."
        )
    excerpts = "\n\n".join(f"[{label}]\n{text}" for label, text in chunks)
    client = anthropic.Anthropic()
    with client.messages.stream(
        model=MODEL,
        max_tokens=MAX_TOKENS,
        thinking={"type": "adaptive"},
        messages=[{"role": "user", "content": PROMPT + excerpts}],
    ) as stream:
        for _ in stream.text_stream:
            pass
        final = stream.get_final_message()
    text = "".join(b.text for b in final.content if b.type == "text")

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    header = (
        "<!-- Distilled by pipeline/distill_doctrine.py from aih-9b, ptc-8900, and the ACS "
        "Companion Guide. REVIEW BEFORE USE; edit freely -- this file is the single style "
        "authority for question generation and judging. Regenerate only when doctrine "
        "sources change. -->\n\n"
    )
    OUT_PATH.write_text(header + text.strip() + "\n", encoding="utf-8")
    return str(OUT_PATH)
