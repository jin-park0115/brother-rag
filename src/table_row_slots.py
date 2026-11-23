"""Optional table-row evidence slots for the v1.7 Hybrid answer pipeline.

Disabled unless RETRIEVAL_TABLE_SLOTS=1 or 2 is set. Uses the existing
Chroma embeddings for table rows and reuses the vector_search OpenAI client.
The ranking intentionally matches evaluation/retrieval_slot_eval.py.
"""
from __future__ import annotations

import functools
import json
import os
from pathlib import Path

import numpy as np

from src.vector_search import ROOT, _clients


@functools.lru_cache(maxsize=1)
def _table_data():
    """Load v1.7 table chunks + stored document vectors once per process."""
    path = Path(ROOT) / "data/processed/chunks.jsonl"
    if not path.is_file():
        raise FileNotFoundError(f"Table-row source chunks not found: {path}")

    _, collection = _clients()
    meta = collection.metadata or {}
    if meta.get("data_version") != "a_chunk800_v1.7":
        raise RuntimeError(f"Table slots require v1.7 index, got {meta.get('data_version')!r}")

    rows = {}
    with path.open(encoding="utf-8") as file:
        for line in file:
            if line.strip():
                chunk = json.loads(line)
                if chunk.get("chunk_type") == "table_row":
                    rows[chunk["chunk_id"]] = chunk
    if not rows:
        raise RuntimeError("No chunk_type=table_row chunks found")

    stored = {}
    ids = list(rows)
    for start in range(0, len(ids), 100):
        result = collection.get(ids=ids[start:start + 100], include=["embeddings"])
        embs = result.get("embeddings")
        if embs is None:
            raise RuntimeError("No Chroma table-row embeddings returned")
        for chunk_id, vec in zip(result["ids"], embs):
            arr = np.asarray(vec, dtype=np.float32)
            length = float(np.linalg.norm(arr))
            stored[chunk_id] = arr / length if length else arr
    if len(stored) != len(rows):
        missing = set(rows) - set(stored)
        raise RuntimeError(f"Missing {len(missing)} table-row embeddings in Chroma")
    return rows, stored


def _table_candidates(question_vec, models, rows, vectors, per_model_k=5):
    """Search only table rows, filtering by applicable_models, not row_models.

    Using applicable_models is important for negative-evidence specifications,
    e.g. a model that does *not* support wired LAN.
    """
    from src.pipeline import interleave

    vec = np.asarray(question_vec, dtype=np.float32)
    length = float(np.linalg.norm(vec))
    if length:
        vec /= length

    result = []
    for model in (models or [None]):
        scores = []
        for chunk_id, chunk in rows.items():
            if model is not None and model not in (chunk.get("applicable_models") or []):
                continue
            scores.append((float(np.dot(vec, vectors[chunk_id])), chunk_id))
        scores.sort(key=lambda x: (-x[0], x[1]))
        for score, chunk_id in scores[:per_model_k]:
            candidate = dict(rows[chunk_id])
            candidate.update({
                "target_model": model,
                "score": score,
                "retrieval_stage": "table_row_vector_only",
            })
            result.append(candidate)
    return interleave(result)


def combine_slots(hybrid_hits, table_hits, reserved=2):
    """Reserve 1 or 2 of the final 5 slots for table evidence.

    This is the same post-interleave slot policy as the 46-question experiment:
    keep any already-present selected rows, replace lowest-ranked non-selected
    Hybrid hits with new rows, and deduplicate by chunk ID.
    """
    base = list(hybrid_hits[:5])
    if reserved == 0:
        return base
    if reserved not in (1, 2):
        raise ValueError("reserved must be 0, 1, or 2")

    chosen, seen = [], set()
    for row in table_hits:
        chunk_id = row.get("chunk_id")
        if chunk_id and chunk_id not in seen:
            chosen.append(row)
            seen.add(chunk_id)
        if len(chosen) == reserved:
            break

    present = {hit.get("chunk_id") for hit in base}
    additions = [row for row in chosen if row["chunk_id"] not in present]
    if not additions:
        return base

    protected = {row["chunk_id"] for row in chosen}
    kept = list(base)
    for _ in additions:
        remove_at = next((i for i in range(len(kept) - 1, -1, -1)
                          if kept[i].get("chunk_id") not in protected), None)
        if remove_at is not None:
            kept.pop(remove_at)
    final = (kept + additions)[:5]
    # When baseline returns fewer than 5, use other distinct table rows to fill.
    if len(final) < 5:
        ids = {hit.get("chunk_id") for hit in final}
        for row in table_hits:
            cid = row.get("chunk_id")
            if cid and cid not in ids:
                final.append(row)
                ids.add(cid)
            if len(final) == 5:
                break
    return final


def apply_table_slots(question, models, hybrid_hits, reserved=2):
    """Return first <=5 evidence items after optional table-row reservation.

    Adds one query embedding request to Hybrid; no document re-embedding.
    Throws on configuration/index/API errors so caller can fall back safely.
    """
    if reserved == 0:
        return list(hybrid_hits[:5])
    rows, vectors = _table_data()
    client, _ = _clients()
    response = client.embeddings.create(
        model=os.getenv("OPENAI_EMBEDDING_MODEL", "text-embedding-3-small"),
        input=question,  # match experiment: original question, not model-stripped
    )
    table_hits = _table_candidates(
        response.data[0].embedding, models or [], rows, vectors, per_model_k=5,
    )
    return combine_slots(hybrid_hits, table_hits, reserved=reserved)


def prewarm_table_rows():
    """Optional startup prewarm to avoid loading table vectors on first query."""
    _table_data()
