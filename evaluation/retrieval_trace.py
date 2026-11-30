"""C / 검색 기록 예시: 공개 개발셋(evaluation/public_questions.jsonl)으로 후보·점수·순위·청크 ID와 재정렬 전후를 남긴다.

python evaluation/retrieval_trace.py   (CHROMA_INDEX_DIR / CHROMA_COLLECTION 은 서버와 같게)
→ reports/retrieval_trace_public.jsonl (원본) + reports/retrieval_trace_public.md (요약)

방식별 최종 근거는 pipeline.answer_question 을 그대로 돌리되 답변 생성만 가로채서 얻는다 (리랭크 호출은 실제로 함).
- hybrid : 리랭크 없이 Hybrid 순서 8 + 사양표 행 1 (FINAL 기본값)
- local  : BGE 로컬 리랭크 4 + 1 (9차)
- api    : gpt-6-luna 리랭크 4 + 1 (4~8차)
"""
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

MODES = {
    "hybrid": {"RETRIEVAL_RERANK_BACKEND": "hybrid", "RETRIEVAL_GENERAL_SLOTS": "8"},
    "local": {"RETRIEVAL_RERANK_BACKEND": "local", "RETRIEVAL_GENERAL_SLOTS": "4"},
    "api": {"RETRIEVAL_RERANK_BACKEND": "api", "RETRIEVAL_GENERAL_SLOTS": "4"},
}


def main():
    import src.pipeline as pipeline
    from src.retriever import retrieve

    pipeline.generate = lambda q, hits, llm=None, limit=None: {
        "answer": "", "evidence": [], "abstained": False,
        "retrieved_chunk_ids": [h["chunk_id"] for h in list(hits)[: limit or 5]], "meta": {}}
    qs = [json.loads(l) for l in open(ROOT / "evaluation/public_questions.jsonl", encoding="utf-8")]
    rows, md = [], ["# 검색 기록 예시 — 공개 개발셋 10문항", "",
                    "`evaluation/retrieval_trace.py` 출력. 후보 = Hybrid(BM25+Vector, RRF k=60) 상위 20. "
                    "정답 쪽 = 공개셋 `source_pdf_pages`. ✅ = 정답 쪽 청크가 들어 있음.", ""]
    for q in qs:
        gold = {(q["source_document"], p) for p in q.get("source_pdf_pages") or []}
        r = retrieve(q["question"], mode="hybrid", top_k=20)
        cands = [{"rank": i + 1, "chunk_id": c["chunk_id"], "doc": c.get("document_id"),
                  "page": c.get("source_pdf_page"), "score": round(float(c.get("score", 0)), 5),
                  "gold": (c.get("document_id"), c.get("source_pdf_page")) in gold}
                 for i, c in enumerate(r.get("candidates", []))]
        row = {"id": q["question_id"], "question": q["question"], "gold_pages": sorted(map(list, gold)),
               "target_models": r.get("target_models"), "candidates": cands, "final": {}}
        for mode, env in MODES.items():
            os.environ.update(env)
            out = pipeline.answer_question(q["question"])
            dbg = (out.get("debug") or {}).get("rerank") or {}
            row["final"][mode] = {"chunk_ids": out.get("retrieved_chunk_ids"),
                                  "before_top4": dbg.get("before_top4"), "backend": dbg.get("backend"),
                                  "fallback_reason": dbg.get("fallback_reason"),
                                  "rerank_tokens": (out.get("usage") or {}).get("total_tokens", 0)}
        rows.append(row)
        page_of = {c["chunk_id"]: c for c in cands}
        hit = lambda ids: "✅" if any((page_of.get(i) or {}).get("gold") or any(
            i.startswith(f"{d}#p{p}#") for d, p in gold) for i in ids or []) else "❌"
        md += [f"## {q['question_id']} · {q['question']}", "",
               f"정답 쪽: {', '.join(f'{d} p{p}' for d, p in sorted(gold))} · 대상 모델: {', '.join(r.get('target_models') or [])}", "",
               "| 순위 | 청크 ID | 쪽 | RRF 점수 | 정답 쪽 |", "|---|---|---|---|---|"]
        md += [f"| {c['rank']} | `{c['chunk_id']}` | {c['page']} | {c['score']} | {'✅' if c['gold'] else ''} |" for c in cands[:10]]
        md += ["", "| 방식 | 재정렬 전 상위 4 | 최종 근거 | 정답 포함 | 리랭크 토큰 |", "|---|---|---|---|---|"]
        for mode, f in row["final"].items():
            md.append(f"| {mode} | {', '.join(f'`{i}`' for i in (f['before_top4'] or []))} | "
                      f"{', '.join(f'`{i}`' for i in (f['chunk_ids'] or []))} | {hit(f['chunk_ids'])} | {f['rerank_tokens']} |")
        md.append("")
    with open(ROOT / "reports/retrieval_trace_public.jsonl", "w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    (ROOT / "reports/retrieval_trace_public.md").write_text("\n".join(md), encoding="utf-8")
    print(f"{len(rows)} questions → reports/retrieval_trace_public.md")


if __name__ == "__main__":
    main()
