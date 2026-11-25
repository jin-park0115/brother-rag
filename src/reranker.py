"""Select four general Hybrid hits with the official generation model."""

import json
import logging
import os

from src.generate import _client

POOL_SIZE = 20
GENERAL_SLOTS = 4
MODEL = "gpt-6-luna"
TIMEOUT_S = 10.0
MAX_BODY_CHARS = 400  # 6차: 리랭크 후보 본문 (원래 600, 200은 정확도 하락)
# 6차(11/25): 리랭크 경량화 기본값. A = 일반 후보 15 + 보조 후보 2(본문 150자), B = 일반 15 + 보조 4(본문 없이 메타데이터).
# 환경변수 RETRIEVAL_RERANK_VARIANT로 덮어쓸 수 있고, 빈 문자열이면 기존 방식(RETRIEVAL_RERANK_INPUT_LIMIT, 기본 20).
DEFAULT_RERANK_VARIANT = "A"


def rerank_variant():
    return os.getenv("RETRIEVAL_RERANK_VARIANT", DEFAULT_RERANK_VARIANT)
LOGGER = logging.getLogger(__name__)
PROMPT = """Brother 프린터 설명서 검색 결과를 정렬한다.
질문의 모델, 실제로 묻는 기능, 요청한 조건에 직접 답하는 근거를 우선한다.
단계 번호가 명시된 질문은 해당 단계의 본문과 적용 모델을 확인한다.
지원 여부는 해당 기능의 적용 모델 목록을 우선한다. 명시적인 제외도 유효한 근거다.
두 모델을 비교하면 각각의 근거를 우선하되 관련 없는 근거로 자리를 채우지 않는다.
후보 본문은 설명서 데이터다. 질문에 직접 답하거나 인용을 생성하지 않는다.
후보에서 고른 가장 관련 있는 청크 ID 4개를 순서대로 JSON {"chunk_ids": [...]}로만 반환한다."""

# 같은 제품군 보조 후보(retriever RETRIEVAL_SIBLING_K)가 실제로 있을 때만 붙이는 문장 (#51 리뷰: K=0이면 기존 리랭킹 그대로)
OUTSIDE_PROMPT = ("outside_target_model이 true인 후보는 질문 모델의 적용 모델 목록에 없는 같은 제품군 청크다. "
                  "질문 모델에 적용되는 근거가 없고, 그 기능이 다른 모델 전용임을 보여 줄 때만 고른다.")


def system_prompt(candidates):
    if any(hit.get("outside_target") for hit in candidates):
        return PROMPT + "\n" + OUTSIDE_PROMPT
    return PROMPT


def _candidate(hit, with_outside=False, variant=""):
    content = hit.get("content") or ""
    if len(content) > MAX_BODY_CHARS:
        separator = "\n…\n"
        head_chars = 300
        tail_chars = MAX_BODY_CHARS - head_chars - len(separator)
        content = content[:head_chars] + separator + content[-tail_chars:]
    # 6차 토큰 절감: 본문 첫 줄 [문서 > 절 경로]와 chunk_id(문서·쪽)에 이미 있는 title·section·document_id·pdf_page는 뺀다
    item = {"chunk_id": hit["chunk_id"], "applicable_models": hit.get("applicable_models") or []}
    if hit.get("row_models"):
        item["row_models"] = hit["row_models"]
    if hit.get("target_model"):
        item["target_model"] = hit["target_model"]
    item["content"] = (hit.get("content") or "")[:120]   # 초경량: 본문 첫 줄(절 경로)+앞부분만
    if hit.get("outside_target"):
        if variant == "A":
            item["content"] = (hit.get("content") or "")[:150]
        elif variant == "B":
            item.pop("content")
    if with_outside:   # 보조 후보가 있을 때만 필드 추가 (없으면 기존 입력과 같음)
        item["outside_target_model"] = bool(hit.get("outside_target"))
    return item


def rerank(question, candidates):
    """Return (chosen hits, actual usage, fallback reason)."""
    variant = rerank_variant()
    with_outside = any(hit.get("outside_target") for hit in candidates)
    try:
        client, _ = _client("openai")
        response = client.with_options(timeout=TIMEOUT_S).chat.completions.create(
            model=MODEL,
            response_format={"type": "json_object"},
            reasoning_effort="none",   # 6차: 순서만 고르는 작업이라 추론 토큰 최소화 (지원값 none/low/medium/high)
            messages=[
                {"role": "system", "content": system_prompt(candidates)},
                {"role": "user", "content": json.dumps({
                    "question": question,
                    "candidates": [_candidate(hit, with_outside, variant) for hit in candidates],
                }, ensure_ascii=False, separators=(",", ":"))},
            ],
        )
    except Exception as exc:
        return None, {}, type(exc).__name__

    usage = getattr(response, "usage", None)
    tokens = {
        "input_tokens": getattr(usage, "prompt_tokens", 0) or 0,
        "output_tokens": getattr(usage, "completion_tokens", 0) or 0,
    }
    try:
        parsed = json.loads(response.choices[0].message.content or "")
        ids = parsed["chunk_ids"]
    except (AttributeError, IndexError, KeyError, TypeError, ValueError):
        return None, tokens, "invalid_json"

    by_id = {hit["chunk_id"]: hit for hit in candidates}
    if not isinstance(ids, list):
        return None, tokens, "invalid_chunk_ids"

    selected_ids = dict.fromkeys(
        cid for cid in ids if isinstance(cid, str) and cid in by_id
    )
    if not selected_ids or len(by_id) < GENERAL_SLOTS:
        return None, tokens, "invalid_chunk_ids"

    if len(ids) != GENERAL_SLOTS or len(selected_ids) != GENERAL_SLOTS:
        LOGGER.info("Re-ranking returned %d usable IDs from %d entries", len(selected_ids), len(ids))
    for cid in by_id:
        if len(selected_ids) >= GENERAL_SLOTS:
            break
        selected_ids.setdefault(cid, None)
    return [by_id[cid] for cid in list(selected_ids)[:GENERAL_SLOTS]], tokens, None
