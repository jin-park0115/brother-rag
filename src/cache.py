"""C / 답변 캐시 — 대회 필수 최적화(캐싱) 1종.

키 = 정규화 질문 + 검색된 chunk_id 순서 + 생성 모델 + 프롬프트 원문 해시 + 설정.
→ 인덱스·검색 방식·프롬프트·모델이 바뀌면 chunk_id나 해시가 달라져서 자동으로 새로 생성 (오래된 답 재사용 방지).
캐시 적중이면 LLM을 안 부르므로 usage 토큰 0, cache_hit=true (공지 621 13절).
끄기: ANSWER_CACHE=0 (평가에서 답 흔들림을 볼 때)
"""
import hashlib
import json
import os
import re
from pathlib import Path

DIR = Path(__file__).resolve().parents[1] / "data/cache/answers"  # git에 안 올림


def enabled():
    # FINAL 규정: 2회차에 이전 답변 전체를 재사용하는 캐시 금지 → 기본 끔. 로컬 실험에서만 ANSWER_CACHE=1
    return os.getenv("ANSWER_CACHE", "0") == "1"


def key(question, chunk_ids, model, prompt, settings):
    q = re.sub(r"\s+", " ", question).strip().lower()
    raw = json.dumps([q, chunk_ids, model, hashlib.sha256(prompt.encode()).hexdigest(), settings], ensure_ascii=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def get(k):
    if not enabled():
        return None
    p = DIR / f"{k}.json"
    try:
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
    except (OSError, json.JSONDecodeError):
        return None  # 깨진 캐시는 무시하고 새로 생성


def put(k, value):
    if not enabled():
        return
    try:
        DIR.mkdir(parents=True, exist_ok=True)
        tmp = DIR / f"{k}.tmp"
        tmp.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
        tmp.replace(DIR / f"{k}.json")
    except OSError:
        pass  # 캐시 저장 실패가 응답을 막으면 안 됨
