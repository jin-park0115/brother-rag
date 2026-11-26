"""B 담당: 모델 라우팅 + Vector 검색 통합."""

import os
import re

from src.model_router import extract_models, load_models
from src.vector_search import vector_search
from src.hybrid_search import hybrid_search

# 같은 제품군 보조 후보 (기본 3: 4차 제출 설정. 0으로 두면 꺼짐 = 기존 4차 빌드와 동일)
# 모델 필터는 '질문 모델에 적용되는 청크'만 남겨서, "그 기능은 다른 모델 전용 → 미지원"이라는 근거
# (예: DCP-T530DW 질문에 '관련 모델: MFC-T930DW/MFC-T935DW'인 볼륨 절)가 후보에 들어오지 못한다.
# 리랭킹 후보를 모을 때(top_k > 5)만 같은 제품군의 다른 모델 필터로 몇 개 더 찾아 outside_target 으로 붙인다.
SIBLING_ENV = "RETRIEVAL_SIBLING_K"   # RETRIEVAL_ 로 시작 → 답변 캐시 키에 자동 포함
DEFAULT_SIBLING_K = "3"                # 환경 변수 없이 띄워도 켜짐 → main SHA = 제출 설정 (빠뜨림 실수 방지)
FALLBACK_DEPTH = 5                     # 4+1 복귀 경로가 쓰는 모델별 순위 (pipeline: rank <= 5)
DECOMPOSE_ENV = "RETRIEVAL_DECOMPOSE"
MAX_PART_QUERIES = 2

_PART_BOUNDARY = re.compile(
    r"(?:[?？!！。\n]+|\.(?=\s|$)|(?<=[가-힣])(?:이고|이며|되고|되며)(?=[\s,，]|$)[,，]?|"
    r"[\s,，]+(?:그리고|또한)(?=\s))\s*(?:(?:그리고|또한)\s+)?"
)
_MODEL_SUFFIX = r"(?:에서|으로|에게|의|로|은|는|이|가|과|와|이나|나|하고|,)(?=\s|$)"
_FOLLOW_UP = re.compile(r"(?:에도|도|은|는)?\s*(?:있나요|있습니까|되나요|됩니까|가능한가요|지원하나요|지원합니까)$")
_CONDITION = re.compile(r"할\s*때|인\s*경우|이면|라면|크기|최대|최소|기준|이상|이하|미만|초과")
_QUESTION_END = re.compile(r"(?:할\s*수\s*있나(?:요)?|할\s*수\s*있습니까|가능한가요|인가요|입니까|인가|는요)$")


def sibling_k():
    try:
        return max(0, int(os.getenv(SIBLING_ENV, DEFAULT_SIBLING_K) or 0))
    except ValueError:
        return 0


def _family(model):
    return "inkjet" if "-T" in model else "laser"


def sibling_models(model):
    """같은 제품군(잉크젯/레이저)의 다른 지원 모델."""
    return [m for m in load_models() if m != model and _family(m) == _family(model)]


def _sibling_candidates(search, query, model, k, top_k, seen):
    """질문 모델에 적용되지 않는 같은 제품군 청크 k개. 순위는 top_k 뒤로 둬서 복귀 경로(rank <= 5)에 안 들어감."""
    siblings = sibling_models(model)
    if not siblings or k <= 0:
        return []
    out = []
    for c in search(question=query, target_models=siblings, top_k=k * 3):
        if c["chunk_id"] in seen or model in (c.get("applicable_models") or []):
            continue
        seen.add(c["chunk_id"])
        c.update({"target_model": model, "outside_target": True, "rank": top_k + len(out) + 1})
        out.append(c)
        if len(out) >= k:
            break
    return out


def family_models(query):
    """모델 코드 없이 '잉크젯'/'레이저' 중 하나만 말한 질문 → 그 제품군 지원 모델 (11/24 Q20: 레이저 양면 행이
    잉크젯 질문의 후보를 차지). 둘 다 있거나 둘 다 없으면 None(기존처럼 필터 없음)."""
    ink, laser = "잉크젯" in query, "레이저" in query
    if ink == laser:
        return None
    return [m for m in load_models() if _family(m) == ("inkjet" if ink else "laser")]


