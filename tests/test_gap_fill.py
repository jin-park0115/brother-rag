"""FINAL gap fill: 교체 판단·시간 예산·실패 시 1차 답 유지 (LLM·검색 호출 없이 가짜 함수로 검사).
실행: python tests/test_gap_fill.py"""
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("OPENAI_API_KEY", "test")

from src import gap_fill  # noqa: E402
import src.generate as G  # noqa: E402

HITS = [{"chunk_id": "A#p1#01", "document_id": "MAN-INKJET-CVT830", "source_pdf_page": 1}]
NEW = [{"chunk_id": "A#p181#01", "document_id": "MAN-INKJET-CVT830", "source_pdf_page": 181}]


def run(first, second, queries=("자동 축소 설정",), new=NEW, started=None):
    gap_fill.followup_queries = lambda q, a: (list(queries), {"input_tokens": 10, "output_tokens": 2})
    gap_fill.extra_hits = lambda qs, models, seen, **k: list(new)
    G.generate = lambda q, hits, llm=None, limit=None: {**second, "meta": {"input_tokens": 100, "output_tokens": 20}}
    return gap_fill.fill("질문", HITS, ["MFC-T930DW"], first, started or time.perf_counter())


ans = lambda a, ab=False: {"answer": a, "abstained": ab, "evidence": []}

# 감지
assert gap_fill.gap_count("경로는 설명서에 기재되어 있지 않습니다.") == 1
assert gap_fill.gap_count("경로는 설정 > 팩스 > 수신 설정입니다.") == 0

# 1) 기재 없음이 줄면 교체, usage 합산
out, usage, dbg = run(ans("자동 축소. 경로는 기재되어 있지 않습니다."), ans("자동 축소. 경로: 설정 > 팩스 > 수신 설정 > 자동 축소."))
assert out is not None and dbg["kept"] == "second", dbg
assert usage["input_tokens"] == 110 and usage["output_tokens"] == 22, usage

# 2) 1차 답변 + 2차 거절 → 1차 유지
out, usage, dbg = run(ans("일부 답. 나머지는 확인할 수 없습니다."), ans("확인할 수 없습니다.", ab=True))
assert out is None and dbg["kept"] == "first_answered_second_abstained", dbg
assert usage["input_tokens"] == 110  # 실제로 쓴 토큰은 보고

# 3) 1차 거절 + 2차 답변 → 교체
out, _, dbg = run(ans("확인할 수 없습니다.", ab=True), ans("99장, 약 2.9분입니다."))
assert out is not None and dbg["kept"] == "second_answered", dbg

# 4) 기재 없음이 늘면 1차 유지
out, _, dbg = run(ans("A입니다. B는 기재되어 있지 않습니다."), ans("A는 확인할 수 없고 B도 나와 있지 않습니다."))
assert out is None and dbg["kept"] == "first", dbg

# 5) 새 청크 없음 → 재답변 안 함
out, _, dbg = run(ans("B는 기재되어 있지 않습니다."), ans("x"), new=[])
assert out is None and dbg["new_chunk_ids"] == [], dbg

# 6) 시간 예산 초과 → 호출 없이 건너뜀
out, usage, dbg = run(ans("B는 기재되어 있지 않습니다."), ans("x"), started=time.perf_counter() - 30)
assert out is None and dbg.get("skipped") == "time_budget" and usage["input_tokens"] == 0, dbg

# 7) 검색어 생성 실패 → 1차 유지
def boom(q, a):
    raise TimeoutError
gap_fill.followup_queries = boom
out, _, dbg = gap_fill.fill("질문", HITS, [], ans("B는 기재되어 있지 않습니다."), time.perf_counter())
assert out is None and dbg["error"] == "TimeoutError", dbg

# 8) 캐시 기본 끔 (FINAL 규정)
os.environ.pop("ANSWER_CACHE", None)
from src import cache  # noqa: E402
assert cache.enabled() is False

print("OK gap fill 8개")
