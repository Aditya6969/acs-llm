"""Embeds every ACS element and handbook/regulation chunk with the OpenAI API and
upserts them into a local Chroma collection, so later steps (question generation,
evaluation, RAG grounding) can retrieve "the handful of passages relevant to ACS
task X" instead of reading raw JSON.

A content-hash manifest (data/vectorstore/embed_manifest.json) mirrors the pattern
in download.py's source manifest: re-running `embed` only pays for items whose text
actually changed since the last run.
"""
from __future__ import annotations

import functools
import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path

import chromadb
from dotenv import load_dotenv
from openai import OpenAI
from tenacity import retry, stop_after_attempt, wait_exponential

from pipeline.schema import AcsDocument, ChunkedDocument
from pipeline.sources import DATA_DIR, PROCESSED_DIR

load_dotenv()

EMBEDDING_MODEL = "text-embedding-3-small"
BATCH_SIZE = 100

VECTORSTORE_DIR = DATA_DIR / "vectorstore"
CHROMA_DIR = VECTORSTORE_DIR / "chroma"
EMBED_MANIFEST_PATH = VECTORSTORE_DIR / "embed_manifest.json"
COLLECTION_NAME = "acs_instrument_rating"

Scalar = str | int | float


@dataclass
class EmbeddableItem:
    id: str
    text: str
    metadata: dict[str, Scalar] = field(default_factory=dict)


def _acs_items() -> list[EmbeddableItem]:
    items = []
    for path in sorted((PROCESSED_DIR / "acs").glob("*.json")):
        doc = AcsDocument.model_validate_json(path.read_text(encoding="utf-8"))
        for area in doc.areas:
            for task in area.tasks:
                for element in task.elements:
                    items.append(
                        EmbeddableItem(
                            id=element.code,
                            text=f"{task.title}: {element.text}",
                            metadata={
                                "source_id": doc.source_id,
                                "doc_title": doc.title,
                                "area_code": area.code,
                                "task_code": task.code,
                                "kind": element.kind.value,
                            },
                        )
                    )
    return items


def _chunk_items() -> list[EmbeddableItem]:
    items = []
    for sub_dir in ("handbooks", "regulations"):
        for path in (PROCESSED_DIR / sub_dir).glob("*.json"):
            doc = ChunkedDocument.model_validate_json(path.read_text(encoding="utf-8"))
            for chunk in doc.chunks:
                items.append(
                    EmbeddableItem(
                        id=chunk.id,
                        text=chunk.text,
                        metadata={
                            "source_id": chunk.source_id,
                            "doc_title": chunk.doc_title,
                            "section_path": " | ".join(chunk.section_path),
                            "page_start": chunk.page_start,
                            "page_end": chunk.page_end,
                            "related_acs_codes": ",".join(chunk.related_acs_codes),
                        },
                    )
                )
    return items


def _all_items() -> list[EmbeddableItem]:
    return _acs_items() + _chunk_items()


def _load_embed_manifest() -> dict[str, str]:
    if EMBED_MANIFEST_PATH.exists():
        return json.loads(EMBED_MANIFEST_PATH.read_text(encoding="utf-8"))
    return {}


def _save_embed_manifest(manifest: dict[str, str]) -> None:
    EMBED_MANIFEST_PATH.parent.mkdir(parents=True, exist_ok=True)
    EMBED_MANIFEST_PATH.write_text(json.dumps(manifest, indent=2), encoding="utf-8")


def _text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@functools.lru_cache(maxsize=1)
def _get_collection():
    """Cached: a PersistentClient does disk I/O to open, so re-creating it on every
    CLI call is fine but would be wasteful once a long-lived server calls query()
    per HTTP request."""
    client = chromadb.PersistentClient(path=str(CHROMA_DIR))
    return client.get_or_create_collection(COLLECTION_NAME)


@functools.lru_cache(maxsize=1)
def _get_openai_client() -> OpenAI:
    return OpenAI()


@retry(stop=stop_after_attempt(4), wait=wait_exponential(multiplier=1, min=2, max=20))
def _embed_batch(client: OpenAI, texts: list[str]) -> list[list[float]]:
    resp = client.embeddings.create(model=EMBEDDING_MODEL, input=texts)
    return [d.embedding for d in resp.data]


def _batched(items: list[EmbeddableItem], size: int):
    for i in range(0, len(items), size):
        yield items[i : i + size]


def run(force: bool = False) -> dict[str, int]:
    items = _all_items()
    manifest = _load_embed_manifest()

    to_embed = [item for item in items if force or manifest.get(item.id) != _text_hash(item.text)]

    if to_embed:
        client = _get_openai_client()
        collection = _get_collection()
        for batch in _batched(to_embed, BATCH_SIZE):
            vectors = _embed_batch(client, [i.text for i in batch])
            collection.upsert(
                ids=[i.id for i in batch],
                embeddings=vectors,
                documents=[i.text for i in batch],
                metadatas=[i.metadata for i in batch],
            )
            for i in batch:
                manifest[i.id] = _text_hash(i.text)
        _save_embed_manifest(manifest)

    return {
        "total_items": len(items),
        "embedded_this_run": len(to_embed),
        "skipped_unchanged": len(items) - len(to_embed),
    }


def query(
    text: str,
    k: int = 5,
    source_id: str | None = None,
    exclude_source_ids: list[str] | None = None,
) -> list[dict]:
    client = _get_openai_client()
    vector = _embed_batch(client, [text])[0]
    collection = _get_collection()
    if source_id:
        where = {"source_id": source_id}
    elif exclude_source_ids:
        where = {"source_id": {"$nin": exclude_source_ids}}
    else:
        where = None
    result = collection.query(query_embeddings=[vector], n_results=k, where=where)

    hits = []
    for i in range(len(result["ids"][0])):
        hits.append(
            {
                "id": result["ids"][0][i],
                "text": result["documents"][0][i],
                "metadata": result["metadatas"][0][i],
                "distance": result["distances"][0][i],
            }
        )
    return hits
