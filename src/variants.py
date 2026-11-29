"""FINAL 실험용 변형안 (모두 기본 끔, 환경 변수로 켬).

RETRIEVAL_DECOMPOSE=1  : 답하기 전에 질문을 하위 질문 검색어로 나눠 모델 필터 Hybrid 검색 → 근거에 추가
ANSWER_VERIFY=1        : 답을 만든 뒤 검수 LLM이 질문의 요구 항목별로 답·근거를 대조 → 빠지거나 틀린 항목이 있으면
                         보완 검색 + 검수 의견을 붙여 재답변 (재답변이 거절이면 원래 답 유지)
ANSWER_ENSEMBLE=N      : 같은 근거로 답을 N개 만들고 병합 LLM이 근거로 뒷받침되는 사실을 모두 모아 최종 답 1개
"""
import json
import os
from concurrent.futures import ThreadPoolExecutor

import src.generate as G
from src.gap_fill import extra_hits, gap_count


def _llm(system, user, effort=None):
    client, c = G._client(G.CFG["default_llm"])
    model = os.getenv("OPENAI_MODEL", c["model"])
    r = client.chat.completions.create(
        model=model, response_format={"type": "json_object"},
        **({"reasoning_effort": effort} if effort else {}),
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}])
    u = {"input_tokens": getattr(r.usage, "prompt_tokens", 0) or 0,
         "output_tokens": getattr(r.usage, "completion_tokens", 0) or 0}
    return G._parse(r.choices[0].message.content), u


def _add(a, b):
    return {"input_tokens": a.get("input_tokens", 0) + b.get("input_tokens", 0),
            "output_tokens": a.get("output_tokens", 0) + b.get("output_tokens", 0)}


# ---------- 1. 사전 질문 분해 ----------
DECOMPOSE_PROMPT = """너는 Brother 프린터 설명서 검색 보조다. 질문이 묻는 항목을 빠짐없이 나눠, 항목마다 설명서에서 찾을 검색어를 만든다.
- 질문의 증상·조건에서 원인/조치를 찾는 검색어, 조치를 실행하는 메뉴 경로·절차를 찾는 검색어, 사양 수치를 찾는 검색어를 각각 만든다.
- 검색어는 설명서 제목·본문·메뉴에 나올 법한 짧은 한국어 구절(5~20자). 모델명은 넣지 않는다.
- 최대 6개.
JSON 하나만: {"queries": ["...", "..."]}"""


def decompose_enabled():
    return os.getenv("RETRIEVAL_DECOMPOSE", "0") == "1"


def decompose_hits(question, hits, target_models):
    try:
        parsed, u = _llm(DECOMPOSE_PROMPT, f"[질문]\n{question}")
    except Exception as exc:
        return [], {}, {"error": type(exc).__name__}
    qs = [q.strip() for q in parsed.get("queries") or [] if isinstance(q, str) and q.strip()][:6]
    seen = {h.get("chunk_id") for h in hits}
    new = extra_hits(qs, target_models, seen, per_query=2, cap=int(os.getenv("RETRIEVAL_DECOMPOSE_CAP", "8")))
    return new, u, {"queries": qs, "new_chunk_ids": [h["chunk_id"] for h in new]}


# ---------- 2. 검수 후 보완 ----------
VERIFY_PROMPT = """너는 Brother 프린터 기술지원 답변 검수자다. [질문]을 요구 항목(모델별 값·단위·조건, 원인, 메뉴 경로의 시작 버튼부터 끝까지, 절차, 주의사항, 계산 결과, 지원 여부)으로 나누고,
[답변]이 각 항목에 [근거]대로 답했는지 확인한다.
- missing: 답변이 빠뜨렸거나 '기재 없음'이라고 한 항목
- wrong: 근거와 다른 값·경로, 다른 모델 값, 계산 오류
- context_has: missing 항목 중 [근거]에 이미 답이 있는 것
- queries: [근거]에 없는 missing 항목을 설명서에서 찾을 짧은 검색어(모델명 제외, 최대 4개)
JSON 하나만: {"complete": true/false, "missing": [...], "wrong": [...], "context_has": [...], "queries": [...]}"""


def verify_enabled():
    return os.getenv("ANSWER_VERIFY", "0") == "1"


