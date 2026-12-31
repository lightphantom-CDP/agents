"""Qdrant-backed VDR passage store with provenance and quarantine-aware retrieval.

Retrieval is a containment enforcement point: passages from quarantined documents are filtered out at
query time, so containing one poisoned document does not interrupt search over the rest of the data
room or other deals.
"""

from __future__ import annotations

import hashlib
import logging
import math
import re
import uuid
from typing import Any

import httpx
from qdrant_client import QdrantClient
from qdrant_client.http import models as qm

log = logging.getLogger(__name__)

HASH_DIM = 384
TOKEN_RE = re.compile(r"[a-z0-9]+")


class HashingEmbedder:
    """Deterministic feature-hashing embedder. Used when no AWC embedding endpoint is configured."""

    dim = HASH_DIM

    def embed(self, texts: list[str]) -> list[list[float]]:
        out = []
        for text in texts:
            vec = [0.0] * self.dim
            tokens = TOKEN_RE.findall(text.lower())
            for tok in tokens + [f"{a}_{b}" for a, b in zip(tokens, tokens[1:])]:
                h = int.from_bytes(hashlib.blake2b(tok.encode(), digest_size=8).digest(), "big")
                vec[h % self.dim] += 1.0 if (h >> 63) & 1 else -1.0
            norm = math.sqrt(sum(v * v for v in vec)) or 1.0
            out.append([v / norm for v in vec])
        return out


class OpenAICompatibleEmbedder:
    """Embeddings from an OpenAI-compatible endpoint (e.g. an AWC inference endpoint)."""

    def __init__(self, base_url: str, api_key: str, model: str):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.dim = len(self.embed(["dimension probe"])[0])

    def embed(self, texts: list[str]) -> list[list[float]]:
        resp = httpx.post(
            f"{self.base_url}/embeddings",
            headers={"Authorization": f"Bearer {self.api_key}"},
            json={"model": self.model, "input": texts},
            timeout=60,
        )
        resp.raise_for_status()
        return [d["embedding"] for d in sorted(resp.json()["data"], key=lambda d: d["index"])]


def chunk_text(text: str, max_chars: int = 700, overlap: int = 100) -> list[str]:
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n|\n(?=[A-Z0-9])", text) if p.strip()]
    chunks: list[str] = []
    buf = ""
    for p in paragraphs:
        if len(buf) + len(p) + 1 <= max_chars:
            buf = f"{buf}\n{p}".strip()
            continue
        if buf:
            chunks.append(buf)
        while len(p) > max_chars:
            chunks.append(p[:max_chars])
            p = p[max_chars - overlap:]
        buf = p
    if buf:
        chunks.append(buf)
    return chunks


def point_id(chunk_id: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"lii:{chunk_id}"))


class VectorStore:
    def __init__(self, location: str, collection: str, embedder: Any, api_key: str = ""):
        if location == ":memory:":
            self.client = QdrantClient(location=":memory:")
        else:
            self.client = QdrantClient(url=location, api_key=api_key or None)
        self.collection = collection
        self.embedder = embedder
        if not self.client.collection_exists(collection):
            self.client.create_collection(
                collection, vectors_config=qm.VectorParams(size=embedder.dim, distance=qm.Distance.COSINE)
            )

    def upsert(self, chunks: list[dict[str, Any]]) -> None:
        if not chunks:
            return
        vectors = self.embedder.embed([c["text"] for c in chunks])
        self.client.upsert(
            self.collection,
            points=[qm.PointStruct(id=point_id(c["chunk_id"]), vector=v, payload=c) for c, v in zip(chunks, vectors)],
        )

    def search(self, company_id: str, query: str, top_k: int, excluded_documents: set[str]) -> list[dict[str, Any]]:
        must = [qm.FieldCondition(key="company_id", match=qm.MatchValue(value=company_id))]
        must_not = [qm.FieldCondition(key="document_id", match=qm.MatchAny(any=sorted(excluded_documents)))] if excluded_documents else []
        hits = self.client.query_points(
            self.collection,
            query=self.embedder.embed([query])[0],
            query_filter=qm.Filter(must=must, must_not=must_not),
            limit=top_k,
            with_payload=True,
        ).points
        return [{**(h.payload or {}), "score": round(float(h.score), 4)} for h in hits]

    def delete_document(self, document_id: str) -> None:
        self.client.delete(
            self.collection,
            points_selector=qm.FilterSelector(filter=qm.Filter(must=[
                qm.FieldCondition(key="document_id", match=qm.MatchValue(value=document_id))
            ])),
        )

    def document_points(self, document_id: str) -> list[dict[str, Any]]:
        points, _ = self.client.scroll(
            self.collection,
            scroll_filter=qm.Filter(must=[qm.FieldCondition(key="document_id", match=qm.MatchValue(value=document_id))]),
            limit=1000,
            with_payload=True,
        )
        return [p.payload or {} for p in points]
