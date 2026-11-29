"""BM25 search using Kiwi and the existing Chroma index."""

import json
import os
from functools import lru_cache
from pathlib import Path

import chromadb
from kiwipiepy import Kiwi
from rank_bm25 import BM25Okapi

from src.vector_search import remove_model_codes


ROOT = Path(__file__).resolve().parents[1]
INDEX_PATH = ROOT / os.getenv("CHROMA_INDEX_DIR", "data/indexes/chroma_v1")


def _models(value):
    if isinstance(value, list):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, list) else []
        except json.JSONDecodeError:
            return []
    return []


def _tokenize(text, kiwi):
    return [
        token.form.lower()
        for token in kiwi.tokenize(text)
        if token.tag.startswith("NN") or token.tag in {"SL", "SN", "XR", "VV", "VA"}
    ]


@lru_cache(maxsize=4)
def _load_index(collection_name):
    collection = chromadb.PersistentClient(
        path=str(INDEX_PATH)
    ).get_collection(name=collection_name)

    data = collection.get(
        include=["documents", "metadatas"]
    )

    ids = data["ids"]
    documents = data["documents"]
    metadatas = data["metadatas"]

    kiwi = Kiwi()
    tokens = [_tokenize(doc, kiwi) for doc in documents]
    bm25 = BM25Okapi(tokens) if tokens else None

    return ids, documents, metadatas, kiwi, bm25


def bm25_search(question, target_models=None, top_k=5):
    """Return model-filtered BM25 results in the Vector result format."""
    if not isinstance(question, str) or not question.strip():
        return []
    if not isinstance(top_k, int) or top_k < 1:
        return []
    if target_models is not None and not target_models:
        return []

    collection_name = os.getenv(
        "CHROMA_COLLECTION", "brother_vector_v1"
    )
    ids, documents, metadatas, kiwi, bm25 = _load_index(
        collection_name
    )

    if bm25 is None:
        return []

    search_query = remove_model_codes(question)
    query_tokens = _tokenize(search_query, kiwi)

    if not query_tokens:
        return []

    scores = bm25.get_scores(query_tokens)
    order = sorted(
        range(len(ids)),
        key=lambda i: float(scores[i]),
        reverse=True,
    )

    candidates = []

    for i in order:
        score = float(scores[i])
        if score <= 0:
            break

        meta = metadatas[i]
        applicable = _models(meta.get("applicable_models", "[]"))
        row_models = _models(meta.get("row_models", "[]"))
        effective_models = applicable

        if target_models is not None and not any(
            model in effective_models for model in target_models
        ):
            continue

        printed_page = meta.get("printed_page")
        if printed_page == -1:
            printed_page = None

        candidates.append({
            "document_id": meta["document_id"],
            "chunk_id": ids[i],
            "content": documents[i],
            "section": meta.get("section"),
            "row_models": row_models,
            "chunk_type": meta.get("chunk_type"),
            "applicable_models": applicable,
            "source_pdf_page": meta["source_pdf_page"],
            "printed_page": printed_page,
            "related_pdf_pages": _models(
                meta.get("related_pdf_pages", "[]")
            ),
            "rank": len(candidates) + 1,
            "score": score,
            "score_type": "bm25_score",
            "retrieval_stage": "bm25",
        })

        if len(candidates) >= top_k:
            break

    return candidates
