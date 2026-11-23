"""C / 전체 조립: 질문 → B retrieve() → C generate() → 규격 v2 응답(usage 포함)."""
import os
from itertools import chain, zip_longest

from src import cache
from src.generate import CFG, NOT_FOUND, SYSTEM, generate
from src.retriever import retrieve

GEN_MODEL = os.getenv("OPENAI_MODEL", CFG["llms"][CFG["default_llm"]]["model"])
EMBED_MODEL = os.getenv("OPENAI_EMBEDDING_MODEL", "text-embedding-3-small")
UNSUPPORTED = "질문하신 모델은 이번 지원 대상 10개 모델(잉크젯 DCP-T530DW/T730DW/T830DW/T835DW, MFC-T930DW, 레이저 HL-L2464DW, DCP-L2605DW/L2640DW, MFC-L2805DW/L2885DW)에 포함되지 않아 설명서 근거로 답변할 수 없습니다."


def usage(meta=None, cache_hit=False):
    """실제 LLM API usage. LLM을 안 불렀으면(캐시 적중·근거 없음) 0 (공지 621 13절)."""
    i, o = (meta or {}).get("input_tokens", 0) or 0, (meta or {}).get("output_tokens", 0) or 0
    return {"model": GEN_MODEL, "input_tokens": i, "output_tokens": o, "total_tokens": i + o,
            "embedding_model": EMBED_MODEL, "cache_hit": cache_hit}


def interleave(candidates):
    """두 모델 비교 질문이면 모델별 후보를 번갈아 섞는다 (generate가 앞 5개만 써서 두 번째 모델이 빠지지 않게)."""
    groups = {}
    for c in candidates:
        groups.setdefault(c.get("target_model"), []).append(c)
    out, seen = [], set()
    for c in chain.from_iterable(zip_longest(*groups.values())):
        # 두 모델 검색에 같은 청크가 함께 잡히면 한 번만 (같은 청크가 5칸 중 2칸을 차지하던 문제)
        if c and c.get("chunk_id") not in seen:
            seen.add(c.get("chunk_id"))
            out.append(c)
    return out


def answer_question(question: str, mode: str = "hybrid", with_hits: bool = False) -> dict:
    r = retrieve(question, mode=mode, top_k=5)
    hits = interleave(r["candidates"])
    # Opt-in only: default Hybrid behavior and all other retrieval modes unchanged.
    table_slots = os.getenv("RETRIEVAL_TABLE_SLOTS", "0")
    table_slot_error = None
    if mode == "hybrid" and table_slots in ("1", "2") and r["status"] == "retrieved":
        try:
            from src.table_row_slots import apply_table_slots
            hits = apply_table_slots(question, r.get("target_models") or [], hits, int(table_slots))
        except Exception as exc:
            # Never break normal answering if the optional table search fails.
            import logging
            logging.getLogger(__name__).warning("Table-row retrieval failed; keeping Hybrid hits", exc_info=True)
            table_slot_error = type(exc).__name__
    debug = {"retrieval_status": r["status"], "reason": r.get("reason"), "target_models": r.get("target_models"),
             "candidates": [[h.get("chunk_id"), h.get("source_pdf_page"), round(float(h.get("score", 0)), 4)] for h in hits]}
    if table_slots in ("1", "2") and mode == "hybrid":
        debug["table_slots_requested"] = int(table_slots)
        debug["table_slots_fallback_error"] = table_slot_error
    if with_hits:  # Streamlit 화면에서 후보 원문까지 보여줄 때만 (로그엔 안 넣음)
        debug["hits"] = hits
    if r["status"] == "unsupported_model":
        return {"answer": UNSUPPORTED, "evidence": [], "abstained": True, "retrieved_chunk_ids": [], "usage": usage(),
                "status": "unsupported_model", "debug": debug}
    if not hits:
        # 검색 시스템 오류와 "근거 없음"을 로그에서 구분 (응답은 둘 다 거부)
        status = "retrieval_error" if r["status"] == "retrieval_error" else "abstained"
        return {"answer": NOT_FOUND, "evidence": [], "abstained": True, "retrieved_chunk_ids": [], "usage": usage(),
                "status": status, "debug": debug}

    k = cache.key(question, [h.get("chunk_id") for h in hits], GEN_MODEL, SYSTEM,
                  [CFG["max_context_chunks"], CFG["llms"][CFG["default_llm"]].get("temperature", CFG["temperature"])])
    out = cache.get(k)
    if out is not None:
        out["usage"] = usage(cache_hit=True)
    else:
        out = generate(question, hits, llm=CFG["default_llm"])
        out["usage"] = usage(out.pop("meta", None))
        cache.put(k, {kk: v for kk, v in out.items() if kk != "usage"})
    out["status"] = "abstained" if out["abstained"] else "answered"
    if r.get("unsupported_codes") and not out["abstained"]:  # 대상 외 모델이 섞인 질문 (#29 리뷰)
        out["answer"] = (f"참고: {', '.join(r['unsupported_codes'])}은(는) 지원 대상 10개 모델이 아니어서 답변에서 제외했습니다. "
                         + out["answer"])
    out["debug"] = debug
    return out
