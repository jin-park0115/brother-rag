"""C / 전체 조립: 질문 → B retrieve() → C generate() → 규격 v2 응답(usage 포함)."""
import logging
import os
import time
from itertools import chain, zip_longest

from src import cache
from src.day9_lookup import lookup
from src.day9_local_rerank import rerank_local
from src.generate import CFG, NOT_FOUND, SYSTEM, answer_settings, generate
from src.reranker import GENERAL_SLOTS, MODEL as RERANK_MODEL, POOL_SIZE, api_pool_size, positive_setting, rerank, system_prompt as rerank_system_prompt
from src.query_rewrite import rewrite, rewrite_setting
from src.retriever import retrieve

GEN_MODEL = os.getenv("OPENAI_MODEL", CFG["llms"][CFG["default_llm"]]["model"])
EMBED_MODEL = os.getenv("OPENAI_EMBEDDING_MODEL", "text-embedding-3-small")
DEFAULT_TABLE_SLOTS = "1"  # 4차(11/24): Hybrid 4 + 사양표 행 1 ("4+1"). 0이면 순수 Hybrid 5
# 근거 링크: 8차부터 쓰던 links_8004.jsonl이 기본 (파일이 없으면 꺼짐) — 9차 제출 설정 = 코드 기본값
_LINKS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "processed", "links_8004.jsonl")
DEFAULT_EVIDENCE_LINKS = _LINKS if os.path.isfile(_LINKS) else None


# Final(11/30) 제출 설정 = 코드 기본값: 리랭크 없이 Hybrid 순서로 근거 8 + 사양표 행 1.
# 11/28 모의 150문항×2: base 81.4 (9차 설정 78.0), P95 10.9초, 문항당 약 4,970토큰. 9차 BGE 로컬 리랭크는 근거 재현율 86.8% → Hybrid 8칸 91.2%.
# 되돌리기: RETRIEVAL_RERANK_BACKEND=local RETRIEVAL_GENERAL_SLOTS=4 (9차) / RETRIEVAL_RERANK_BACKEND=api (API 리랭크)
DEFAULT_RERANK_BACKEND = "api"  # FINAL v3: 후보 40 API 리랭크(V23) 공식 240 Answer 95.6
DEFAULT_GENERAL_SLOTS = "20"  # FINAL v2: 320문항 비교 1위(V21)
DEFAULT_RERANK = "1"  # 4차(11/24): Hybrid 후보 20 → gpt-6-luna 리랭킹 4 + 사양표 행 1. 0이면 4+1만


def table_slots():
    return os.getenv("RETRIEVAL_TABLE_SLOTS", DEFAULT_TABLE_SLOTS)


def rerank_setting():
    return os.getenv("RETRIEVAL_RERANK", DEFAULT_RERANK)


def long_question(question):
    """긴(진단형) 질문: 분해 검색을 켜고 근거 칸을 늘린다. 공식 문항 평균 148자, 자체 평가셋 36~65자 → 긴 질문에서 근거가 5칸을 넘침.
    RETRIEVAL_LONG_Q_CHARS=0(기본)이면 꺼짐 — 비교 뒤 켠다."""
    limit = int(os.getenv("RETRIEVAL_LONG_Q_CHARS", "0") or 0)
    return limit > 0 and len(question.strip()) >= limit


def cache_settings():
    """답변 캐시 키에 넣을 검색 설정. chunk_id가 같아도 색인 내용(data_version)·슬롯·리랭킹 등 검색 설정이 바뀌면
    옛 답을 쓰지 않는다 (11/24 3차 전환 때 v1.8 답이 v1.9 서버에서 재사용된 사고)."""
    from src.vector_search import COLLECTION_NAME, _clients
    try:
        data_version = _clients()[1].metadata.get("data_version")
    except Exception:  # 색인 메타를 못 읽어도 답변은 계속 (키에 None)
        data_version = None
    env = sorted((k, v) for k, v in os.environ.items() if k.startswith("RETRIEVAL_"))  # 리랭킹 등 앞으로 생길 스위치 포함
    return [COLLECTION_NAME, data_version, table_slots(), rerank_setting(), rewrite_setting(), env]


