"""B 담당: 샘플 청크를 OpenAI로 임베딩하고 Chroma에 저장."""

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

    collection = db.get_or_create_collection(
        name=COLLECTION_NAME,
        metadata={
            "embedding_model": MODEL,
            "data_version": "baseline_page_v1",
        },
        configuration={
            "hnsw": {"space": "cosine"}
        },
    )

    if collection.metadata.get("embedding_model") != MODEL:
        raise ValueError("기존 인덱스의 임베딩 모델이 다릅니다.")

    # 이미 모두 저장되어 있으면 API를 다시 호출하지 않음
    existing_ids = set(collection.get(ids=ids)["ids"])

    if existing_ids == set(ids) and collection.count() == len(ids):
        print("이미 저장된 샘플 인덱스입니다.")
        print("저장된 청크 수:", collection.count())
        return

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
            "related_pdf_pages": json.dumps(
                chunk.get("related_pdf_pages", [])
            ),
            "data_version": chunk.get("data_version", "sample_v1"),
        })

    # 6. Chroma에 벡터·본문·메타데이터 저장
    collection.upsert(
        ids=ids,
        embeddings=vectors,
        documents=texts,
        metadatas=metadatas,
    )

    print("Chroma 저장 성공!")
    print("저장된 청크 수:", collection.count())
    print("임베딩 모델:", MODEL)
    print("거리 지표: cosine")
    print("저장 위치:", INDEX_PATH)


if __name__ == "__main__":
    main()
