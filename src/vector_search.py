"""B 담당: 모델 필터링을 포함한 Chroma Vector 검색."""

import functools
import json
import os
import re
from pathlib import Path

import chromadb
from dotenv import load_dotenv
from openai import OpenAI

ROOT = Path(__file__).resolve().parent.parent
INDEX_PATH = ROOT / os.getenv("CHROMA_INDEX_DIR", "data/indexes/chroma_v1")
COLLECTION_NAME = os.getenv("CHROMA_COLLECTION", "brother_vector_v1")

MODEL_PATTERN = re.compile(
    r"(?<![A-Z0-9])"
    r"(?:(?:DCP|MFC|HL)-)?"
    r"[TL]\d{3,4}[A-Z]{0,3}"
    r"(?![A-Z0-9])"
    r"(?:의|은|는|이|가|와|과|랑|에서|에)?",
    re.IGNORECASE,
)


def remove_model_codes(question):
    """임베딩 검색용 질문에서 모델 코드를 제거한다."""
    cleaned = MODEL_PATTERN.sub(" ", question)
    return re.sub(r"\s+", " ", cleaned).strip()


@functools.lru_cache(maxsize=1)
def _clients():
    """OpenAI·Chroma 클라이언트는 한 번만 만든다 (#29 리뷰: 호출마다 새로 만들면 느림)."""
    load_dotenv(ROOT / ".env")
    client = OpenAI(api_key=os.environ["OPENAI_API_KEY"], timeout=30.0, max_retries=1)
    collection = chromadb.PersistentClient(path=str(INDEX_PATH)).get_collection(name=COLLECTION_NAME)
    return client, collection


@functools.lru_cache(maxsize=1024)
def query_embedding(model, query):
    client, _ = _clients()
    return tuple(client.embeddings.create(model=model, input=query).data[0].embedding)


def vector_search(question, target_models, top_k=5):
    """지정된 모델에 적용되는 청크만 검색한다."""
    # target_models=None → 모델명 없는 질문: 모델 필터 없이 전체 검색
    if target_models is not None and not target_models:
        return []

    search_query = remove_model_codes(question)

    if not search_query:
        return []

    _, collection = _clients()
    query_vector = list(query_embedding(os.getenv("OPENAI_EMBEDDING_MODEL", "text-embedding-3-small"), search_query))

    # 모델별 true/false 키가 있는 인덱스면 DB에서 바로 거른다 (#29 리뷰: 전체 1천여 개를 매번 받지 않게)
    # 옛 인덱스(샘플 등)는 키가 없어서 전부 받아 파이썬에서 거른다
    where = None
    n = collection.count()
    if target_models and collection.metadata.get("meta_schema") in {"v2_model_flags", "v3_row_model_flags"}:
        flags = [{f"m_{m}": True} for m in target_models]
        where = flags[0] if len(flags) == 1 else {"$or": flags}
        n = min(top_k, n)
    results = collection.query(
        query_embeddings=[query_vector],
        n_results=n,
        where=where,
        include=["documents", "metadatas", "distances"],
    )

    candidates = []

    for chunk_id, content, meta, distance in zip(
        results["ids"][0],
        results["documents"][0],
        results["metadatas"][0],
        results["distances"][0],
    ):
        applicable = json.loads(
            meta.get("applicable_models", "[]")
        )

        # 해당 모델에 적용되지 않는 근거는 제외
        if target_models is not None and not any(
            target in applicable
            for target in target_models
        ):
            continue

        candidates.append({
            "document_id": meta["document_id"],
            "chunk_id": chunk_id,
            "content": content,
            "section": meta.get("section"),
            "row_models": json.loads(meta.get("row_models") or "[]"),
            "chunk_type": meta.get("chunk_type"),
            "applicable_models": applicable,
            "source_pdf_page": meta["source_pdf_page"],
            "printed_page": (
                None
                if meta.get("printed_page") == -1
                else meta.get("printed_page")
            ),
            "related_pdf_pages": json.loads(
                meta.get("related_pdf_pages", "[]")
            ),
            "rank": len(candidates) + 1,
            "score": float(distance),
            "score_type": "vector_distance",
            "retrieval_stage": "vector",
        })

        if len(candidates) >= top_k:
            break

    return candidates
