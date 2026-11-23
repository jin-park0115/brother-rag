"""B 담당: 모델 필터링을 포함한 Chroma Vector 검색."""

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


def vector_search(question, target_models, top_k=5):
    """지정된 모델에 적용되는 청크만 검색한다."""
    # target_models=None → 모델명 없는 질문: 모델 필터 없이 전체 검색
    if target_models is not None and not target_models:
        return []

    search_query = remove_model_codes(question)

    if not search_query:
        return []

    load_dotenv(ROOT / ".env")

    client = OpenAI(
        api_key=os.environ["OPENAI_API_KEY"],
        timeout=30.0,
        max_retries=1,
    )

    model = os.getenv(
        "OPENAI_EMBEDDING_MODEL",
        "text-embedding-3-small",
    )

    db = chromadb.PersistentClient(path=str(INDEX_PATH))
    collection = db.get_collection(name=COLLECTION_NAME)

    # 질문 임베딩 생성
    response = client.embeddings.create(
        model=model,
        input=search_query,
    )

    query_vector = response.data[0].embedding

    # 샘플 10개를 모두 검색한 후 모델 기준으로 필터링
    # 전체 PDF 인덱스에서는 DB 측 필터로 최적화할 예정
    results = collection.query(
        query_embeddings=[query_vector],
        n_results=collection.count(),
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
