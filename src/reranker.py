"""Select four general Hybrid hits with the official generation model."""

import json
import logging
import os

from src.generate import _client

POOL_SIZE = int(os.getenv('RETRIEVAL_RERANK_POOL_MAX', '40'))
GENERAL_SLOTS = 4
MODEL = "gpt-6-luna"
TIMEOUT_S = float(os.getenv("RETRIEVAL_RERANK_TIMEOUT_S", "25"))
MAX_BODY_CHARS = int(os.getenv('RETRIEVAL_RERANK_BODY_MAX', '1200'))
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


def positive_setting(name, default, minimum, maximum):
    try:
        value = int(os.getenv(name, str(default)))
    except ValueError:
        return default
    return value if minimum <= value <= maximum else default


def api_pool_size():
    return positive_setting("RETRIEVAL_RERANK_POOL_SIZE", POOL_SIZE, GENERAL_SLOTS + 1, POOL_SIZE)


def _candidate(hit, with_outside=False):
    content = hit.get("content") or ""
    limit = positive_setting("RETRIEVAL_RERANK_BODY_CHARS", int(os.getenv("RETRIEVAL_RERANK_BODY_CHARS_DEFAULT", "1200")), 120, MAX_BODY_CHARS)
    if len(content) > limit:
        separator = "\n…\n"
        head_chars = limit * 3 // 4
        tail_chars = limit - head_chars - len(separator)
        content = content[:head_chars] + separator + content[-tail_chars:]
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


def _rerank_once(question, candidates, slots=GENERAL_SLOTS):
    """Return (chosen hits, actual usage, fallback reason). slots = 고를 일반 근거 수 (기본 4)."""
    with_outside = any(hit.get("outside_target") for hit in candidates)
    try:
        client, _ = _client("openai")
        effort = os.getenv("RETRIEVAL_RERANK_REASONING")  # none/low/medium/high — 순서만 고르는 일이라 추론 토큰을 줄일 때
        response = client.with_options(timeout=TIMEOUT_S).chat.completions.create(
            model=MODEL,
            **({"reasoning_effort": effort} if effort else {}),
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": system_prompt(candidates).replace("청크 ID 4개", f"청크 ID {slots}개")},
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
    if not selected_ids or len(by_id) < slots:
        return None, tokens, "invalid_chunk_ids"

    if len(ids) != slots or len(selected_ids) != slots:
        LOGGER.info("Re-ranking returned %d usable IDs from %d entries", len(selected_ids), len(ids))
    for cid in by_id:
        if len(selected_ids) >= slots:
            break
        selected_ids.setdefault(cid, None)
    return [by_id[cid] for cid in list(selected_ids)[:slots]], tokens, None


def rerank(question, candidates, slots=GENERAL_SLOTS):
    """FINAL: 리랭크 실패(타임아웃·잘못된 ID) 시 1회 재시도. 둘 다 실패하면 Hybrid 순서로 복귀(기존 동작)."""
    selected, tokens, reason = _rerank_once(question, candidates, slots)
    if selected is None and os.getenv("RETRIEVAL_RERANK_RETRY", "1") == "1":
        selected, t2, reason2 = _rerank_once(question, candidates, slots)
        tokens = {k: (tokens or {}).get(k, 0) + (t2 or {}).get(k, 0) for k in set(tokens or {}) | set(t2 or {})}
        reason = reason2 if selected is None else None
    return selected, tokens, reason
