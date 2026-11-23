"""B 담당: 청크를 OpenAI로 임베딩하고 Chroma에 저장.

청크 파일(chunk_id 집합)이 바뀌면 컬렉션을 지우고 새로 만든다 — upsert만 하면 옛 청크가 섞여 검색됨 (#29 리뷰).
"""

import json
import os
from pathlib import Path

import chromadb
from dotenv import load_dotenv
from openai import OpenAI

ROOT = Path(__file__).resolve().parent.parent
CHUNKS_PATH = ROOT / os.getenv("CHUNKS_PATH", "data/processed/chunks.jsonl")
INDEX_PATH = ROOT / os.getenv("CHROMA_INDEX_DIR", "data/indexes/chroma_v1")
COLLECTION_NAME = os.getenv("CHROMA_COLLECTION", "brother_vector_v1")

load_dotenv(ROOT / ".env")

CATALOG = json.loads((ROOT / "config/model_catalog.json").read_text(encoding="utf-8"))
META_SCHEMA = "v3_row_model_flags"  # 메타데이터 구조가 바뀌면 올림 → 인덱스 자동 재생성

MODEL = os.getenv(
    "OPENAI_EMBEDDING_MODEL",
    "text-embedding-3-small",
)


def main():
    # 1. 샘플 청크 읽기
    with CHUNKS_PATH.open(encoding="utf-8") as f:
        chunks = [
            json.loads(line)
            for line in f
            if line.strip()
        ]

    if not chunks:
        raise ValueError("청크 파일이 비어 있습니다.")

    ids = [chunk["chunk_id"] for chunk in chunks]

    if len(set(ids)) != len(ids):
        raise ValueError("중복된 chunk_id가 있습니다.")

    print(f"청크 {len(chunks)}개 읽기 성공")

    # 2. Chroma 저장 공간 만들기
    INDEX_PATH.mkdir(parents=True, exist_ok=True)

    db = chromadb.PersistentClient(
        path=str(INDEX_PATH)
    )

    data_version = chunks[0].get("data_version", "unknown")
    wanted = {"embedding_model": MODEL, "data_version": data_version, "meta_schema": META_SCHEMA}

    existing = next((c for c in db.list_collections() if c.name == COLLECTION_NAME), None)
    if existing is not None:
        old = db.get_collection(COLLECTION_NAME)
        same = (all(old.metadata.get(k) == v for k, v in wanted.items())
                and old.count() == len(ids) and set(old.get(ids=ids)["ids"]) == set(ids))
        if same:
            print("이미 같은 청크로 만든 인덱스입니다. (다시 만들려면 컬렉션을 지우세요)")
            print("저장된 청크 수:", old.count(), "· data_version:", data_version)
            return
        print(f"청크가 바뀌어서 기존 컬렉션({old.count()}개, {old.metadata.get('data_version')})을 지우고 새로 만듭니다.")
        db.delete_collection(COLLECTION_NAME)

    collection = db.create_collection(
        name=COLLECTION_NAME,
        metadata=wanted,
        configuration={
            "hnsw": {"space": "cosine"}
        },
    )

    # 3. 제목 + 본문을 임베딩 입력으로 준비
    texts = [
        chunk["title"] + "\n" + chunk["content"]
        for chunk in chunks
    ]

    # 4. OpenAI 임베딩 생성
    if not os.getenv("OPENAI_API_KEY"):
        raise ValueError("OPENAI_API_KEY가 설정되지 않았습니다.")

    client = OpenAI(
        api_key=os.environ["OPENAI_API_KEY"],
        timeout=30.0,
        max_retries=1,
    )

    # 전체 PDF(1천여 청크)는 요청 1번 한도를 넘으므로 나눠서 임베딩
    vectors = []
    for start in range(0, len(texts), 64):
        response = client.embeddings.create(
            model=MODEL,
            input=texts[start:start + 64],
        )
        vectors += [
            item.embedding
            for item in sorted(
                response.data,
                key=lambda item: item.index
            )
        ]
        print(f"임베딩 {len(vectors)}/{len(texts)}")

    print("임베딩 생성 성공")
    print("벡터 차원:", len(vectors[0]))

    # 5. 모델·문서·페이지 정보를 메타데이터로 저장
    metadatas = []

    for chunk in chunks:
        is_table = chunk.get("chunk_type") == "table_row"
        row_models = chunk.get("row_models")
        if is_table and not isinstance(row_models, list):
            raise ValueError("Missing row_models: " + chunk["chunk_id"])
        effective_models = row_models if is_table else chunk["applicable_models"]
        metadatas.append({
            "document_id": chunk["document_id"],
            "chunk_id": chunk["chunk_id"],
            "title": chunk["title"],
            "section": chunk.get("section") or "",
            "source_pdf_page": chunk["source_pdf_page"],
            "printed_page": chunk.get("printed_page") or -1,
            "applicable_models": json.dumps(
                chunk["applicable_models"],
                ensure_ascii=False,
            ),
            "row_models": json.dumps(
                chunk.get("row_models", []), ensure_ascii=False
            ),
            "chunk_type": chunk.get("chunk_type", "section"),
            "related_pdf_pages": json.dumps(
                chunk.get("related_pdf_pages", [])
            ),
            "data_version": chunk.get("data_version", "sample_v1"),
            # 모델별 true/false 키 → Chroma where 필터로 DB에서 바로 거름 (#29 리뷰)
            **{f"m_{m}": m in effective_models for m in CATALOG},
        })

    # 6. Chroma에 벡터·본문·메타데이터 저장
    collection.upsert(
        ids=ids,
        embeddings=vectors,
        documents=texts,
        metadatas=metadatas,
    )

    print("Chroma 저장 성공!")
    print("저장된 청크 수:", collection.count(), "· data_version:", data_version)
    print("임베딩 모델:", MODEL)
    print("거리 지표: cosine")
    print("저장 위치:", INDEX_PATH)


if __name__ == "__main__":
    main()
