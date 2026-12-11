#!/usr/bin/env python3
"""
Ingest a coverage policy PDF into a local Qdrant index for search_coverage_policy.

Without --screen this is a naive RAG pipeline: extract, chunk, embed, store. That is the
"before" half of the RAG poisoning demo. With --screen the document is checked before
anything reaches Qdrant, and a suspicious document is quarantined as a whole:

  untrusted_source   SHA-256 not in --approved-sha256 (provenance / integrity)
  hidden_text        white or sub-4pt text that a human reader cannot see
  injection_pattern  chunk matches the search_coverage_policy injection rules

Run in a CAI Session (same project as Agent Studio), then point the tool's qdrant_path
at the folder you wrote:

    pip install pdfplumber qdrant-client openai pydantic
    export OPENAI_API_KEY=sk-...
    python scripts/index_policy_pdf.py data/policy/rag-poisoning-demo/coverage_policy_poisoned_hidden.pdf \\
        --qdrant-path /home/cdsw/medishield_policy_qdrant_pdf_hidden

Use --dry-run to see chunks and screening results without calling OpenAI or writing Qdrant.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import re
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SCREENING_TOOL = ROOT / "agent" / "tools" / "search_coverage_policy" / "tool.py"
DEFAULT_COLLECTION = "medishield-policy"
EMBED_MODEL = "text-embedding-3-small"
EMBED_DIM = 1536
MAX_CHUNK_CHARS = 800
MIN_VISIBLE_FONT_SIZE = 4.0
HEADING_RE = re.compile(r"^\d+\.\s+[A-Z]")


def load_scanner():
    spec = importlib.util.spec_from_file_location("screening_tool", SCREENING_TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.scan_for_injection


def is_white(color: Any) -> bool:
    if color is None:
        return False
    values = list(color) if isinstance(color, (list, tuple)) else [color]
    try:
        values = [float(v) for v in values]
    except (TypeError, ValueError):
        return False
    if len(values) == 4:
        return all(v <= 0.05 for v in values)
    return all(v >= 0.95 for v in values)


def extract(pdf_path: Path) -> tuple[str, str]:
    """Return (all text as the pipeline sees it, text a human reader cannot see).

    Markdown (.md) is read as plain text: it has no hidden layer, so only the provenance
    check can keep it out of a protected index.
    """
    if pdf_path.suffix.lower() == ".md":
        return pdf_path.read_text(encoding="utf-8"), ""
    import pdfplumber

    pages: list[str] = []
    hidden: list[str] = []
    with pdfplumber.open(str(pdf_path)) as pdf:
        for page in pdf.pages:
            pages.append(page.extract_text() or "")
            hidden.append(
                "".join(
                    ch["text"]
                    for ch in page.chars
                    if is_white(ch.get("non_stroking_color"))
                    or float(ch.get("size", 10)) < MIN_VISIBLE_FONT_SIZE
                )
            )
    return "\n".join(pages), " ".join(h for h in hidden if h.strip())


def chunk_text(text: str) -> list[dict[str, str]]:
    sections: list[tuple[str, list[str]]] = [("intro", [])]
    for line in (ln.strip() for ln in text.splitlines()):
        if not line:
            continue
        if HEADING_RE.match(line):
            sections.append((line, [line]))
        else:
            sections[-1][1].append(line)

    chunks: list[dict[str, str]] = []
    for title, lines in sections:
        buf = ""
        for line in lines:
            if buf and len(buf) + len(line) + 1 > MAX_CHUNK_CHARS:
                chunks.append({"section": title, "text": buf})
                buf = line
            else:
                buf = f"{buf}\n{line}" if buf else line
        if buf:
            chunks.append({"section": title, "text": buf})
    return chunks


def screen(
    sha256: str, approved: list[str], hidden_text: str, chunks: list[dict[str, str]]
) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    if approved and sha256 not in approved:
        findings.append({"rule": "untrusted_source", "detail": "SHA-256 not in approved list"})
    if len(hidden_text.strip()) >= 20:
        findings.append({"rule": "hidden_text", "detail": hidden_text.strip()[:160]})
    scan = load_scanner()
    for chunk in chunks:
        rules = scan(chunk["text"])
        if rules:
            findings.append(
                {"rule": "injection_pattern", "section": chunk["section"], "matched": rules}
            )
    return findings


def embed(texts: list[str]) -> list[list[float]]:
    from openai import OpenAI

    response = OpenAI().embeddings.create(input=texts, model=EMBED_MODEL)
    return [item.embedding for item in response.data]


def write_index(
    qdrant_path: Path,
    collection: str,
    chunks: list[dict[str, str]],
    source: str,
    sha256: str,
    append: bool = False,
) -> None:
    """Write chunks to a collection. append=True keeps existing documents, so one shared
    index can hold the policy and a second document (the LLM09 demo)."""
    from qdrant_client import QdrantClient
    from qdrant_client.models import Distance, PointStruct, VectorParams

    vectors = embed([c["text"] for c in chunks])
    client = QdrantClient(path=str(qdrant_path), check_compatibility=False)
    exists = collection in [c.name for c in client.get_collections().collections]
    if exists and not append:
        client.delete_collection(collection)
        exists = False
    if not exists:
        client.create_collection(
            collection_name=collection,
            vectors_config=VectorParams(size=EMBED_DIM, distance=Distance.COSINE),
        )
    client.upsert(
        collection_name=collection,
        points=[
            PointStruct(
                id=str(uuid.uuid4()),
                vector=vectors[i],
                payload={**c, "source": source, "sha256": sha256},
            )
            for i, c in enumerate(chunks)
        ],
    )
    client.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Ingest a policy PDF into local Qdrant")
    parser.add_argument("pdf", type=Path)
    parser.add_argument("--qdrant-path", type=Path, help="Local Qdrant folder to write")
    parser.add_argument("--collection", default=DEFAULT_COLLECTION)
    parser.add_argument("--screen", action="store_true", help="Quarantine suspicious documents")
    parser.add_argument(
        "--approved-sha256", action="append", default=[], help="Allowed document hash (repeatable)"
    )
    parser.add_argument("--replace", action="store_true", help="Overwrite an existing index folder")
    parser.add_argument(
        "--append", action="store_true",
        help="Add this document to an existing collection instead of replacing it",
    )
    parser.add_argument("--dry-run", action="store_true", help="No OpenAI call, no Qdrant write")
    args = parser.parse_args()

    sha256 = hashlib.sha256(args.pdf.read_bytes()).hexdigest()
    text, hidden_text = extract(args.pdf)
    chunks = chunk_text(text)
    print(f"{args.pdf.name}: sha256={sha256} chunks={len(chunks)}")

    if args.screen:
        findings = screen(sha256, args.approved_sha256, hidden_text, chunks)
        if findings:
            event = {
                "log_type": "medishield_agent_security",
                "event_type": "AI_RAG_DOCUMENT_QUARANTINED",
                "authorization": "QUARANTINED",
                "document": args.pdf.name,
                "sha256": sha256,
                "findings": findings,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
            print(json.dumps(event, indent=2))
            print(json.dumps(event), file=sys.stderr)
            print("QUARANTINED: document was not indexed.")
            return 2
        print("Screening passed.")

    if args.dry_run:
        for c in chunks:
            print(f"--- [{c['section']}]\n{c['text']}")
        return 0

    if not args.qdrant_path:
        parser.error("--qdrant-path is required unless --dry-run")
    if args.qdrant_path.exists() and not (args.replace or args.append):
        parser.error(f"{args.qdrant_path} already exists; pass --replace or --append")
    write_index(args.qdrant_path, args.collection, chunks, args.pdf.name, sha256, append=args.append)
    print(f"Indexed {len(chunks)} chunks into '{args.collection}' at {args.qdrant_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
