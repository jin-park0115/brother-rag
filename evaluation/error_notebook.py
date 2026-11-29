"""C / 오답노트: 채점 결과(compare_runs 출력) + 정답지 + 검색 후보를 문항별로 묶고, 어느 단계에서 틀렸는지 자동 분류한다.

python evaluation/error_notebook.py --compare reports/compare_d6_mock150.jsonl --side A \
    --questions reports/day6/mockq_mk.jsonl reports/day6/mockq_up.jsonl --tag mock150_9th

단계 분류 (문항별, 두 실행 중 낮은 쪽 기준)
- 정답 / 함정 정상 / 함정 실패
- 검색 실패   : Hybrid 후보 20개 안에 정답 쪽도 없고 필수 사실도 다 모이지 않음
- 선택 실패   : 후보 20개에는 있었는데 최종 근거(LLM에 넣은 칸)에서 빠짐 (리랭크·칸 수 문제)
- 답변 실패   : 최종 근거에 있었는데 답이 틀리거나 일부 빠짐 (프롬프트·판정 문제)
- 부당 거절-* : 답이 있는 문항을 거절. 뒤에 위 세 단계 중 어디서 막혔는지 붙임
'정답 쪽 있음' = 정답 쪽(gold_pages)과 청크 쪽(source_pdf_page·related_pdf_pages)이 겹침, 또는 필수 사실(required_facts)이 전부 글자로 들어 있음.
결과: reports/day6/error_notebook_<tag>.{md,jsonl} — 문항 원문 포함이라 git에 올리지 않는다.
"""
import argparse
import collections
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from evaluation.judge import gold_pages  # noqa: E402

POOL = 20


def norm(s):
    return re.sub(r"\s+", "", s or "")


def pages_of(c):
    out = {(c["document_id"], c.get("source_pdf_page"))}
    out |= {(c["document_id"], p) for p in c.get("related_pdf_pages") or [] if isinstance(p, int)}
    return out


def coverage(facts, chunks):
    if not facts:
        return None
    text = "".join(norm(c.get("content")) for c in chunks)
    return sum(norm(f) in text for f in facts) / len(facts)


def found(q, chunks):
    gp = gold_pages(q)
    page = bool(gp and any(pages_of(c) & gp for c in chunks))
    cov = coverage(q.get("required_facts") or [], chunks)
    return page or cov == 1.0, page, cov


