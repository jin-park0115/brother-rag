"""C / 공식 제출용 Team Agent API (Portal 공지 621, 규격 v1)

실행: uvicorn server:app --host 0.0.0.0 --port 8001
제출 주소는 0.0.0.0 이 아니라 교실 IP(http://10.2.x.x:8001) 또는 https 터널 주소.
"""
import asyncio
import json
import logging
import time

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool

from src.pipeline import answer_question, usage as base_usage

DOC_IDS = {"MAN-INKJET-CVT830", "MAN-LASER-CVL2508"}
TIME_BUDGET_S = 50  # Runner 제한 60초 - 네트워크/터널 여유
MAX_BYTES = 60_000  # 규격 64KB 이하
FALLBACK = "제공된 설명서에서 해당 정보를 찾을 수 없습니다."

log = logging.getLogger("agent")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
app = FastAPI()


@app.get("/health")
def health():
    return {"status": "ok"}


def _usage(u) -> dict:
    """규격 v2 usage: 공식 모델명 + 실제 API 토큰. total = input + output."""
    out = base_usage()  # 0 토큰 + 공식 모델명
    if isinstance(u, dict):
        for k in ("model", "embedding_model"):
            if isinstance(u.get(k), str) and u[k]:
                out[k] = u[k]
        for k in ("input_tokens", "output_tokens"):
            v = u.get(k)
            out[k] = v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else 0
    out["total_tokens"] = out["input_tokens"] + out["output_tokens"]
    return out


def sanitize(raw: dict) -> dict:
    """pipeline 결과를 규격 v2에 맞게 정리. 형식 오류 = 0점이라 여기서 다 막는다."""
    answer = str(raw.get("answer") or "").strip() or FALLBACK
    evidence = []
    for e in raw.get("evidence") or []:
        doc = e.get("document_id") if isinstance(e, dict) else None
        if doc not in DOC_IDS:
            continue
        page = e.get("pdf_page")
        evidence.append({
            "document_id": doc,
            "pdf_page": page if isinstance(page, int) and not isinstance(page, bool) else None,
            "title": e.get("title") if isinstance(e.get("title"), str) else None,
            "section": e.get("section") if isinstance(e.get("section"), str) else None,
            "url": None,
        })
    out = {
        "answer": answer,
        "evidence": evidence[:5],  # 앞 5개만 채점
        "abstained": bool(raw.get("abstained", False)),
        "retrieved_chunk_ids": [str(c) for c in (raw.get("retrieved_chunk_ids") or [])][:20],
        "usage": _usage(raw.get("usage")),
    }
    while len(json.dumps(out, ensure_ascii=False).encode()) > MAX_BYTES:
        out["answer"] = out["answer"][: len(out["answer"]) // 2]
    return out


@app.post("/agent/invoke")
async def invoke(request: Request):
    t0 = time.perf_counter()
    try:
        body = await request.json()
        question = str(body.get("question") or "")
        request_id = str(body.get("request_id") or "")
    except Exception:
        question, request_id = "", ""
    try:
        raw = await asyncio.wait_for(run_in_threadpool(answer_question, question), TIME_BUDGET_S)
        status = "ok"
    except Exception as e:  # 타임아웃·내부 오류여도 200 + 유효 JSON (500이면 재시도 1번 후 0점)
        raw = {"answer": FALLBACK, "evidence": [], "abstained": True}
        status = type(e).__name__
    out = sanitize(raw if isinstance(raw, dict) else {})
    log.info("request_id=%s status=%s latency_ms=%d abstained=%s",
             request_id, status, (time.perf_counter() - t0) * 1000, out["abstained"])
    return out
