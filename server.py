"""C / 공식 제출용 Team Agent API (Portal 공지 621, 규격 v2)

실행: uvicorn server:app --host 0.0.0.0 --port 8001
제출 주소는 0.0.0.0 이 아니라 교실 IP(http://10.2.x.x:8001) 또는 https 터널 주소.
"""
import asyncio
import json
import logging
import os
import subprocess
import time
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool

from src.generate import NOT_FOUND as FALLBACK
from src.pipeline import answer_question, usage as base_usage

PDF_PAGES = {"MAN-INKJET-CVT830": 466, "MAN-LASER-CVL2508": 633,
             "QSG-INKJET-CVT830": 7, "QSG-LASER-CVL2480": 2,
             "BRO-INKJET-T830": 8, "BRO-LASER-L2805": 6}
TIME_BUDGET_S = 50  # Runner 제한 60초 - 네트워크/터널 여유
MAX_BYTES = 60_000  # 규격 64KB 이하

ROOT = Path(__file__).resolve().parent
LOG_PATH = ROOT / "logs/agent_runs.jsonl"  # git에 안 올림
RUN_ID = time.strftime("run-%Y%m%d-%H%M%S")  # 서버를 띄울 때마다 새 run
try:  # 공식 제출 SHA와 실제 실행 코드가 같은지 로그로 확인
    COMMIT = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
except OSError:
    COMMIT = ""

log = logging.getLogger("agent")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
app = FastAPI()

@app.on_event("startup")
async def _prewarm_table_rows_at_startup():
    """Preload table-row vectors only when table slots are enabled."""
    from src.pipeline import table_slots
    if table_slots() not in ("1", "2"):
        return
    try:
        from src.table_row_slots import prewarm_table_rows
        await run_in_threadpool(prewarm_table_rows)
        log.info("table_row_prewarm=ok")
    except Exception:
        log.exception("table_row_prewarm=failed; Hybrid fallback available")



@app.on_event("startup")
async def _prewarm_supplemental_index():
    if os.getenv("RETRIEVAL_SUPPLEMENT") not in {"heading", "neighbor", "combined", "procedure"}:
        return
    try:
        from src.expanded_retrieval import index
        await run_in_threadpool(index)
        log.info("supplemental_index=ready")
    except (OSError, ValueError, KeyError):
        log.exception("supplemental_index=failed")


@app.on_event("startup")
def warm_up():
    """첫 요청 지연 제거: BM25 색인(Kiwi 토큰화)·Chroma·임베딩 클라이언트를 서버 시작 때 미리 준비 (첫 응답 9~11초)."""
    try:
        from src.hybrid_search import hybrid_search
        hybrid_search("프린터 사양", top_k=1)
        log.info("warm-up done")
    except Exception as exc:  # 준비 실패해도 서버는 뜬다 (첫 요청 때 다시 준비됨)
        log.warning("warm-up failed: %s", type(exc).__name__)


@app.get("/health")
def health():
    return {"status": "ok"}


def _usage(u) -> dict:
    """규격 v2 usage: 공식 모델명 + 실제 API 토큰. total = input + output."""
    out = base_usage()  # 0 토큰 + 공식 모델명
    if isinstance(u, dict):
        for k in ("model", "embedding_model"):
            if isinstance(u.get(k), str) and 0 < len(u[k]) <= 128:
                out[k] = u[k]
        for k in ("input_tokens", "output_tokens"):
            v = u.get(k)
            out[k] = v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else 0
        out["cache_hit"] = u.get("cache_hit") is True
    out["total_tokens"] = out["input_tokens"] + out["output_tokens"]
    return out


def sanitize(raw: dict) -> dict:
    """pipeline 결과를 규격 v2에 맞게 정리. 형식 오류 = 0점이라 여기서 다 막는다."""
    answer = str(raw.get("answer") or "").strip()
    abstained = not answer or raw.get("abstained") in (True, "true", "True")
    answer = answer or FALLBACK
    evidence = []
    seen = set()
    for e in raw.get("evidence") or []:
        doc = e.get("document_id") if isinstance(e, dict) else None
        if not isinstance(doc, str) or doc not in PDF_PAGES:
            continue
        page = e.get("pdf_page")
        if isinstance(page, str) and len(page.strip()) <= 4 and page.strip().isdecimal():  # "622" → 622 (#26 리뷰: 문자열이면 페이지 점수를 잃음)
            page = int(page.strip())
        if type(page) is not int or not 1 <= page <= PDF_PAGES[doc] or (doc, page) in seen:
            continue
        seen.add((doc, page))
        evidence.append({
            "document_id": doc,
            "pdf_page": page,
            "title": e.get("title") if isinstance(e.get("title"), str) else None,
            "section": e.get("section") if isinstance(e.get("section"), str) else None,
            "url": None,
        })
    out = {
        "answer": answer,
        "evidence": [] if abstained else evidence[:5],  # 앞 5개만 채점
        "abstained": abstained,
        "retrieved_chunk_ids": [str(c) for c in (raw.get("retrieved_chunk_ids") or [])][:20],
        "usage": _usage(raw.get("usage")),
    }
    def oversized():
        return len(json.dumps(out, ensure_ascii=False).encode()) > MAX_BYTES

    if oversized():
        for item in out["evidence"]:
            item.update(title=None, section=None)
        out["retrieved_chunk_ids"] = [cid[:256] for cid in out["retrieved_chunk_ids"]]
    while oversized() and len(out["answer"]) > 1:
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
    latency = int((time.perf_counter() - t0) * 1000)
    if status == "ok":
        status = raw.get("status") or ("abstained" if out["abstained"] else "answered")
    elif status == "TimeoutError":
        status = "timeout"
    else:
        status = f"error:{status}"
    log.info("request_id=%s status=%s latency_ms=%d abstained=%s", request_id, status, latency, out["abstained"])
    write_run_log({
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "run_id": RUN_ID, "commit": COMMIT,
        "request_id": request_id, "question": question, "status": status, "latency_ms": latency,
        "abstained": out["abstained"], "answer": out["answer"],
        "evidence": [[e["document_id"], e["pdf_page"]] for e in out["evidence"]],
        "usage": out["usage"], "debug": raw.get("debug"),  # 검색 상태·대상 모델·후보(chunk_id, 페이지, 점수)
    })
    return out


def write_run_log(row):
    """질문별 실행 기록 (Day 1: question_id·run_id·status·지연시간). Runner는 문항 번호를 안 보내서 request_id로 남긴다."""
    try:
        LOG_PATH.parent.mkdir(exist_ok=True)
        with LOG_PATH.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError:
        pass  # 기록 실패가 응답을 막으면 안 됨