def stage(q, low, pool_ok, final_ok, cov_pool, cov_final):
    if q.get("answerable") is False:
        return "함정 정상" if low["abstained"] else "함정 실패"
    if low["score"] >= 1:
        return "정답"
    if not pool_ok:
        where = "검색 실패"
    elif not final_ok or (cov_pool is not None and cov_final is not None and cov_final < cov_pool):
        where = "선택 실패"
    else:
        where = "답변 실패"
    return f"부당 거절-{where}" if low["abstained"] else where


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--compare", required=True)
    ap.add_argument("--side", default="A")
    ap.add_argument("--questions", nargs="+", required=True)
    ap.add_argument("--tag", required=True)
    args = ap.parse_args()

    Q = {}
    for f in args.questions:
        for line in open(f, encoding="utf-8"):
            q = json.loads(line)
            Q[q["question_id"]] = q
    C = {}
    for line in open(ROOT / "data/processed/chunks.jsonl", encoding="utf-8"):
        c = json.loads(line)
        C[c["chunk_id"]] = c
    runs = collections.defaultdict(list)
    for line in open(args.compare, encoding="utf-8"):
        r = json.loads(line)
        if r["side"] == args.side and r["id"] in Q:
            runs[r["id"]].append(r)

    from src.retriever import retrieve

    def pool_of(qid):
        r = retrieve(Q[qid]["question"], mode="hybrid", top_k=POOL)
        return qid, [C[c["chunk_id"]] for c in r.get("candidates", []) if c.get("chunk_id") in C]

    with ThreadPoolExecutor(4) as ex:
        pools = dict(ex.map(pool_of, list(runs)))

    rows = []
    for qid, rs in runs.items():
        q = Q[qid]
        low = min(rs, key=lambda r: (r["score"], not r["abstained"]))
        final = [C[c] for c in low.get("chunks") or [] if c in C]
        pool_ok, pool_page, cov_pool = found(q, pools[qid])
        final_ok, final_page, cov_final = found(q, final)
        rows.append({
            "id": qid, "category": q.get("category"), "answerable": q.get("answerable", True),
            "stage": stage(q, low, pool_ok, final_ok, cov_pool, cov_final),
            "scores": [r["score"] for r in sorted(rs, key=lambda r: r["run"])],
            "verdict": low.get("verdict"), "reason": low.get("reason"), "abstained": low["abstained"],
            "pool_page": pool_page, "final_page": final_page, "cov_pool": cov_pool, "cov_final": cov_final,
            "tokens": low.get("tokens"), "question": q["question"], "gold_answer": q.get("gold_answer"),
            "required_facts": q.get("required_facts"), "gold_pages": sorted(map(list, gold_pages(q))),
            "answer": low.get("answer"),
        })
    rows.sort(key=lambda r: r["id"])

    out = ROOT / f"reports/day6/error_notebook_{args.tag}"
    with open(out.with_suffix(".jsonl"), "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    ans = [r for r in rows if r["answerable"]]
    n = len(ans)
    pct = lambda k: f"{100 * k / n:.1f}%" if n else "-"
    count = collections.Counter(r["stage"] for r in rows)
    fmt = lambda v: "-" if v is None else f"{v:.2f}"
    md = [f"# 오답노트 — {args.tag}", "",
          f"채점 결과 `{args.compare}` ({args.side}측) · 정답지 {', '.join(args.questions)} · 후보 = Hybrid {POOL}개 (답변 생성 없이 다시 검색)", "",
          "## 객관 지표 (답이 있는 문항 기준)", "",
          "| 지표 | 값 |", "|---|---|",
          f"| 문항 | {len(rows)} (답 있음 {n}, 함정 {len(rows) - n}) |",
          f"| 정답 (2회 모두 1점) | {sum(r['stage'] == '정답' for r in ans)} ({pct(sum(r['stage'] == '정답' for r in ans))}) |",
          f"| Answer (낮은 쪽 평균) | {100 * sum(min(r['scores']) for r in ans) / n:.1f} |" if n else "",
          f"| 검색 재현율: 후보 {POOL}개에 정답 근거 | {pct(sum(r['cov_pool'] == 1.0 or r['pool_page'] for r in ans))} |",
          f"| 최종 근거에 정답 근거 | {pct(sum(r['cov_final'] == 1.0 or r['final_page'] for r in ans))} |",
          f"| 함정 정상 거절 | {count['함정 정상']}/{len(rows) - n} |", "",
          "## 단계별 실패", "", "| 단계 | 문항 수 |", "|---|---|"]
    md += [f"| {k} | {v} |" for k, v in count.most_common()]
    md += ["", "## 유형별", "", "| 유형 | 문항 | 정답 | 검색 실패 | 선택 실패 | 답변 실패 | 부당 거절 |", "|---|---|---|---|---|---|---|"]
    for cat in sorted({r["category"] for r in ans}, key=str):
        rs = [r for r in ans if r["category"] == cat]
        c = collections.Counter(r["stage"] for r in rs)
        md.append(f"| {cat} | {len(rs)} | {c['정답']} | {c['검색 실패']} | {c['선택 실패']} | {c['답변 실패']} | "
                  f"{sum(v for k, v in c.items() if k.startswith('부당'))} |")
    md += ["", "## 문항 표", "", "| 문항 | 유형 | 단계 | 점수(1·2회) | 후보 사실 | 최종 사실 | 후보 정답쪽 | 최종 정답쪽 |",
           "|---|---|---|---|---|---|---|---|"]
    for r in rows:
        md.append(f"| {r['id']} | {r['category']} | {r['stage']} | {' / '.join(map(str, r['scores']))} | {fmt(r['cov_pool'])} | "
                  f"{fmt(r['cov_final'])} | {'O' if r['pool_page'] else 'X'} | {'O' if r['final_page'] else 'X'} |")
    md += ["", "## 오답 상세 (정답·함정 정상 제외)", ""]
    for r in rows:
        if r["stage"] in ("정답", "함정 정상"):
            continue
        md += [f"### {r['id']} · {r['stage']} · {r['category']}", "",
               f"- **질문**: {r['question']}", f"- **정답지**: {r['gold_answer']}",
               f"- **필수 사실**: {', '.join(r['required_facts'] or [])} · **정답 쪽**: {r['gold_pages']}",
               f"- **우리 답**: {(r['answer'] or '').replace(chr(10), ' ')}",
               f"- **채점**: {r['verdict']} — {r['reason']}", ""]
    out.with_suffix(".md").write_text("\n".join(md), encoding="utf-8")
    print("\n".join(md[:40]))
    print(f"\n→ {out}.md / .jsonl")


if __name__ == "__main__":
    main()
