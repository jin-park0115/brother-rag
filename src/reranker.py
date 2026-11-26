"""Select four general Hybrid hits with the official generation model."""

import json
import logging
import os

from src.generate import _client

POOL_SIZE = 20
GENERAL_SLOTS = 4
MODEL = "gpt-6-luna"
TIMEOUT_S = 10.0
MAX_BODY_CHARS = 600
# 8차 리랭크 본문 길이 비교용 스위치 (600·400·150). RETRIEVAL_ 로 시작 → 답변 캐시 키에 자동 포함.
# 기본 600 = 5차와 같은 입력 (앞 450자 + "\n…\n" + 뒤 147자)
BODY_CHARS_ENV = "RETRIEVAL_RERANK_BODY_CHARS"
LOGGER = logging.getLogger(__name__)


def body_chars():
    return int(os.getenv(BODY_CHARS_ENV, str(MAX_BODY_CHARS)))


def _trim(content, max_chars):
    """max_chars 보다 길면 앞 3/4 + 구분자 + 뒤 나머지로 자른다. 600 이면 5차와 같다 (앞 450, 뒤 147).
    5차는 앞 450자를 고정으로 둬서 400·150 이면 뒤 길이가 음수가 된다 → 비율로 바꿈."""
    if len(content) <= max_chars:
        return content
    separator = "\n…\n"
    head_chars = max_chars * 3 // 4
    tail_chars = max(0, max_chars - head_chars - len(separator))
    return content[:head_chars] + separator + (content[-tail_chars:] if tail_chars else "")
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


def _candidate(hit, with_outside=False):
    content = _trim(hit.get("content") or "", body_chars())
    item = {
        "chunk_id": hit["chunk_id"],
        "title": hit.get("title"),
        "section": hit.get("section"),
        "document_id": hit.get("document_id"),
        "pdf_page": hit.get("source_pdf_page"),
        "target_model": hit.get("target_model"),
        "applicable_models": hit.get("applicable_models") or [],
        "row_models": hit.get("row_models") or [],
        "content": content,
    }
    if with_outside:   # 보조 후보가 있을 때만 필드 추가 (없으면 기존 입력과 같음)
        item["outside_target_model"] = bool(hit.get("outside_target"))
    return item


def rerank(question, candidates):
    """Return (chosen hits, actual usage, fallback reason)."""
    with_outside = any(hit.get("outside_target") for hit in candidates)
    try:
        client, _ = _client("openai")
        response = client.with_options(timeout=TIMEOUT_S).chat.completions.create(
            model=MODEL,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": system_prompt(candidates)},
                {"role": "user", "content": json.dumps({
                    "question": question,
                    "candidates": [_candidate(hit, with_outside) for hit in candidates],
                }, ensure_ascii=False)},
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
