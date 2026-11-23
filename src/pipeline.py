"""C / 전체 조립

server.py 가 부르는 진입점. 질문 1개 → 규격 v1 응답 dict.
지금은 사전 테스트 통과용 임시 구현. retrieve()·generate()가 준비되면 여기서 연결한다.
"""


def answer_question(question: str) -> dict:
    # TODO: models = extract_models(question)
    #       hits = retrieve(question, models, mode="hybrid_rerank", top_k=5)
    #       return generate(question, hits)
    return {
        "answer": "제공된 설명서에서 해당 정보를 찾을 수 없습니다.",
        "evidence": [],
        "abstained": True,
        "retrieved_chunk_ids": [],
    }
