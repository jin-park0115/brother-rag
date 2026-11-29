"""generate 인용 매핑 검사 (LLM 호출 없음). 실행: python tests/test_generate.py
실제 LLM으로 보려면: python tests/test_generate.py ollama  (또는 openai)
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.generate import _parse, generate, to_response

HITS = [  # 가짜 검색 결과 (B의 retrieve() 형식). 내용은 노션 Q06 근거 요약
    {"chunk_id": "MAN-LASER-CVL2508#p625#01", "document_id": "MAN-LASER-CVL2508", "source_pdf_page": 625,
     "applicable_models": ["MFC-L2805DW", "MFC-L2885DW"], "title": "팩스 사양",
     "content": "양면 인쇄 수신: 지원 모델 MFC-L2805DW, MFC-L2885DW"},
    {"chunk_id": "MAN-LASER-CVL2508#p625#02", "document_id": "MAN-LASER-CVL2508", "source_pdf_page": 625,
     "applicable_models": ["MFC-L2885DW"], "title": "팩스 사양",
     "content": "ADF 자동 양면 팩스 송신: 지원 모델 MFC-L2885DW"},
]

# 1) 인용 번호 → 실제 페이지, 범위 밖 번호 무시, 같은 페이지는 한 번만
r = to_response({"answer": "a", "citations": [2, 2, 9, "1"], "abstained": False}, HITS)
assert r["evidence"] == [{"document_id": "MAN-LASER-CVL2508", "pdf_page": 625, "title": "팩스 사양", "section": None, "url": None}]
assert r["retrieved_chunk_ids"] == ["MAN-LASER-CVL2508#p625#01", "MAN-LASER-CVL2508#p625#02"]
# 1-1) (#27 리뷰) 문자열 번호 "2", "[1]"도 인정
P = [{**HITS[0], "source_pdf_page": 61, "chunk_id": "a"}, {**HITS[1], "source_pdf_page": 459, "chunk_id": "b"}]
assert [e["pdf_page"] for e in to_response({"answer": "a", "citations": ["2", "[1]"]}, P)["evidence"]] == [459, 61]
# Uncited claims must not inherit the first search result as evidence.
uncited = to_response({"answer": "a", "citations": []}, P)
assert uncited["abstained"] and not uncited["evidence"]
# 1-3) "false" 문자열은 거부가 아님
assert to_response({"answer": "a", "citations": [1], "abstained": "false"}, P)["abstained"] is False
# 1-4) (#27 리뷰) 인용한 청크의 각주 페이지(related_pdf_pages)는 직접 인용 뒤에 붙임
F = [{**P[1], "related_pdf_pages": [460, 61]}, P[0]]
assert [e["pdf_page"] for e in to_response({"answer": "a", "citations": [1, 2]}, F)["evidence"]] == [459, 61, 460]
# 2) 거부면 evidence 비움, 빈 답은 거부로
assert to_response({"answer": "x", "citations": [1], "abstained": True}, HITS)["evidence"] == []
assert to_response({"answer": "", "citations": [1]}, HITS)["abstained"] is True
# 2-1) (11/24 공지) 첫 문장이 '없음'인데 false 로 온 답은 거부로, 부분 답변·미지원 답은 그대로
assert to_response({"answer": "설명서에는 X의 분당 인쇄 속도가 기재되어 있지 않습니다. 웹사이트를 참조하세요.", "citations": [1], "abstained": False}, HITS)["abstained"] is True
assert to_response({"answer": "제공된 근거에는 대기 상태 첫 장 출력 시간이 나와 있지 않습니다. 대기 전력은 2.5W입니다.", "citations": [1]}, HITS)["evidence"] == []
assert to_response({"answer": "네. 자동 양면 팩스 송신을 지원합니다. 다만 최대 매수는 기재되어 있지 않아 확인할 수 없습니다.", "citations": [1]}, HITS)["abstained"] is False
assert to_response({"answer": "MFC-L2805DW는 자동 양면 스캔을 지원하지 않습니다(적용 모델 목록에서 확인할 수 없음).", "citations": [1]}, HITS)["abstained"] is False
# 2-2) (#41 A 리뷰) 오류 해결 답의 '찾을 수 없는 경우'는 거부가 아님
assert to_response({"answer": "기기를 찾을 수 없는 경우 먼저 무선 LAN 설정을 확인하세요. 그다음 제품을 다시 켭니다.", "citations": [1]}, HITS)["abstained"] is False
# 3) qwen3 <think> 제거 + 앞뒤 잡음 속 JSON 파싱
assert _parse('<think>음..</think>\n결과: {"answer": "b", "citations": [1]}')["answer"] == "b"
# 4) 근거 없으면 LLM 안 부르고 거부
assert generate("가격은?", [])["abstained"] is True
print("OK")

if __name__ == "__main__" and sys.argv[1:] and sys.argv[1] in ("openai", "ollama"):
    q = "MFC-L2805DW는 ADF 자동 양면 팩스 송신이 되나요?"
    print(json.dumps(generate(q, HITS, llm=sys.argv[1]), ensure_ascii=False, indent=2))

# 5) 캐시 키: 질문 공백·대소문자는 무시, 검색 결과·프롬프트가 바뀌면 다른 키
from src import cache
k = cache.key("MFC-L2805DW 전력?", ["a", "b"], "gpt-6-luna", "P", [5])
assert k == cache.key("  mfc-l2805dw   전력? ", ["a", "b"], "gpt-6-luna", "P", [5])
assert k != cache.key("MFC-L2805DW 전력?", ["b", "a"], "gpt-6-luna", "P", [5])
assert k != cache.key("MFC-L2805DW 전력?", ["a", "b"], "gpt-6-luna", "P2", [5])
print("cache OK")

# 6) 두 모델 검색에서 같은 청크는 한 번만 (근거 5칸 낭비 방지)
from src.pipeline import interleave
c = [{"chunk_id": "a", "target_model": "X"}, {"chunk_id": "b", "target_model": "X"},
     {"chunk_id": "a", "target_model": "Y"}, {"chunk_id": "c", "target_model": "Y"}]
assert [x["chunk_id"] for x in interleave(c)] == ["a", "b", "c"]
print("interleave OK")