UNSUPPORTED ="질문하신 모델은 이번 지원 대상 10개 모델(잉크젯 DCP-T530DW/T730DW/T830DW/T835DW, MFC-T930DW, 레이저 HL-L2464DW, DCP-L2605DW/L2640DW, MFC-L2805DW/L2885DW)에 포함되지 않아 설명서 근거로 답변할 수 없습니다."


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


def rerank_pool(candidates, row=None, limit=POOL_SIZE):
    """리랭킹 후보 POOL_SIZE개. 같은 제품군 보조 후보(outside_target, retriever RETRIEVAL_SIBLING_K)는
    interleave 뒤로 밀려 잘리지 않게 자리를 먼저 확보한다. 사양표 행(row)은 따로 1칸이라 후보에서 뺀다."""
    outside = [hit for hit in candidates if hit.get("outside_target")]
    own = [hit for hit in candidates if not hit.get("outside_target")]
    outside = outside[:max(0, limit - GENERAL_SLOTS)] if limit != POOL_SIZE else outside
    pool = interleave(own)[:limit - len(outside)] + outside
    return [hit for hit in pool if not row or hit["chunk_id"] != row["chunk_id"]]


def answer_question(question: str, mode: str = "hybrid", with_hits: bool = False) -> dict:
    started_at = time.perf_counter()
    slots = table_slots()
    rerank_enabled = (
        mode == "hybrid" and slots == "1" and CFG["max_context_chunks"] == 5
        and rerank_setting() == "1"
    )
    direct_hit = lookup(question) if rerank_enabled else None
    if direct_hit is not None:
        rerank_enabled = False
    # 9차 제출 설정 = 코드 기본값 (환경 변수 없이 띄워도 6단계 평가와 같게): BGE 로컬 리랭크, 후보 20
    local_enabled = rerank_enabled and os.getenv("RETRIEVAL_LOCAL_RERANK", "1") == "1"
    pool_size = positive_setting("RETRIEVAL_LOCAL_RERANK_POOL_SIZE", 40, GENERAL_SLOTS + 1, int(os.getenv("RETRIEVAL_POOL_MAX", "40"))) if local_enabled else api_pool_size()
    long_q = rerank_enabled and local_enabled and long_question(question)
    general_slots = int(os.getenv("RETRIEVAL_LONG_GENERAL_SLOTS") or 6) if long_q else int(os.getenv("RETRIEVAL_GENERAL_SLOTS") or DEFAULT_GENERAL_SLOTS)
    context_limit = general_slots + 1 if general_slots != GENERAL_SLOTS else CFG["max_context_chunks"]
    # 질의 재작성: 리랭킹 후보를 모을 때만. 실패하면 재작성 없이 기존 검색 (답변은 막지 않음)
    rewrite_debug, rewrite_usage, extra_queries = None, {}, None
    if rerank_enabled and (rewrite_setting() == "1" or long_q) and question.strip():
        started = time.perf_counter()
        extra_queries, rewrite_usage, reason = rewrite(question)
        rewrite_debug = {"queries": extra_queries, "fallback_reason": reason,
                         "latency_ms": round((time.perf_counter() - started) * 1000)}
    if direct_hit is not None:
        r = {"status": "retrieved", "candidates": [direct_hit],
             "target_models": [direct_hit["target_model"]]}
    else:
        r = retrieve(question, mode=mode, top_k=pool_size if rerank_enabled else 5,
                     extra_queries=extra_queries)
    candidates = r["candidates"]
    # Hybrid uses the same RRF pool at both depths. Keep the original per-model top 5 for fallback.
    hits = interleave([hit for hit in candidates if hit["rank"] <= 5] if rerank_enabled else candidates)
    settings = [CFG["max_context_chunks"], CFG["llms"][CFG["default_llm"]].get("temperature", CFG["temperature"]), "menu-selection-v1"]
    settings += answer_settings()  # Preserve C refusal switches in the B cache identity.
    table_slot_error = None
    rerank_debug = None
    rerank_usage = {}
    rerank_cache_key = None
    evidence_links = os.getenv("RETRIEVAL_EVIDENCE_LINKS", DEFAULT_EVIDENCE_LINKS) if rerank_enabled else None
    reserved_row_id = None
    out = None
    if direct_hit is None and mode == "hybrid" and slots in ("1", "2") and r["status"] == "retrieved":
        try:
            from src.table_row_slots import apply_table_slots, combine_slots, find_table_hits
            if rerank_enabled:
                table_hits = find_table_hits(question, r.get("target_models") or [])
                hits = combine_slots(hits, table_hits, reserved=1)
            else:
                hits = apply_table_slots(question, r.get("target_models") or [], hits, int(slots))
        except Exception as exc:
            logging.getLogger(__name__).warning("Table-row retrieval failed; keeping Hybrid hits", exc_info=True)
            table_slot_error = type(exc).__name__
        else:
            if rerank_enabled:
                row = next((hit for hit in table_hits if hit.get("chunk_id")), None)
                reserved_row_id = row["chunk_id"] if row else None
                pool = rerank_pool(candidates, row, pool_size)
                candidate_ids = [hit["chunk_id"] for hit in pool]
                rerank_debug = {
                    "candidate_ids": candidate_ids,
                    "before_top4": candidate_ids[:GENERAL_SLOTS],
                    "baseline_4_plus_1": [hit["chunk_id"] for hit in hits],
                    "fallback_reason": None,
                    "latency_ms": 0,
                }
                if row is None or len(pool) <= GENERAL_SLOTS:
                    rerank_debug["fallback_reason"] = "no_table_row" if row is None else "too_few_candidates"
                    if general_slots != GENERAL_SLOTS:  # 칸을 늘린 설정이면 사양표 행이 없어도 Hybrid 순서로 칸 수를 맞춤
                        hits = pool[:context_limit] if row is None else pool[:general_slots] + [row]
                else:
                    version = row.get("data_version")
                    if version and not evidence_links and not local_enabled:
                        rerank_cache_key = cache.key(
                            question, candidate_ids + [row["chunk_id"]], GEN_MODEL,
                            SYSTEM + "\n" + rerank_system_prompt(pool),
                            settings + [cache_settings(), version, RERANK_MODEL, "hybrid-4+1-rerank"],
                        )
                        out = cache.get(rerank_cache_key)
                        if out is not None:
                            cached_ids = out.get("retrieved_chunk_ids") or []
                            by_id = {hit["chunk_id"]: hit for hit in pool + [row]}
                            if (len(cached_ids) == 5 and cached_ids[-1] == row["chunk_id"]
                                    and all(cid in by_id for cid in cached_ids)
                                    and len(set(cached_ids)) == 5):
                                hits = [by_id[cid] for cid in cached_ids]
                                rerank_debug["cache_hit"] = True
                            else:
                                out = None
                    if out is None:
                        started = time.perf_counter()
                        selected = None
                        backend = os.getenv("RETRIEVAL_RERANK_BACKEND") or DEFAULT_RERANK_BACKEND
                        if backend == "hybrid":  # 리랭크 없이 Hybrid 순서대로 칸 채움
                            selected = pool[:general_slots]
                            rerank_debug["backend"] = "hybrid"
                        elif backend == "cascade":  # BGE(로컬, 토큰 0)로 후보를 N개로 줄인 뒤 API 리랭크가 고름 → 리랭크 입력 토큰 절감
                            short, local_error = rerank_local(question, pool, int(os.getenv("RETRIEVAL_CASCADE_N", "8")))
                            rerank_debug["backend"] = "cascade"
                            selected, rerank_usage, reason = rerank(question, short or pool, general_slots)
                        elif local_enabled and backend != "api":
                            selected, local_error = rerank_local(question, pool, general_slots)
                            rerank_debug["backend"] = "local"
                            if local_error:
                                rerank_debug["local_fallback_reason"] = local_error
                                pool = rerank_pool(candidates, row, api_pool_size())
                                rerank_debug["api_fallback_ids"] = [hit["chunk_id"] for hit in pool]
                        if selected is None:
                            selected, rerank_usage, reason = rerank(question, pool, general_slots)
                            if local_enabled:
                                rerank_debug["backend"] = "api_fallback"
                        else:
                            reason = None
                        rerank_debug["latency_ms"] = round((time.perf_counter() - started) * 1000)
                        rerank_debug["fallback_reason"] = reason
                        if selected is None:
                            rerank_cache_key = None
                        else:
                            hits = selected + [row]
    menu_debug = []
    menu_before = [hit["chunk_id"] for hit in hits]
    if rerank_enabled and rerank_debug is not None and 'pool' in locals():
        from src.menu_selection import prefer_menu
        hits, menu_debug = prefer_menu(question, hits, pool, r.get("target_models") or [], reserved_row_id)
        if menu_debug:
            out = None
            rerank_cache_key = None
    link_debug = None
    if evidence_links and r["status"] == "retrieved" and hits:
        from pathlib import Path
        from src.evidence_links import expand, load_index

        try:
            chunks = Path(__file__).resolve().parents[1] / "data/processed/chunks.jsonl"
            hits, link_debug = expand(
                question, hits, r.get("target_models") or [], context_limit,
                load_index(str(chunks), evidence_links), reserved_row_id,
            )
        except (OSError, ValueError, KeyError, TypeError):
            logging.getLogger(__name__).warning("Evidence links unavailable", exc_info=True)
            link_debug = {"error": "invalid_evidence_links"}
    debug = {"retrieval_status": r["status"], "reason": r.get("reason"), "target_models": r.get("target_models"),
             "sibling_error": r.get("sibling_error"),
             "candidates": [[h.get("chunk_id"), h.get("source_pdf_page"), round(float(h.get("score", 0)), 4)] for h in hits]}
    if os.getenv("RETRIEVAL_SEARCH_AUGMENT", "1") == "1":
        debug["search_augment"] = [
            {"chunk_id": hit["chunk_id"], "kind": hit["search_augment"]}
            for hit in candidates if "search_augment" in hit
        ]
    if direct_hit is not None:
        debug["spec_lookup"] = {"chunk_id": direct_hit["chunk_id"], "rerank_skipped": True}
    if slots in ("1", "2") and mode == "hybrid":
        debug["table_slots_requested"] = int(slots)
        debug["table_slots_fallback_error"] = table_slot_error
    if rerank_enabled and rerank_debug is None:
        rerank_debug = {"fallback_reason": table_slot_error or r["status"]}
    if rerank_debug is not None:
        rerank_debug["final_ids"] = [hit["chunk_id"] for hit in hits]
        rerank_debug["model_applicable_hits"] = {
            model: [hit["chunk_id"] for hit in hits
                    if model == hit.get("target_model") or model in (hit.get("applicable_models") or [])]
            for model in (r.get("target_models") or [])
        }
        debug["rerank"] = rerank_debug
    if link_debug is not None:
        debug["evidence_link"] = link_debug
    debug["menu_selection"] = menu_debug
    debug["menu_selection_before_ids"] = menu_before
    if long_q:
        debug["long_question"] = {"chars": len(question.strip()), "context_limit": context_limit}
    if rewrite_debug is not None:
        debug["rewrite"] = rewrite_debug
    if with_hits:  # Streamlit 화면에서 후보 원문까지 보여줄 때만 (로그엔 안 넣음)
        debug["hits"] = hits
    # 재작성 호출 토큰은 실제로 쓴 것이라 거부·캐시 적중 응답에도 포함 (usage = 실제 API 토큰 합계)
    if r["status"] == "unsupported_model":
        return {"answer": UNSUPPORTED, "evidence": [], "abstained": True, "retrieved_chunk_ids": [],
                "usage": usage(rewrite_usage), "status": "unsupported_model", "debug": debug}
    if not hits:
        # 검색 시스템 오류와 "근거 없음"을 로그에서 구분 (응답은 둘 다 거부)
        status = "retrieval_error" if r["status"] == "retrieval_error" else "abstained"
        return {"answer": NOT_FOUND, "evidence": [], "abstained": True, "retrieved_chunk_ids": [],
                "usage": usage(rewrite_usage), "status": status, "debug": debug}

    if rerank_enabled:
        k = rerank_cache_key
    elif direct_hit is not None:
        k = None
    else:
        k = cache.key(question, [h.get("chunk_id") for h in hits], GEN_MODEL, SYSTEM, settings + [cache_settings()])
        out = cache.get(k)
    if out is not None:
        out["usage"] = usage(rewrite_usage, cache_hit=True)  # 답변 생성은 캐시, 재작성 호출 토큰만
    else:
        from src import gap_fill, variants
        extra_usage = {"input_tokens": 0, "output_tokens": 0}

        def _acc(u):
            extra_usage["input_tokens"] += (u or {}).get("input_tokens", 0) or 0
            extra_usage["output_tokens"] += (u or {}).get("output_tokens", 0) or 0

        target_models = r.get("target_models") or []
        if variants.decompose_enabled():  # 실험: 사전 질문 분해 검색
            new, u, dd = variants.decompose_hits(question, list(hits)[:context_limit], target_models)
            _acc(u)
            debug["decompose"] = dd
            if new:
                hits = list(hits)[:context_limit] + new
                context_limit = len(hits)
        n_ens = variants.ensemble_n()
        if n_ens > 1:  # 실험: N개 답변 병합
            out, u, de = variants.ensemble_generate(question, hits, context_limit, n_ens)
            _acc(u)
            debug["ensemble"] = de
            meta = {}
        else:
            out = generate(question, hits, llm=CFG["default_llm"], limit=context_limit)
            meta = out.pop("meta", None) or {}
        if meta.get("abstain"):  # LLM 원래 abstained + 거절이 정해진 단계 (캐시 적중 응답에는 없음)
            debug["abstain"] = meta.pop("abstain")
        # FINAL: 답에 '기재 없음'이 있으면 빠진 항목만 다시 검색해 한 번 더 답한다 (src/gap_fill.py)
        cur_hits = list(hits)[:context_limit]
        for round_no in range(int(os.getenv("ANSWER_GAP_ROUNDS", "1") or 1)):
            if not (gap_fill.enabled() and gap_fill.needs_fill(out)):
                break
            better, fill_usage, fill_debug = gap_fill.fill(
                question, cur_hits, target_models, out, started_at,
                budget_s=float(os.getenv("ANSWER_GAP_BUDGET_S", "22")))
            debug.setdefault("gap_fill_rounds", []).append(fill_debug)
            debug["gap_fill"] = fill_debug
            _acc(fill_usage)
            if better is None:
                break
            better.pop("meta", None)
            cur_hits = better.pop("_hits", None) or cur_hits  # 다음 라운드·검수는 늘린 근거 기준
            out = better
        if variants.verify_enabled() and time.perf_counter() - started_at < float(os.getenv("ANSWER_VERIFY_BUDGET_S", "25")):
            fixed, u, dv = variants.verify_and_fix(question, cur_hits, target_models, out, len(cur_hits))
            _acc(u)
            debug["verify"] = dv
            if fixed is not None:
                out = fixed
        meta["input_tokens"] = (meta.get("input_tokens") or 0) + extra_usage["input_tokens"]
        meta["output_tokens"] = (meta.get("output_tokens") or 0) + extra_usage["output_tokens"]
        for field, tokens in chain(rerank_usage.items(), rewrite_usage.items()):
            meta[field] = (meta.get(field) or 0) + tokens
        out["usage"] = usage(meta)
        if k is not None:
            cache.put(k, {kk: v for kk, v in out.items() if kk != "usage"})
    out["status"] = "abstained" if out["abstained"] else "answered"
    if r.get("unsupported_codes") and not out["abstained"]:  # 대상 외 모델이 섞인 질문 (#29 리뷰)
        out["answer"] = (f"참고: {', '.join(r['unsupported_codes'])}은(는) 지원 대상 10개 모델이 아니어서 답변에서 제외했습니다. "
                         + out["answer"])
    out["debug"] = debug
    return out
