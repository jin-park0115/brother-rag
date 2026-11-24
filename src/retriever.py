"""B 담당: 모델 라우팅 + Vector 검색 통합."""

import os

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


def retrieve(query, target_models=None, mode="vector", top_k=5):
    """검색 결과를 C에게 전달할 형태로 반환한다."""

    result = {
        "query": query,
        "target_models": [],
        "retrieval_mode": mode,
        "status": None,
        "reason": None,
        "candidates": [],
    }

    # 아직 Vector 검색만 구현됨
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

    # 대상 모델 + 대상 외 모델이 같이 있으면 대상 모델 부분은 검색 (#29 리뷰: 전체 거부보다 점수상 유리)
    # 대상 외 코드는 unsupported_codes로 넘겨서 답변에서 안내
    result["unsupported_codes"] = routing.get("unsupported_codes", [])
    if routing_status == "unsupported_model" and routing["target_models"]:
        routing_status = "resolved"
        result["reason"] = "partial_unsupported"

    # 모델명 없음·모호한 코드는 되물을 수 없으니(질문 1회) 거부하지 않고 모델 필터 없이 검색
    if routing_status in ("missing_model", "ambiguous_model"):
        try:
            result["candidates"] = (hybrid_search if mode == "hybrid" else vector_search)(question=query, target_models=None, top_k=top_k)
        except Exception as exc:
            result["status"] = "retrieval_error"
            result["reason"] = type(exc).__name__
            return result
        result["status"] = "retrieved" if result["candidates"] else "abstained"
        result["reason"] = routing_status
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
            candidates = (hybrid_search if mode == "hybrid" else vector_search)(
                question=query,
                target_models=[model],
                top_k=top_k,
            )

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
