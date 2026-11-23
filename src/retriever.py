"""B 담당: 모델 라우팅 + Vector 검색 통합."""

from src.model_router import extract_models
from src.vector_search import vector_search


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
    if mode != "vector":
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

    # 모델명 없는 질문은 거부하지 않고 모델 필터 없이 검색 (공통 절차 질문이 많음)
    if routing_status == "missing_model":
        try:
            result["candidates"] = vector_search(question=query, target_models=None, top_k=top_k)
        except Exception as exc:
            result["status"] = "retrieval_error"
            result["reason"] = type(exc).__name__
            return result
        result["status"] = "retrieved" if result["candidates"] else "abstained"
        result["reason"] = "missing_model"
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
            candidates = vector_search(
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

    # 3. 검색 결과 상태
    if result["candidates"]:
        result["status"] = "retrieved"
    else:
        result["status"] = "abstained"
        result["reason"] = "no_matching_chunks"

    return result
