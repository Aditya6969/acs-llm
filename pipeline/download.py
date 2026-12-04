"""Fetches every source in pipeline.sources.SOURCES to data/raw/ and records
provenance (checksum, retrieval timestamp, URL) in data/sources/manifest.yaml.

This manifest is what makes "approved sources only" auditable: every file on disk
can be traced back to exactly which official URL it came from and when it was pulled.
"""
from __future__ import annotations

import hashlib
from datetime import datetime, timezone

import requests
import yaml
from tenacity import retry, stop_after_attempt, wait_exponential

from pipeline.sources import DATA_DIR, SOURCES, MANIFEST_PATH, Source

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    )
}

ECFR_TITLES_URL = "https://www.ecfr.gov/api/versioner/v1/titles.json"
ECFR_FULL_URL_TMPL = "https://www.ecfr.gov/api/versioner/v1/full/{date}/title-14.xml"


@retry(stop=stop_after_attempt(4), wait=wait_exponential(multiplier=1, min=2, max=20))
def _get(url: str, params: dict | None = None) -> requests.Response:
    resp = requests.get(url, headers=HEADERS, params=params, timeout=60)
    resp.raise_for_status()
    return resp


def _resolve_ecfr_url(part: int) -> str:
    titles = _get(ECFR_TITLES_URL).json()["titles"]
    title_14 = next(t for t in titles if t["number"] == 14)
    latest_date = title_14["latest_issue_date"]
    return f"{ECFR_FULL_URL_TMPL.format(date=latest_date)}?part={part}"


def _load_manifest() -> dict:
    if MANIFEST_PATH.exists():
        return yaml.safe_load(MANIFEST_PATH.read_text(encoding="utf-8")) or {"sources": {}}
    return {"sources": {}}


def _save_manifest(manifest: dict) -> None:
    MANIFEST_PATH.parent.mkdir(parents=True, exist_ok=True)
    MANIFEST_PATH.write_text(yaml.safe_dump(manifest, sort_keys=False), encoding="utf-8")


def fetch_source(source: Source, manifest: dict) -> str:
    """Downloads one source, writes it to disk, updates the manifest. Returns a status string."""
    url = source.url
    if source.parser == "ecfr":
        url = _resolve_ecfr_url(source.ecfr_part)

    resp = _get(url)
    content = resp.content
    sha256 = hashlib.sha256(content).hexdigest()

    prev = manifest["sources"].get(source.id)
    changed = prev is None or prev.get("sha256") != sha256

    source.raw_path.parent.mkdir(parents=True, exist_ok=True)
    source.raw_path.write_bytes(content)

    manifest["sources"][source.id] = {
        "title": source.title,
        "url": url,
        "category": source.category,
        "local_path": source.raw_path.relative_to(DATA_DIR.parent).as_posix(),
        "sha256": sha256,
        "bytes": len(content),
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
    }

    if prev is None:
        return "fetched (new)"
    return "fetched (changed)" if changed else "fetched (unchanged)"


def fetch_all(source_ids: list[str] | None = None) -> dict[str, str]:
    manifest = _load_manifest()
    targets = SOURCES if not source_ids else [s for s in SOURCES if s.id in source_ids]
    results: dict[str, str] = {}
    for source in targets:
        try:
            results[source.id] = fetch_source(source, manifest)
        except Exception as exc:  # noqa: BLE001 - surface per-source failures without aborting the batch
            results[source.id] = f"FAILED: {exc}"
    _save_manifest(manifest)
    return results
