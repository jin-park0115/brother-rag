"""C / 질의 재작성: 일상 표현 질문을 설명서 용어 검색어로 바꿔 검색 후보(재현율)를 넓힌다.

3차 공식 오답·자체 질문(PA06, Q05 등)에서 정답 청크가 Hybrid 후보 40위 밖에 있던 유형용.
재작성 검색어는 원래 질문의 모델 필터를 그대로 써서 검색하고(retriever), RRF로 원래 후보와 합친다.
실패(시간 초과·형식 오류)하면 재작성 없이 기존 검색 그대로 → 답변은 절대 막지 않는다.
"""
import json
import os
import re

from src.generate import _client

REWRITE_ENV = "RETRIEVAL_REWRITE"   # RETRIEVAL_ 로 시작 → 답변 캐시 키에 자동 포함
DEFAULT_REWRITE = "0"               # 4차는 OFF(팀 결정 11/24: Q11·PA10 흔들림). 5차에 "원래 후보 보존" 방식으로 비교 후 켤 예정
MODEL = "gpt-6-luna"
TIMEOUT_S = 8.0
MAX_QUERIES = 3
PROMPT = """너는 Brother 프린터 사용자 설명서 검색어 작성기다.
사용자 질문을 설명서에서 찾기 쉬운 검색어로 바꾼다.
- 일상 표현을 설명서에 쓰일 법한 메뉴 이름, 기능 이름, 사양 항목 이름, 절차 제목으로 바꾼다.
- 질문이 여러 가지를 물으면 각 부분을 따로 찾을 수 있게 나눈다.
- 질문에 있는 모델 코드와 조건(용지 크기, 모드 등)은 유지한다.
- 질문에 없는 사실이나 답을 지어내지 않는다.
서로 다른 검색어 3개를 JSON {"queries": ["...", "...", "..."]}로만 반환한다."""


def rewrite_setting():
    return os.getenv(REWRITE_ENV, DEFAULT_REWRITE)


def rewrite(question):
    """Return (queries, usage tokens, fallback reason). 실패하면 ([], tokens, 이유)."""
    try:
        client, _ = _client("openai")
        response = client.with_options(timeout=TIMEOUT_S).chat.completions.create(
            model=MODEL,
            response_format={"type": "json_object"},
            messages=[{"role": "system", "content": PROMPT}, {"role": "user", "content": question}],
        )
    except Exception as exc:
        return [], {}, type(exc).__name__
    usage = getattr(response, "usage", None)
    tokens = {"input_tokens": getattr(usage, "prompt_tokens", 0) or 0,
              "output_tokens": getattr(usage, "completion_tokens", 0) or 0}
    try:
        queries = json.loads(response.choices[0].message.content or "")["queries"]
    except (AttributeError, IndexError, KeyError, TypeError, ValueError):
        return [], tokens, "invalid_json"
    seen, out = {question.strip()}, []
    for q in queries if isinstance(queries, list) else []:
        if not isinstance(q, str):
            continue
        q = q.strip()
        # Subqueries may omit unrelated clauses, but cannot invent a model or number.
        literal = r"(?:[A-Z]{2,3}-)?[TL]\d{3,4}[A-Z]{0,3}|\d+(?:[.,]\d+)*"
        if (not q or len(q) > 300 or q in seen
                or set(re.findall(literal, q.upper())) - set(re.findall(literal, question.upper()))):
            continue
        seen.add(q)
        out.append(q)
    return out[:MAX_QUERIES], tokens, (None if out else "empty")


if __name__ == "__main__":  # 오프라인 자기 점검 (LLM 호출 없음)
    from src.retriever import fuse
    a = [{"chunk_id": "x", "rank": 1}, {"chunk_id": "y", "rank": 2}]
    b = [{"chunk_id": "z", "rank": 1}, {"chunk_id": "x", "rank": 2}]
    fused = fuse([a, b], top_k=20)
    assert [c["chunk_id"] for c in fused] == ["x", "z", "y"], fused   # x는 두 목록에 다 있어 1위
    assert fused[0]["rank"] == 1 and fused[1]["rank"] > 20             # 원래 후보 순위 유지, 재작성 전용은 복귀 경로 밖
    print("query_rewrite OK")
