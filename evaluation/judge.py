"""C / 답변 자동 채점 (gpt-6-luna 3회 다수결). Streamlit(app.py)과 비교 실행(compare_runs.py)이 같이 쓴다.
공식 채점과 다를 수 있는 참고값."""
import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

JUDGE_PROMPT = """너는 RAG 답변 채점자다. '정답'(설명서 기준)의 핵심 항목이 '답변'에 있는지만 본다.
순서대로 판단한다.
1. 정답을 핵심 항목(값·단위·메뉴 경로·모델별 구분·지원 여부)으로 나눈다. 필수 사실이 주어지면 그것이 핵심 항목이다.
2. 각 항목이 답변에 같은 뜻으로 들어 있는지 확인한다. 표현·순서·존댓말 차이는 무시한다.
   같은 뜻의 다른 표기는 같은 항목으로 본다: 범위(60~105 / 60-105), 단위(g/m² / gsm, 0.3 mm / 0.30mm), 조사, 숫자 표기(1,200 / 1200),
   영문·한글 메뉴명([General Setup] / [일반 설정], [Tray Setting (용지함 설정)] / [용지함 설정]).
   같은 항목으로 보지 않는다: 부정 표현(지원함 ↔ 지원 안 함), 다른 수치, 핵심어 일부만 겹치는 답, 다른 문항·다른 조건의 정답 문구만 쓴 답.
3. 판정:
   - correct: 핵심 항목이 모두 있고, 핵심과 모순되는 값이 없다. 정답에 없는 부가 설명이나 근거 인용은 감점하지 않는다.
   - partial: 핵심 항목 일부만 있다. 또는 핵심을 말했지만 다른 값과 섞어 '단정할 수 없다'처럼 결론을 흐렸다.
   - wrong: 핵심 항목이 없거나 틀렸다(다른 모델 값, 다른 단위, 다른 경로, 부정이 반대). 답하지 않은 경우도 wrong.
(공식 채점기 11/26 개선 공지 기준에 맞춤)
JSON 하나만: {"verdict": "correct|partial|wrong", "reason": "빠지거나 틀린 항목을 한 줄로"}"""
VERDICT_SCORE = {"correct": 1.0, "partial": 0.5, "wrong": 0.0}
JUDGE_VOTES = 3  # 채점 LLM도 흔들려서 3번 판정해 다수결


def gold_pages(q):
    pages = {(q.get("source_document"), p) for p in q.get("source_pdf_pages") or []}
    pages |= {(a.get("document_id"), a.get("pdf_page")) for a in q.get("alt_evidence") or []}
    for part in q.get("evidence_parts") or []:   # Day-4 REASONING: 두 문서에 걸친 근거 (A #60)
        pages |= {(part.get("document_id"), p) for p in part.get("pdf_pages") or []}
    return pages


def evidence_score(q, cited):
    """근거 점수. evidence_parts가 있으면 부분마다 인용이 하나라도 맞았는지의 비율, 없으면 정답 쪽 하나라도 맞으면 1."""
    parts = q.get("evidence_parts") or []
    if parts:
        hit = sum(bool(cited & {(p.get("document_id"), pg) for pg in p.get("pdf_pages") or []}) for p in parts)
        return hit / len(parts)
    return 1.0 if cited & gold_pages(q) else 0.0


def _judge_once(user):
    from src.generate import CFG, _client
    client, c = _client(CFG["default_llm"])
    for attempt in range(3):   # 채점기만 재시도 (네트워크 순간 끊김 11/25). 서버 답변 쪽은 재시도하지 않음
        try:
            r = client.chat.completions.create(model=c["model"], messages=[
                {"role": "system", "content": JUDGE_PROMPT}, {"role": "user", "content": user}],
                response_format={"type": "json_object"})
            break
        except Exception:
            if attempt == 2:
                raise
    v = json.loads(r.choices[0].message.content)
    return (v.get("verdict") if v.get("verdict") in VERDICT_SCORE else "wrong"), v.get("reason", "")


@lru_cache(maxsize=4096)  # 같은 질문·같은 답이면 같은 판정
def _judge(question, gold_answer, facts, answer):
    user = f"질문: {question}\n정답: {gold_answer}" + (f"\n필수 사실: {facts}" if facts else "") + f"\n답변: {answer}"
    with ThreadPoolExecutor(JUDGE_VOTES) as ex:
        votes = list(ex.map(_judge_once, [user] * JUDGE_VOTES))
    count = Counter(v for v, _ in votes)
    top, n = count.most_common(1)[0]
    verdict = top if n > 1 else "partial"  # 셋 다 다르면 중간값
    reason = next((r for v, r in votes if v == verdict), "")
    tally = " / ".join(f"{k} {count[k]}" for k in VERDICT_SCORE if count[k])
    return verdict, f"[{tally}] {reason}"


def judge(q, answer):
    return _judge(q["question"], str(q.get("gold_answer")), json.dumps(q.get("required_facts"), ensure_ascii=False)
                  if q.get("required_facts") else "", answer)
