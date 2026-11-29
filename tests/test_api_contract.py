"""공식 규격 v1 형식 검사. 실행: python tests/test_api_contract.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient

import server
import tempfile

server.LOG_PATH = Path(tempfile.mkdtemp()) / "runs.jsonl"  # 실제 로그 오염 방지

c = TestClient(server.app)


def check(r):
    assert r.status_code == 200, r.status_code
    d = r.json()
    assert isinstance(d["answer"], str) and d["answer"]
    assert isinstance(d["evidence"], list) and len(d["evidence"]) <= 5
    for e in d["evidence"]:
        assert isinstance(e["document_id"], str)
        assert e["pdf_page"] is None or type(e["pdf_page"]) is int
    assert len(r.content) <= 64 * 1024
    u = d["usage"]  # 규격 v2 (11/24부터 필수)
    assert u["model"] == "gpt-6-luna" and u["embedding_model"] == "text-embedding-3-small"
    assert all(type(u[k]) is int and u[k] >= 0 for k in ("input_tokens", "output_tokens", "total_tokens"))
    assert u["total_tokens"] == u["input_tokens"] + u["output_tokens"]
    return d


assert c.get("/health").json() == {"status": "ok"}
server.answer_question = lambda q: {"answer": "a", "evidence": [], "usage": {"model": "gpt-6-luna", "input_tokens": 10, "output_tokens": 3}}
assert check(c.post("/agent/invoke", json={"question": "MFC-L2805DW의 피크 소비 전력은?", "request_id": "r-1", "qid": 9}))["usage"]["total_tokens"] == 13
server.answer_question = lambda q: {"answer": "a", "evidence": [], "usage": {"model": "gpt-6-luna", "input_tokens": 0, "output_tokens": 0, "cache_hit": True}}
assert check(c.post("/agent/invoke", json={"question": "x"}))["usage"]["cache_hit"] is True
check(c.post("/agent/invoke", content=b"not json"))  # 깨진 요청도 200

# pipeline 이 이상한 값을 줘도 규격으로 정리되는지
server.answer_question = lambda q: {"answer": "확인된 값", "evidence": [
    {"document_id": "MAN-LASER-CVL2508", "pdf_page": "622"},
    {"document_id": "brother_laser", "pdf_page": 1},
] + [{"document_id": "MAN-INKJET-CVT830", "pdf_page": i} for i in range(10)], "retrieved_chunk_ids": list(range(30))}
d = check(c.post("/agent/invoke", json={"question": "x"}))
assert d["evidence"][0]["pdf_page"] == 622 and len(d["retrieved_chunk_ids"]) == 20  # "622" → 622 (#26 리뷰)

def boom(q): raise RuntimeError("llm down")
server.answer_question = boom
assert check(c.post("/agent/invoke", json={"question": "x"}))["abstained"] is True

print("OK")