def fuse(lists, top_k, extra_flag="from_rewrite"):
    """기준 후보와 추가 검색 후보를 RRF(k=60)로 합친다.
    기준 후보는 rank를 그대로 두고, 추가 검색에서만 찾은 후보는 rank를 top_k 뒤로 둔다."""
    score, item = {}, {}
    for lst in lists:
        for i, c in enumerate(lst):
            cid = c["chunk_id"]
            score[cid] = score.get(cid, 0.0) + 1.0 / (60 + i + 1)
            item.setdefault(cid, c)
    original = {c["chunk_id"] for c in lists[0]} if lists else set()
    out, extra = [], 0
    for cid in sorted(score, key=lambda k: -score[k]):
        c = item[cid]
        if cid not in original:
            extra += 1
            c = {**c, "rank": top_k + extra, extra_flag: True}
        out.append(c)
    return out


def _search_with_rewrites(search, query, extra_queries, target_models, top_k):
    """원래 질문 + 재작성 검색어를 같은 모델 필터로 검색해 합친다. 재작성 검색 실패는 무시(원래 결과 유지)."""
    base = search(question=query, target_models=target_models, top_k=top_k)
    if not extra_queries:
        return base
    lists = [base]
    for q in extra_queries:
        try:
            lists.append(search(question=q, target_models=target_models, top_k=top_k))
        except Exception:
            continue
    return fuse(lists, top_k)


def _part_queries(question, models, model=None):
    """모델별로 필요한 절을 남기고, 생략된 후속 질문에 앞 절의 기능을 이어 준다."""
    question = question.strip()
    parts = [part.strip(" ,，") for part in _PART_BOUNDARY.split(question) if part.strip(" ,，")]
    if not parts:
        return []
    variants, previous = [], ""
    for part in parts:
        mentioned = {name for name in models if re.search(re.escape(name), part, re.IGNORECASE)}
        neutral = part
        for name in mentioned:
            neutral = re.sub(re.escape(name) + "(?:" + _MODEL_SUFFIX + ")?", "", neutral,
                             flags=re.IGNORECASE)
        neutral = re.sub(r"\s+", " ", neutral.strip(" ,，"))
        neutral = re.sub(r"^(?:(?:및|또는|중)\s+)+", "", neutral)
        if not neutral:
            continue
        contextual = bool(previous and _FOLLOW_UP.fullmatch(neutral))
        topic = previous if contextual else neutral
        if model is None or not mentioned or model in mentioned:
            compact = _QUESTION_END.sub("", topic).strip()
            compact = re.sub(r"[가-힣]+\s+수\s+있는\s+", "", compact)
            changed_condition = _CONDITION.search(topic) and compact != topic
            if compact and (len(parts) > 1 or len(models) > 1 or changed_condition):
                variants.append(f"{model} {compact}" if model else compact)
        if not contextual:
            previous = neutral
    return [variant for variant in dict.fromkeys(variants) if variant != question][:MAX_PART_QUERIES]


def _search_parts(search, question, extra_queries, target_models, top_k, parts):
    base = _search_with_rewrites(search, question, extra_queries, target_models, top_k)
    if not parts:
        return base
    part_hits = []
    for part in parts:
        if part in (extra_queries or ()):
            continue
        try:
            hits = search(question=part, target_models=target_models, top_k=FALLBACK_DEPTH)
        except Exception:
            continue
        if hits:
            part_hits.append(hits)
    if not part_hits:
        return base

    # 원 질문의 복귀 순위를 유지하고, 부분별 1위가 누락되면 앞쪽에 놓는다.
    protected = [hit for hit in base if hit["rank"] <= FALLBACK_DEPTH]
    seen = {hit["chunk_id"] for hit in protected}
    fused = fuse([base, *part_hits], top_k, extra_flag="from_decomposition")
    by_id = {hit["chunk_id"]: hit for hit in fused}
    promoted = []
    for hits in part_hits:
        cid = hits[0]["chunk_id"]
        if cid not in seen:
            promoted.append(by_id[cid])
            seen.add(cid)
    return protected[:2] + promoted + protected[2:] + [
        hit for cid, hit in by_id.items() if cid not in seen
    ]


