"""C / 평가 실행 — 같은 문항으로 버전끼리 비교.

python evaluation/run_eval.py --tag baseline_page_v1
CHROMA_INDEX_DIR=data/indexes/chroma_sample_v1 CHROMA_COLLECTION=brother_sample_vector_v1 \
  python evaluation/run_eval.py --tag sample_v1

자동으로 매기는 것: 근거 페이지 일치(정답 페이지가 evidence에 있는지), 거부 판정 일치, 시간, 토큰.
답변 내용의 정답 여부는 사람이 결과 파일을 보고 표시한다 (correct 칸).
결과: reports/eval_<tag>.jsonl (답변 원문 포함 → git에 올리지 않음)
"""
import argparse
import json
import logging
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
logging.disable(logging.CRITICAL)

from src.pipeline import answer_question  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", required=True)
    ap.add_argument("--questions", default="evaluation/dev_questions.jsonl")
    ap.add_argument("--mode", default="hybrid", choices=["vector", "hybrid"])
    args = ap.parse_args()

    qs = [json.loads(l) for l in open(ROOT / args.questions, encoding="utf-8") if l.strip()]
    out = ROOT / f"reports/eval_{args.tag}.jsonl"
    rows = []
    for q in qs:
        t = time.perf_counter()
        r = answer_question(q["question"], mode=args.mode)
        ms = int((time.perf_counter() - t) * 1000)
        pages = {(e["document_id"], e["pdf_page"]) for e in r["evidence"]}
        gold = {(q["source_document"], p) for p in q["source_pdf_pages"]}
        rows.append({
            "question_id": q["question_id"], "tag": args.tag, "latency_ms": ms,
            "abstained": r["abstained"], "abstain_ok": r["abstained"] == (not q["answerable"]),
            "evidence_hit": bool(pages & gold) if gold else None,
            "evidence": sorted(p for _, p in pages if p), "tokens": r["usage"]["total_tokens"],
            "answer": r["answer"], "gold_answer": q["gold_answer"], "correct": None,
        })
        x = rows[-1]
        print(f'{x["question_id"]:<4} {ms:>6}ms 거부={str(x["abstained"]):<5} 거부판정={"O" if x["abstain_ok"] else "X"} '
              f'근거={"-" if x["evidence_hit"] is None else ("O" if x["evidence_hit"] else "X")} 페이지={x["evidence"]}')
        print("      ", r["answer"][:120].replace("\n", " "))
    out.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
    hits = [r["evidence_hit"] for r in rows if r["evidence_hit"] is not None]
    print(f"\n[{args.tag}] 근거 페이지 일치 {sum(hits)}/{len(hits)} · 거부 판정 일치 {sum(r['abstain_ok'] for r in rows)}/{len(rows)} "
          f"· 평균 {sum(r['latency_ms'] for r in rows) // len(rows)}ms → {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
