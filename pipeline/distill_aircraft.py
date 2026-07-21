"""Distills a parsed POH's raw chunks (pipeline/parse_poh.py, local-only, never
committed) into an AircraftProfile: per-topic facts and procedure-steps
restated in the app's own words. This is the ONLY step that reads the POH's
actual text, and the only artifact downstream of it
(data/processed/aircraft/*.json) that ever gets committed or used.

Why a full rewrite rather than a summary: a POH's prose, procedural wording,
and table layout are the manufacturer's copyrighted expression. The facts and
functional procedures underneath are not (a V-speed, a limitation number, or
an emergency-checklist's sequence of steps can be restated in different words
without copying anything). Each topic gets one model call instructed to
rewrite -- not paraphrase sentence-by-sentence -- so nothing resembling the
manual's own sentences survives into the committed output.

One-time (or whenever a POH revision changes something material). Output is
meant to be HUMAN-REVIEWED before it's committed or consumed by anything else.
"""
from __future__ import annotations

import re

import anthropic
from dotenv import load_dotenv
from pydantic import BaseModel, Field

from pipeline.parse_poh import AIRCRAFT_SOURCES, LOCAL_ONLY_DIR
from pipeline.schema import AircraftProfile, AircraftTopic, AircraftTopicName, ChunkedDocument
from pipeline.sources import PROCESSED_DIR

load_dotenv()

MODEL = "claude-opus-4-8"
MAX_TOKENS = 16000  # "systems" pools sections 1/7/8/9 and can be 50+ raw chunks for the G1000 variant

OUT_DIR = PROCESSED_DIR / "aircraft"

_SECTION_NUM_RE = re.compile(r"Section (\d+)")

# Maps the POH's own section numbers onto our topic taxonomy. Section 9
# (Supplements) is heterogeneous -- optional-equipment supplements can contain
# their own procedures/limitations -- but it's where the G1000 NXi avionics
# content lives, so it's grouped under "systems" by default; the human review
# pass is expected to move any misclassified facts to the right topic.
SECTION_TO_TOPIC: dict[int, AircraftTopicName] = {
    1: "systems",
    2: "limitations",
    3: "emergency_procedures",
    4: "normal_procedures",
    5: "performance",
    6: "weight_balance",
    7: "systems",
    8: "systems",
    9: "systems",
    10: "normal_procedures",
}

TOPIC_LABELS: dict[AircraftTopicName, str] = {
    "systems": "Aircraft Systems (powerplant, fuel, electrical, avionics)",
    "limitations": "Limitations",
    "performance": "Performance & V-Speeds",
    "weight_balance": "Weight and Balance",
    "normal_procedures": "Normal Procedures",
    "emergency_procedures": "Emergency Procedures",
}


class _TopicOutput(BaseModel):
    facts: list[str] = Field(
        description=(
            "Restated facts / procedure-steps for this topic, fully rewritten in your own "
            "words and structure -- not sentence-by-sentence paraphrase of the source."
        )
    )


def _chunks_by_topic(doc: ChunkedDocument) -> dict[AircraftTopicName, list[str]]:
    grouped: dict[AircraftTopicName, list[str]] = {t: [] for t in TOPIC_LABELS}
    for chunk in doc.chunks:
        label = chunk.section_path[0] if chunk.section_path else ""
        m = _SECTION_NUM_RE.search(label)
        if not m:
            continue
        topic = SECTION_TO_TOPIC.get(int(m.group(1)))
        if topic:
            grouped[topic].append(chunk.text)
    return grouped


PROMPT = """You are building study material for an FAA checkride-prep app, covering the {topic_label} \
of a {aircraft_title}. Below are raw excerpts extracted from that aircraft's Pilot's Operating \
Handbook.

The POH's own prose is copyrighted by the manufacturer and must NEVER be reproduced -- your job \
is to extract the underlying facts and procedures and express them ENTIRELY IN YOUR OWN WORDS \
and structure. Do not paraphrase sentence-by-sentence; do not preserve the source's sentence \
order, table layout, or phrasing. Read the excerpts, understand them, then write fresh.

Extract everything a checkride oral examiner could plausibly ask about for this topic: specific \
numbers (speeds, weights, capacities, pressures, temperatures) with units, limitations, \
sequences of procedure steps (in your own phrasing), and how systems work. Skip legal \
boilerplate, revision logs, and front-matter. Each fact should be one self-contained bullet \
(a checkride examiner could ask a question this bullet alone would answer).

RAW EXCERPTS:
{excerpts}
"""


def _distill_topic(client, aircraft_title: str, topic: AircraftTopicName, chunk_texts: list[str]) -> AircraftTopic:
    excerpts = "\n\n---\n\n".join(chunk_texts)
    prompt = PROMPT.format(topic_label=TOPIC_LABELS[topic], aircraft_title=aircraft_title, excerpts=excerpts)
    response = client.messages.parse(
        model=MODEL,
        max_tokens=MAX_TOKENS,
        thinking={"type": "adaptive"},
        messages=[{"role": "user", "content": prompt}],
        output_format=_TopicOutput,
    )
    return AircraftTopic(topic=topic, facts=response.parsed_output.facts)


def run(aircraft_id: str, avionics: str, display_name: str | None = None) -> AircraftProfile:
    raw_path = LOCAL_ONLY_DIR / f"{aircraft_id}.json"
    if not raw_path.exists():
        raise FileNotFoundError(
            f"{raw_path} not found -- run `python -m pipeline.cli parse-poh` first "
            "(requires the source PDF in data/raw/aircraft/)."
        )
    doc = ChunkedDocument.model_validate_json(raw_path.read_text(encoding="utf-8"))
    grouped = _chunks_by_topic(doc)

    client = anthropic.Anthropic()
    topics: list[AircraftTopic] = []
    for topic, chunk_texts in grouped.items():
        if not chunk_texts:
            print(f"{aircraft_id}: no chunks for topic {topic!r}, skipping", flush=True)
            continue
        print(f"{aircraft_id}: distilling {topic!r} ({len(chunk_texts)} chunks)...", flush=True)
        topics.append(_distill_topic(client, doc.title, topic, chunk_texts))

    profile = AircraftProfile(
        id=aircraft_id,
        display_name=display_name or doc.title,
        avionics=avionics,
        topics=topics,
    )
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = OUT_DIR / f"{aircraft_id}.json"
    out_path.write_text(profile.model_dump_json(indent=2), encoding="utf-8")
    return profile


AVIONICS_BY_ID = {
    "pa28-181": "Steam-gauge six-pack, dual nav/com, single-axis autopilot",
    "pa28-181-g1000": "Garmin G1000 NXi integrated flight deck, GFC 700 autopilot, WAAS/LPV GPS",
}
DISPLAY_NAME_BY_ID = {
    "pa28-181": "Piper Archer III",
    "pa28-181-g1000": "Piper Archer III (G1000 NXi)",
}


def run_all() -> list[AircraftProfile]:
    return [
        run(a.id, avionics=AVIONICS_BY_ID[a.id], display_name=DISPLAY_NAME_BY_ID[a.id])
        for a in AIRCRAFT_SOURCES
    ]
