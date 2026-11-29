"""FINAL / 2단계 보완 검색 (gap fill).

9차 공식 로그: 긴 복합 질문에서 1차 근거로 '무엇을 할지'(드럼 청소, 자동 축소, 주소록 등록)는 찾았지만
'어떻게'(메뉴 경로·청소 절차·드라이버 탭)는 다른 쪽에 있어 "설명서에 기재되어 있지 않습니다"로 빠뜨린 사례가 많았다
(9차 Q1·Q5·Q6·Q11·Q14·Q20). 답에 '기재 없음' 표현이 있으면:
  1) 빠진 항목만 검색어 2~4개로 만든다 (LLM 1회, 짧은 출력)
  2) 질문의 대상 모델 필터로 Hybrid 검색해 1차 근거에 없던 청크를 더한다
  3) 늘린 근거로 답을 한 번 더 만든다
  4) 새 답이 '기재 없음'을 줄였을 때만 바꾼다. 1차가 답했는데 2차가 거절이면 1차 유지.
끄기: ANSWER_GAP_FILL=0
"""
import json
import os
import re
import time

from src.generate import CFG, _client, _parse

GAP = re.compile(r"(기재되어 있지 않|기재돼 있지 않|확인할 수 없|나와 있지 않|명시되어 있지 않|찾을 수 없|근거에 없|근거에는 없|"
                 r"포함되어 있지 않|제시되어 있지 않|안내되어 있지 않|확인되지 않|기재가 없|언급되어 있지 않|설명되어 있지 않)")

QUERY_PROMPT = """너는 Brother 프린터 설명서 검색 보조다. 질문과 1차 답변을 보고, 1차 답변이 '기재되어 있지 않다/확인할 수 없다'고 한
항목이나 질문이 물었는데 답하지 못한 항목만 찾아 설명서 검색어를 만든다.
- 검색어는 설명서 본문·제목·메뉴에 나올 법한 짧은 한국어 구절(5~15자)로 쓴다. 예: "드럼 유니트 청소", "자동 축소 설정", "주소록에 번호 저장".
- 모델명은 넣지 않는다(검색이 모델별로 걸러진다). 이미 답한 항목은 넣지 않는다.
- 1차 답변에서 알게 된 기능명·부품명·메뉴명을 활용해 '절차', '메뉴', '사양' 쪽으로 구체화한다.
- 최대 4개.
JSON 하나만: {"queries": ["검색어1", "검색어2"]}"""


def enabled():
    return os.getenv("ANSWER_GAP_FILL", "1") == "1"


def gap_count(answer):
    return len(GAP.findall(answer or ""))


def needs_fill(out):
    return gap_count(out.get("answer")) > 0


def followup_queries(question, answer):
    client, c = _client(CFG["default_llm"])
    model = os.getenv("OPENAI_MODEL", c["model"])
    r = client.chat.completions.create(
        model=model, response_format={"type": "json_object"},
        messages=[{"role": "system", "content": QUERY_PROMPT},
                  {"role": "user", "content": f"[질문]\n{question}\n\n[1차 답변]\n{answer}"}],
    )
    usage = {"input_tokens": getattr(r.usage, "prompt_tokens", 0) or 0,
             "output_tokens": getattr(r.usage, "completion_tokens", 0) or 0}
    parsed = _parse(r.choices[0].message.content)
    qs = [q.strip() for q in parsed.get("queries") or [] if isinstance(q, str) and q.strip()]
    return qs[:4], usage


def extra_hits(queries, target_models, seen, per_query=3, cap=8):
    from src.hybrid_search import hybrid_search
    models = target_models or [None]
    found = []
    for q in queries:
        for m in models:
            try:
                res = hybrid_search(question=q, target_models=[m] if m else None, top_k=per_query + 2)
            except Exception:
                continue
            taken = 0
            for h in res:
                if h["chunk_id"] in seen:
                    continue
                seen.add(h["chunk_id"])
                h = {**h, "target_model": m, "from_gap_fill": q}
                found.append(h)
                taken += 1
                if taken >= per_query:
                    break
    # 검색어마다 고르게: 검색어 순서대로 번갈아 담는다
    return found[:cap]


def fill(question, hits, target_models, first, started, budget_s=22.0):
    """first: generate() 결과(meta 제외). 바꿀 답이 있으면 (out, meta, debug), 없으면 (None, usage, debug)."""
    from src.generate import generate
    debug = {"gaps_before": gap_count(first.get("answer"))}
    usage = {"input_tokens": 0, "output_tokens": 0}
    if time.perf_counter() - started > budget_s:
        debug["skipped"] = "time_budget"
        return None, usage, debug
    try:
        queries, u = followup_queries(question, first.get("answer", ""))
    except Exception as exc:
        debug["error"] = type(exc).__name__
        return None, usage, debug
    usage = dict(u)
    debug["queries"] = queries
    if not queries:
        return None, usage, debug
    seen = {h.get("chunk_id") for h in hits}
    new = extra_hits(queries, target_models, seen)
    if os.getenv("ANSWER_GAP_UNFILTERED", "0") == "1":
        # 미지원 판단 근거(다른 모델 전용 절의 '관련 모델' 목록)는 모델 필터에 걸려 안 보임 → 필터 없이 검색어당 2개 추가
        new += extra_hits(queries, None, seen, per_query=2, cap=6)
    debug["new_chunk_ids"] = [h["chunk_id"] for h in new]
    if not new:
        return None, usage, debug
    merged = list(hits) + new
    try:
        second = generate(question, merged, llm=CFG["default_llm"], limit=len(merged))
    except Exception as exc:
        debug["error"] = type(exc).__name__
        return None, usage, debug
    meta = second.pop("meta", None) or {}
    second["_hits"] = merged  # pipeline이 꺼내 씀 (응답에는 안 나감)
    usage["input_tokens"] += meta.get("input_tokens", 0) or 0
    usage["output_tokens"] += meta.get("output_tokens", 0) or 0
    debug["gaps_after"] = gap_count(second.get("answer"))
    debug["abstained_after"] = second.get("abstained")
    if second.get("abstained") and not first.get("abstained"):
        debug["kept"] = "first_answered_second_abstained"
        return None, usage, debug
    if not second.get("abstained") and first.get("abstained"):
        debug["kept"] = "second_answered"
        return second, {**meta, **usage}, debug
    if debug["gaps_after"] < debug["gaps_before"] or (
            debug["gaps_after"] == debug["gaps_before"] and len(second.get("answer", "")) > len(first.get("answer", ""))):
        debug["kept"] = "second"
        return second, {**meta, **usage}, debug
    debug["kept"] = "first"
    return None, usage, debug
