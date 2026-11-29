"""C / 최종 근거 재현율: 답변 생성 없이 '최종 근거(LLM에 넣는 칸)에 정답 근거가 들어오나'만 잰다.

python evaluation/selection_eval.py --label api_6 --env RETRIEVAL_LOCAL_RERANK=0 RETRIEVAL_GENERAL_SLOTS=6 \
    --questions reports/day6/mockq_mk.jsonl reports/day6/mockq_up.jsonl

pipeline.answer_question 을 그대로 돌리되 generate 만 가로채서 근거 목록을 받는다 (리랭크 LLM 호출은 실제로 함).
'정답 근거 있음' 기준은 error_notebook.found() 와 같다 (정답 쪽 겹침 또는 필수 사실 전부).
결과: 화면 한 줄 + reports/day6/selection_<label>.jsonl
"""
import argparse
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", required=True)
    ap.add_argument("--env", nargs="*", default=[])
    ap.add_argument("--questions", nargs="+", required=True)
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()
    for kv in args.env:
        k, v = kv.split("=", 1)
        os.environ[k] = v

    from evaluation.error_notebook import found
    import src.pipeline as pipeline

    def fake_generate(question, hits, llm=None, limit=None):
        hits = list(hits)[: limit or 5]
        return {"answer": "", "evidence": [], "abstained": False,
                "retrieved_chunk_ids": [h["chunk_id"] for h in hits], "meta": {}}

    pipeline.generate = fake_generate
    C = {}
    for line in open(ROOT / "data/processed/chunks.jsonl", encoding="utf-8"):
        c = json.loads(line)
        C[c["chunk_id"]] = c
    qs = [json.loads(l) for f in args.questions for l in open(f, encoding="utf-8")]
    qs = [q for q in qs if q.get("answerable", True) is not False]

    def one(q):
        out = pipeline.answer_question(q["question"])
        chunks = [C[c] for c in out.get("retrieved_chunk_ids") or [] if c in C]
        ok, page, cov = found(q, chunks)
        return {"id": q["question_id"], "category": q.get("category"), "ok": ok, "page": page, "cov": cov,
                "n": len(chunks), "tokens": (out.get("usage") or {}).get("total_tokens", 0), "chunks": [c["chunk_id"] for c in chunks],
                "backend": (out.get("debug") or {}).get("rerank", {}).get("backend") if isinstance((out.get("debug") or {}).get("rerank"), dict) else None}

    with ThreadPoolExecutor(args.workers) as ex:
        rows = list(ex.map(one, qs))
    out = ROOT / f"reports/day6/selection_{args.label}.jsonl"
    with open(out, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    n = len(rows)
    ok = sum(r["ok"] for r in rows)
    cov = [r["cov"] for r in rows if r["cov"] is not None]
    print(f"{args.label:16} 최종근거 재현율 {100 * ok / n:5.1f}% ({ok}/{n}) · 필수사실 평균 {100 * sum(cov) / len(cov):5.1f}% "
          f"· 평균 칸 {sum(r['n'] for r in rows) / n:.1f} · 리랭크 토큰/문항 {sum(r['tokens'] for r in rows) / n:,.0f} · env {' '.join(args.env)}")


if __name__ == "__main__":
    main()
