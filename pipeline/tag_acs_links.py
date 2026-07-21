"""Rule-based pass linking handbook/reg chunks to the ACS Task codes that reference
them, so retrieval can later be scoped ("only pull chunks relevant to IR.VI.B").

Two-stage lexical approach (no embeddings yet -- see plan for why):
  1. Each ACS Task lists source documents in its "References:" line (e.g.
     "FAA-H-8083-15, AIM"). We map those reference strings to our source ids to get
     the *candidate* set of chunks for a task -- this alone is too coarse, since a
     single handbook is referenced by dozens of tasks.
  2. Within that candidate set, we keep only chunks that share meaningful keywords
     with the task's title, narrowing "AIM chunks" down to "AIM chunks that are
     actually about holding procedures" for Task III.B, for example.
"""
from __future__ import annotations

import json
import re

from pipeline.schema import AcsDocument, ChunkedDocument
from pipeline.sources import PROCESSED_DIR

REFERENCE_SOURCE_PATTERNS: dict[str, str] = {
    r"FAA-H-8083-15": "ifh-15b",
    r"FAA-H-8083-16": "iph-16b",
    r"FAA-H-8083-3(?!\d)": "afh-3c",  # lookahead: don't match FAA-H-8083-30/-31/...
    r"FAA-H-8083-2(?!\d)": "rmh-2a",  # lookahead: don't match -25/-28
    r"FAA-H-8083-25": "phak-25c",
    r"FAA-H-8083-28": "awh-28b",
    r"\bAIM\b": "aim",
    r"FAA-G-ACS-2": "acs-companion",
    r"14 CFR parts? 61": "cfr-61",
    r"14 CFR parts? 91": "cfr-91",
    r"AC 61-98": "ac-61-98e",
    r"AC 91-74": "ac-91-74b",
}

STOPWORDS = {
    "the", "and", "for", "with", "from", "that", "this", "into", "onto", "during",
    "including", "instrument", "operations", "procedures", "flight", "applicant",
    "approach", "system", "systems", "aircraft",
}
MIN_KEYWORD_LEN = 4
MIN_OVERLAP = 2


def _task_keywords(title: str) -> set[str]:
    words = re.findall(r"[a-zA-Z]+", title.lower())
    return {w for w in words if len(w) >= MIN_KEYWORD_LEN and w not in STOPWORDS}


def _candidate_source_ids(references: list[str]) -> set[str]:
    joined = "; ".join(references)
    return {
        source_id
        for pattern, source_id in REFERENCE_SOURCE_PATTERNS.items()
        if re.search(pattern, joined)
    }


def _load_all_acs() -> list[AcsDocument]:
    return [
        AcsDocument.model_validate_json(path.read_text(encoding="utf-8"))
        for path in sorted((PROCESSED_DIR / "acs").glob("*.json"))
    ]


def _chunk_doc_paths() -> list:
    return list((PROCESSED_DIR / "handbooks").glob("*.json")) + list(
        (PROCESSED_DIR / "regulations").glob("*.json")
    )


def run() -> dict[str, int]:
    tasks = [
        (task, _task_keywords(task.title), _candidate_source_ids(task.references))
        for acs in _load_all_acs()
        for area in acs.areas
        for task in area.tasks
    ]

    results: dict[str, int] = {}
    for path in _chunk_doc_paths():
        doc = ChunkedDocument.model_validate_json(path.read_text(encoding="utf-8"))
        tagged_count = 0
        for chunk in doc.chunks:
            chunk.related_acs_codes = []
            text_lower = chunk.text.lower()
            for task, keywords, candidate_sources in tasks:
                if doc.source_id not in candidate_sources or not keywords:
                    continue
                overlap = sum(1 for kw in keywords if kw in text_lower)
                if overlap >= min(MIN_OVERLAP, len(keywords)):
                    chunk.related_acs_codes.append(task.code)
            if chunk.related_acs_codes:
                tagged_count += 1
        path.write_text(doc.model_dump_json(indent=2), encoding="utf-8")
        results[doc.source_id] = tagged_count
    return results
