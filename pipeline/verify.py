"""Validates pipeline output:
  1. Manifest freshness -- re-fetches each approved source and flags any whose
     checksum has drifted from what's on disk (the FAA revised/replaced a document).
  2. Structural integrity -- the ACS tree and chunked docs match the schema's
     invariants (well-formed codes, every task has all three element kinds, etc).
"""
from __future__ import annotations

import re

from pipeline.download import _get, _load_manifest, _resolve_ecfr_url  # noqa: F401 (re-uses fetch's HTTP plumbing)
import hashlib

from pipeline.schema import AcsDocument, ChunkedDocument, ElementKind
from pipeline.sources import PROCESSED_DIR, SOURCES

TASK_CODE_RE = re.compile(r"^[A-Z]{2,4}\.[IVXLCM]+\.[A-Z]$")
ELEMENT_CODE_RE = re.compile(r"^[A-Z]{2,4}\.[IVXLCM]+\.[A-Z]\.[KRS]\d+[a-z]?$")


def check_manifest_freshness() -> list[str]:
    manifest = _load_manifest()
    problems: list[str] = []
    for source in SOURCES:
        entry = manifest.get("sources", {}).get(source.id)
        if entry is None:
            problems.append(f"{source.id}: not in manifest (never fetched)")
            continue
        url = source.url if source.parser != "ecfr" else _resolve_ecfr_url(source.ecfr_part)
        try:
            resp = _get(url)
        except Exception as exc:  # noqa: BLE001
            problems.append(f"{source.id}: could not re-check ({exc})")
            continue
        live_sha256 = hashlib.sha256(resp.content).hexdigest()
        if live_sha256 != entry.get("sha256"):
            problems.append(
                f"{source.id}: FAA source has changed since last fetch "
                f"(manifest sha256={entry.get('sha256', '')[:12]}..., live={live_sha256[:12]}...) "
                "-- re-run `fetch` and `parse`"
            )
    return problems


def check_acs_structure() -> list[str]:
    problems: list[str] = []
    acs_dir = PROCESSED_DIR / "acs"
    paths = sorted(acs_dir.glob("*.json"))
    if not paths:
        return [f"{acs_dir}: no parsed ACS documents -- run `parse` first"]
    for path in paths:
        doc = AcsDocument.model_validate_json(path.read_text(encoding="utf-8"))
        if not doc.areas:
            problems.append(f"{doc.source_id}: ACS document has no Areas of Operation")
        for area in doc.areas:
            if not area.tasks:
                problems.append(f"{area.code} ({area.title}): no tasks parsed")
            for task in area.tasks:
                if not TASK_CODE_RE.match(task.code):
                    problems.append(f"{task.code}: malformed task code")
                # Knowledge and Risk Management appear in every modern-ACS task; Skills
                # is legitimately absent from a few (e.g. Spin Awareness, whose Skills
                # section reads "[Intentionally left blank]" -- spins aren't demonstrated).
                kinds_present = {e.kind for e in task.elements}
                for kind in (ElementKind.KNOWLEDGE, ElementKind.RISK_MANAGEMENT):
                    if kind not in kinds_present:
                        problems.append(f"{task.code} ({task.title}): missing {kind.value} elements")
                for element in task.elements:
                    if not ELEMENT_CODE_RE.match(element.code):
                        problems.append(f"{element.code}: malformed element code")
    return problems


def check_chunked_docs() -> list[str]:
    problems: list[str] = []
    for pattern_dir in ("handbooks", "regulations", "doctrine"):
        for path in (PROCESSED_DIR / pattern_dir).glob("*.json"):
            doc = ChunkedDocument.model_validate_json(path.read_text(encoding="utf-8"))
            if not doc.chunks:
                problems.append(f"{doc.source_id}: no chunks produced")
                continue
            ids = [c.id for c in doc.chunks]
            if len(ids) != len(set(ids)):
                problems.append(f"{doc.source_id}: duplicate chunk ids")
            for chunk in doc.chunks:
                if not chunk.text.strip():
                    problems.append(f"{chunk.id}: empty chunk text")
    return problems


def _check_bank_file(bank_path, chunk_ids: set[str]) -> list[str]:
    from pipeline.schema import AcsDocument, QuestionBank

    problems: list[str] = []
    bank = QuestionBank.model_validate_json(bank_path.read_text(encoding="utf-8"))
    acs_path = PROCESSED_DIR / "acs" / f"{bank.source_id}.json"
    if not acs_path.exists():
        return [f"{bank.source_id}: question bank has no matching ACS document"]
    acs = AcsDocument.model_validate_json(acs_path.read_text(encoding="utf-8"))
    element_codes = {e.code for a in acs.areas for t in a.tasks for e in t.elements}

    covered = set()
    seen_ids = set()
    for q in bank.questions:
        covered.add(q.element_code)
        if q.id in seen_ids:
            problems.append(f"{q.id}: duplicate question id")
        seen_ids.add(q.id)
        if q.element_code not in element_codes:
            problems.append(f"{q.id}: unknown element code {q.element_code}")
        if not q.id.startswith(q.element_code + "-"):
            problems.append(f"{q.id}: id does not match its element code")
        if not bank.is_placeholder:
            for kp in q.key_points:
                if kp.source_chunk_id not in chunk_ids:
                    problems.append(f"{kp.id}: cites nonexistent chunk {kp.source_chunk_id}")
    missing = element_codes - covered
    if missing:
        problems.append(
            f"{bank.source_id}: {len(missing)} elements without questions "
            f"(e.g. {sorted(missing)[:5]})"
        )
    return problems


def check_question_banks() -> list[str]:
    """Structural validation for generated question banks (skipped if none exist).
    Coverage must be total: every element of the rating has >=1 question, every
    question's element resolves, ids are consistent, and every cited chunk id
    exists in the processed corpus -- except placeholder banks (is_placeholder),
    which deliberately cite a sentinel id and skip that one check."""
    problems: list[str] = []
    questions_dir = PROCESSED_DIR / "questions"

    chunk_ids: set[str] = set()
    for sub in ("handbooks", "regulations"):
        for path in (PROCESSED_DIR / sub).glob("*.json"):
            doc = ChunkedDocument.model_validate_json(path.read_text(encoding="utf-8"))
            chunk_ids.update(c.id for c in doc.chunks)

    if questions_dir.exists():
        for bank_path in sorted(questions_dir.glob("*.json")):
            if bank_path.name.startswith("manifest-"):
                continue
            problems += _check_bank_file(bank_path, chunk_ids)

    placeholder_dir = PROCESSED_DIR / "questions_placeholder"
    if placeholder_dir.exists():
        for bank_path in sorted(placeholder_dir.glob("*.json")):
            problems += _check_bank_file(bank_path, chunk_ids)

    return problems


def run(check_freshness: bool = True) -> bool:
    problems: list[str] = []
    problems += check_acs_structure()
    problems += check_chunked_docs()
    problems += check_question_banks()
    if check_freshness:
        problems += check_manifest_freshness()

    if not problems:
        print("verify: OK -- structure and manifest are consistent")
        return True

    print(f"verify: {len(problems)} problem(s) found")
    for p in problems:
        print(f"  - {p}")
    return False