def verify_and_fix(question, hits, target_models, out, limit):
    """반환: (새 out 또는 None, usage, debug)"""
    usage = {"input_tokens": 0, "output_tokens": 0}
    debug = {}
    if out.get("abstained") and gap_count(out.get("answer")) == 0 and not out.get("answer"):
        return None, usage, debug
    ctx = G._context(list(hits)[:limit])
    try:
        v, u = _llm(VERIFY_PROMPT, f"[근거]\n{ctx}\n\n[질문]\n{question}\n\n[답변]\n{out.get('answer', '')}",
                    effort=os.getenv("ANSWER_VERIFY_REASONING") or None)
    except Exception as exc:
        debug["error"] = type(exc).__name__
        return None, usage, debug
    usage = _add(usage, u)
    debug["verdict"] = {k: v.get(k) for k in ("complete", "missing", "wrong", "context_has", "queries")}
    if v.get("complete") is True and not v.get("wrong"):
        return None, usage, debug
    queries = [q for q in v.get("queries") or [] if isinstance(q, str) and q.strip()][:4]
    seen = {h.get("chunk_id") for h in hits}
    new = extra_hits(queries, target_models, seen) if queries else []
    debug["new_chunk_ids"] = [h["chunk_id"] for h in new]
    merged = list(hits)[:limit] + new
    note = "\n\n[검수 의견 — 아래 항목을 [근거]에서 다시 찾아 반영하라. 근거에 있으면 반드시 답하고, 끝까지 없을 때만 기재 없음이라고 쓴다]\n"
    note += json.dumps({k: v.get(k) for k in ("missing", "wrong")}, ensure_ascii=False)
    try:
        second = G.generate(question + note, merged, limit=len(merged))
    except Exception as exc:
        debug["error"] = type(exc).__name__
        return None, usage, debug
    meta = second.pop("meta", None) or {}
    usage = _add(usage, meta)
    if second.get("abstained") and not out.get("abstained"):
        debug["kept"] = "first"
        return None, usage, debug
    debug["kept"] = "second"
    return second, usage, debug


# ---------- 3. 앙상블 ----------
MERGE_PROMPT_TAIL = """

[추가 지시 — 병합]
아래 [후보 답변]들은 같은 [근거]로 만든 답이다. [근거]로 확인되는 사실만 골라, 질문의 모든 항목에 답하는 최종 답 하나를 만든다.
후보마다 빠진 항목이 다를 수 있으니, 어느 후보든 근거로 뒷받침되는 항목은 모두 포함하고, 후보끼리 값이 다르면 [근거]를 다시 보고 맞는 값만 쓴다.
한 후보라도 근거로 뒷받침되는 답을 했으면 거절하지 않는다. citations는 [근거] 번호."""


def ensemble_n():
    try:
        return max(0, int(os.getenv("ANSWER_ENSEMBLE", "0") or 0))
    except ValueError:
        return 0


def ensemble_generate(question, hits, limit, n):
    hits = list(hits)[:limit]
    with ThreadPoolExecutor(n) as ex:
        cands = list(ex.map(lambda _: G.generate(question, hits, limit=len(hits)), range(n)))
    usage = {"input_tokens": 0, "output_tokens": 0}
    for c in cands:
        usage = _add(usage, c.pop("meta", None) or {})
    if all(c.get("abstained") for c in cands):
        return cands[0], usage, {"candidates": n, "merged": False}
    listing = "\n\n".join(f"[후보 {i}] (거절={c.get('abstained')})\n{c.get('answer', '')}" for i, c in enumerate(cands, 1))
    try:
        parsed, u = _llm(G.SYSTEM + MERGE_PROMPT_TAIL,
                         f"[근거]\n{G._context(hits)}\n\n[질문]\n{question}\n\n[후보 답변]\n{listing}")
    except Exception as exc:
        best = min((c for c in cands if not c.get("abstained")), key=lambda c: gap_count(c.get("answer")))
        return best, usage, {"candidates": n, "merge_error": type(exc).__name__}
    usage = _add(usage, u)
    out = G.to_response(parsed, hits)
    if out.get("abstained"):
        best = min((c for c in cands if not c.get("abstained")), key=lambda c: gap_count(c.get("answer")))
        return best, usage, {"candidates": n, "merged": False, "reason": "merge_abstained"}
    return out, usage, {"candidates": n, "merged": True}