def retrieve(query, target_models=None, mode="vector", top_k=5, extra_queries=None):
    """검색 결과를 C에게 전달할 형태로 반환한다.
    extra_queries: 질의 재작성 검색어 (리랭킹 후보를 모을 때만 pipeline이 넘김). 모델 필터는 원래 질문 기준."""

    result = {
        "query": query,
        "target_models": [],
        "retrieval_mode": mode,
        "status": None,
        "reason": None,
        "candidates": [],
    }

    if mode not in ("vector", "hybrid"):
        result["status"] = "retrieval_error"
        result["reason"] = "unsupported_retrieval_mode"
        return result

    if not isinstance(query, str) or not query.strip():
        result["status"] = "abstained"
        result["reason"] = "empty_question"
        return result

    if not isinstance(top_k, int) or top_k < 1:
        result["status"] = "retrieval_error"
        result["reason"] = "invalid_top_k"
        return result

    # 1. 질문에서 모델명 추출
    routing = extract_models(query)
    routing_status = routing["routing_status"]
    decompose = mode == "hybrid" and top_k > FALLBACK_DEPTH and os.getenv(DECOMPOSE_ENV, "1") == "1"

    # 대상 모델 + 대상 외 모델이 같이 있으면 대상 모델 부분은 검색 (#29 리뷰: 전체 거부보다 점수상 유리)
    # 대상 외 코드는 unsupported_codes로 넘겨서 답변에서 안내
    result["unsupported_codes"] = routing.get("unsupported_codes", [])
    if routing_status == "unsupported_model" and routing["target_models"]:
        routing_status = "resolved"
        result["reason"] = "partial_unsupported"

    # 모델명 없음·모호한 코드는 되물을 수 없으니(질문 1회) 거부하지 않고 모델 필터 없이 검색
    if routing_status in ("missing_model", "ambiguous_model"):
        family = family_models(query) if routing_status == "missing_model" else None
        try:
            parts = _part_queries(query, []) if decompose else []
            result["candidates"] = _search_parts(
                hybrid_search if mode == "hybrid" else vector_search, query, extra_queries, family, top_k, parts)
        except Exception as exc:
            result["status"] = "retrieval_error"
            result["reason"] = type(exc).__name__
            return result
        if family:
            result["target_models"] = family  # 사양표 행 슬롯도 같은 제품군에서만
        result["status"] = "retrieved" if result["candidates"] else "abstained"
        result["reason"] = routing_status + ("+family_filter" if family else "")
        return result

    if routing_status != "resolved":
        result["status"] = (
            "unsupported_model"
            if routing_status == "unsupported_model"
            else "abstained"
        )
        result["reason"] = routing_status
        return result

    detected_models = routing["target_models"]

    # 외부에서 전달한 모델 목록과 질문의 모델 목록이
    # 다르면 임의로 검색하지 않음
    if target_models is not None:
        if (
            not isinstance(target_models, list)
            or set(target_models) != set(detected_models)
        ):
            result["status"] = "retrieval_error"
            result["reason"] = "model_mismatch"
            return result

    result["target_models"] = detected_models

    # 2. 모델별 독립 검색
    try:
        for model in detected_models:
            parts = _part_queries(query, detected_models, model) if decompose else []
            candidates = _search_parts(
                hybrid_search if mode == "hybrid" else vector_search, query, extra_queries, [model], top_k, parts)

            for candidate in candidates:
                candidate["target_model"] = model

            result["candidates"].extend(candidates)

    except Exception as exc:
        result["status"] = "retrieval_error"
        result["reason"] = type(exc).__name__
        result["candidates"] = []
        return result

    # 3. 같은 제품군 보조 후보 (리랭킹 후보를 모을 때만, K=0이면 아무것도 안 함)
    # 보조 검색은 본 검색과 예외를 분리: 실패해도 본 검색 결과는 그대로 쓰고 이유만 남긴다 (#51 리뷰)
    k = sibling_k()
    if k and mode == "hybrid" and top_k > FALLBACK_DEPTH and result["candidates"]:
        seen = {c["chunk_id"] for c in result["candidates"]}
        try:
            extra = []
            for model in detected_models:
                extra.extend(_sibling_candidates(hybrid_search, query, model, k, top_k, seen))
        except Exception as exc:
            result["sibling_error"] = type(exc).__name__
        else:
            result["candidates"].extend(extra)

    # 4. 검색 결과 상태
    if result["candidates"]:
        result["status"] = "retrieved"
    else:
        result["status"] = "abstained"
        result["reason"] = "no_matching_chunks"

    return result
