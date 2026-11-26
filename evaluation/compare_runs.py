"""C / 5차 비교 실행 — 두 서버(기준판·후보)에 같은 문항을 각 N회 보내고 Portal 새 채점 방식으로 비교.

python evaluation/compare_runs.py --a http://localhost:8001 --b http://localhost:8002 --tag 5th \
    --questions evaluation/structure_day3_combined.jsonl evaluation/unanswerable_questions.jsonl

기준판 한 번 저장 → 후보마다 재사용 (B·C가 같은 기준 결과와 비교):
python evaluation/compare_runs.py --a http://localhost:8016 --tag d5_base --questions ...          # 기준판만
python evaluation/compare_runs.py --a-from reports/compare_d5_base.jsonl --b http://localhost:8017 --tag d5_b --questions ...

- 두 서버 모두 ANSWER_CACHE=0 으로 띄운다 (응답 usage.cache_hit 가 true면 경고).
- 문항별·실행별: 답변 판정(3회 다수결 자동 채점), 근거(인용 페이지 ∩ 정답 페이지), 거부, 상태, 지연, 토큰, cache_hit.
- 문항별 집계 (11/25 12:27 이후 규칙): 두 실행 중 낮은 결과로 Answer·Evidence, 둘 다 정답이면 재현성(근거 페이지 일치).
- 상태(error:*, timeout, retrieval_error)는 각 서버의 logs/agent_runs.jsonl 에서 request_id로 찾는다 (--log-a/--log-b).
결과: reports/compare_<tag>.jsonl (문항·실행별 원본) + 화면 요약. 답변 원문 포함 → git에 올리지 않음.
"""
import argparse
import json
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from evaluation.judge import VERDICT_SCORE, evidence_score, gold_pages, judge  # noqa: E402

FAIL = ("error:", "timeout", "retrieval_error")


def call(url, question, rid):
    body = json.dumps({"question": question, "request_id": rid}).encode()
    req = urllib.request.Request(url.rstrip("/") + "/agent/invoke", body, {"content-type": "application/json"})
    t = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            out = json.loads(r.read())
    except Exception as e:  # HTTP 실패도 실패로 집계
        out = {"answer": "", "evidence": [], "abstained": True, "usage": {}, "http_error": repr(e)}
    out["sec"] = round(time.perf_counter() - t, 1)
    return out


def statuses(log_path, rids):
    found = {}
    if log_path and Path(log_path).exists():
        for line in open(log_path, encoding="utf-8"):
            if any(r in line for r in rids):
                d = json.loads(line)
                found[d.get("request_id")] = d.get("status")
    return found


def grade(q, out, status):
    cited = {(e.get("document_id"), e.get("pdf_page")) for e in out.get("evidence") or []}
    failed = bool(out.get("http_error")) or any(str(status).startswith(f) for f in FAIL)
    row = {"status": status or ("http_error" if out.get("http_error") else "?"), "failed": failed,
           "abstained": out.get("abstained"), "sec": out["sec"], "cache_hit": (out.get("usage") or {}).get("cache_hit"),
           "tokens": (out.get("usage") or {}).get("total_tokens") or 0, "answer": out.get("answer"),
           "cited": sorted(map(list, cited), key=str), "chunks": out.get("retrieved_chunk_ids") or []}
    if q["answerable"]:
        if failed or out.get("abstained"):
            verdict, reason = "wrong", "실패" if failed else "부당 거절"
        else:
            verdict, reason = judge(q, out["answer"])
        row.update(verdict=verdict, reason=reason, evidence=evidence_score(q, cited),
                   wrong_abstain=bool(out.get("abstained")) and not failed)
    else:
        ok = bool(out.get("abstained")) and not failed
        row.update(verdict="correct" if ok else "wrong", reason="" if ok else "거절 안 함", evidence=None,
                   wrong_abstain=False)
    row["score"] = VERDICT_SCORE[row["verdict"]]
    return row


def run_side(name, url, log, qs, runs, workers, tag):
    jobs = [(q, k) for k in range(1, runs + 1) for q in qs]
    rid = lambda q, k: f"{tag}-{name}-{q['question_id']}-r{k}"  # noqa: E731
    with ThreadPoolExecutor(workers) as ex:
        outs = list(ex.map(lambda j: call(url, j[0]["question"], rid(*j)), jobs))
    st = statuses(log, {rid(*j) for j in jobs})
    with ThreadPoolExecutor(workers) as ex:   # 채점 (judge가 내부에서 3표 병렬)
        rows = list(ex.map(lambda jo: grade(jo[0][0], jo[1], st.get(rid(*jo[0]))), zip(jobs, outs)))
    per = {}
    for (q, k), r in zip(jobs, rows):
        per.setdefault(q["question_id"], {"q": q, "runs": {}})["runs"][k] = r
    return per


def load_side(path, qs, runs):
    """저장된 결과 파일의 A 실행을 문항별로 다시 묶는다. 문항·횟수가 이번 실행과 다르면 멈춘다 (B·C가 같은 기준과 비교하도록)."""
    per = {q["question_id"]: {"q": q, "runs": {}} for q in qs}
    for line in open(ROOT / path, encoding="utf-8"):
        r = json.loads(line)
        if r["side"] == "A" and r["id"] in per:
            per[r["id"]]["runs"][r["run"]] = r
    bad = [qid for qid, p in per.items() if len(p["runs"]) != runs]
    if bad:
        sys.exit(f"{path}에 {runs}회 결과가 없는 문항 {len(bad)}개: {', '.join(bad[:10])} — 같은 --questions·--runs로 저장한 파일인지 확인")
    return per


def summarize(per):
    n_ans = [p for p in per.values() if p["q"]["answerable"]]
    n_un = [p for p in per.values() if not p["q"]["answerable"]]
    low_a, low_e, both, repro, runs_all = [], [], 0, [], []
    for p in per.values():
        rs = list(p["runs"].values())
        runs_all += rs
        low_a.append(min(r["score"] for r in rs))
        if p["q"]["answerable"]:
            low_e.append(min(r["evidence"] for r in rs))
            if all(r["verdict"] == "correct" for r in rs):
                both += 1
                repro.append(len({json.dumps(r["cited"]) for r in rs}) == 1)
    lat = sorted(r["sec"] for r in runs_all)
    A = sum(low_a) / len(low_a)
    E = sum(low_e) / len(low_e) if low_e else 0
    return {
        "answerable": len(n_ans), "unanswerable": len(n_un),
        "both_correct": f"{both}/{len(n_ans)}",
        "Answer(low)": round(100 * A, 1), "Evidence(low)": round(100 * E, 1),
        "base(0.7A+0.3E)": round(100 * ((0.7 * A + 0.3 * E) if low_e else A), 1),   # 불가 문항만이면 Evidence 분모 없음
        "repro(근거 일치)": f"{sum(repro)}/{len(repro)}",
        "정상 거절": f"{sum(all(r['verdict'] == 'correct' for r in p['runs'].values()) for p in n_un)}/{len(n_un)}",
        "부당 거절(실행)": sum(r["wrong_abstain"] for r in runs_all),
        "실패(error/timeout)": sum(r["failed"] for r in runs_all),
        "60초 초과": sum(r["sec"] > 60 for r in runs_all),
        "cache_hit=true": sum(bool(r["cache_hit"]) for r in runs_all),
        "토큰 합계": sum(r["tokens"] for r in runs_all),
        "P95(초)": lat[max(0, int(len(lat) * 0.95) - 1)] if lat else None,
    }


def diff(pa, pb):
    """기준판 대비 후보: 퇴행(기준 2/2 정답 → 후보 0/2), 불안정(후보 1/2), 개선(기준 0/2 → 후보 2/2)."""
    out = {"퇴행": [], "불안정(후보)": [], "개선": [], "인용 페이지가 실행마다 다름(후보)": [],
           "최종 청크가 실행마다 다름(후보)": []}
    for qid in pa:
        ca = sum(r["verdict"] == "correct" for r in pa[qid]["runs"].values())
        cb = sum(r["verdict"] == "correct" for r in pb[qid]["runs"].values())
        n = len(pa[qid]["runs"])
        if ca == n and cb == 0:
            out["퇴행"].append(qid)
        if 0 < cb < n:
            out["불안정(후보)"].append(qid)
        if ca == 0 and cb == n:
            out["개선"].append(qid)
        rb = list(pb[qid]["runs"].values())
        if pb[qid]["q"]["answerable"] and len({json.dumps(r["cited"]) for r in rb}) > 1:
            out["인용 페이지가 실행마다 다름(후보)"].append(qid)
        if len({json.dumps(r["chunks"][:5]) for r in rb}) > 1:   # 오류표·메뉴 행 ↔ 본문 청크 중복 확인 (A 요청)
            out["최종 청크가 실행마다 다름(후보)"].append(qid)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--a", help="기준판 서버 URL")
    ap.add_argument("--a-from", help="저장해 둔 기준판 결과(reports/compare_<tag>.jsonl)의 A 실행을 재사용 — --a 대신")
    ap.add_argument("--b", help="후보 서버 URL (생략하면 기준판만 실행해 저장)")
    ap.add_argument("--questions", nargs="+", required=True)
    ap.add_argument("--tag", required=True)
    ap.add_argument("--runs", type=int, default=2)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--log-a", default=str(ROOT / "logs/agent_runs.jsonl"))
    ap.add_argument("--log-b", default=str(ROOT / "logs/agent_runs.jsonl"))
    ap.add_argument("--limit", type=int, default=0, help="시험용: 앞 N문항만")
    ap.add_argument("--watch", nargs="*", default=[], help="실행별 결과를 따로 출력할 문항 ID (예: ST10 ST13)")
    args = ap.parse_args()

    qs = [{**json.loads(l), "_src": f} for f in args.questions for l in open(ROOT / f, encoding="utf-8") if l.strip()]
    for q in qs:   # A의 answerability_cases 형식(case_id, expected_abstained)도 받기
        q.setdefault("question_id", q.get("case_id"))
        q.setdefault("answerable", not q.get("expected_abstained", False))
    qs = qs[: args.limit] if args.limit else qs
    if bool(args.a) == bool(args.a_from):
        ap.error("--a 또는 --a-from 중 하나만 주세요")
    calls = len(qs) * args.runs * ((not args.a_from) + bool(args.b))
    print(f"{len(qs)}문항 × {args.runs}회 = {calls}회 호출" + (f" (기준판은 {args.a_from} 재사용)" if args.a_from else ""), flush=True)
    t = time.time()
    pa = load_side(args.a_from, qs, args.runs) if args.a_from else None   # 후보 호출 전에 기준 파일부터 검사
    with ThreadPoolExecutor(2) as ex:   # 두 서버를 동시에 (11/26: 순서대로 돌리면 2배 걸림)
        fa = None if pa else ex.submit(run_side, "A", args.a, args.log_a, qs, args.runs, args.workers, args.tag)
        fb = ex.submit(run_side, "B", args.b, args.log_b, qs, args.runs, args.workers, args.tag) if args.b else None
        pa, pb = pa or fa.result(), fb and fb.result()
    sides = (("A", pa), ("B", pb)) if pb else (("A", pa),)
    out = ROOT / f"reports/compare_{args.tag}.jsonl"
    with open(out, "w", encoding="utf-8") as f:
        for side, per in sides:
            for qid, p in per.items():
                for k, r in p["runs"].items():
                    f.write(json.dumps({"side": side, "id": qid, "run": k, **r}, ensure_ascii=False) + "\n")
    groups = {"전체": None, **{f: f for f in args.questions}} if len(args.questions) > 1 else {"전체": None}
    for title, src in groups.items():   # 문항 파일별로 따로 집계 (STRUCTURE 불가 4 ↔ 기존 불가 23 분리)
        sub = (lambda per: {k: v for k, v in per.items() if src is None or v["q"]["_src"] == src})
        ss = [summarize(sub(per)) for _, per in sides]
        print(f"\n[{title}]\n{'지표':<18}{'A 기준판':>14}" + (f"{'B 후보':>14}" if pb else ""))
        for k in ss[0]:
            print(f"{k:<18}" + "".join(f"{str(s[k]):>14}" for s in ss))
    if pb:
        for k, v in diff(pa, pb).items():
            print(f"{k}: {', '.join(v) or '-'}")
    for qid in args.watch:   # 따로 볼 문항 (예: ST10 ST13): 실행별 판정·인용 페이지
        for side, per in sides:
            for k, r in (per.get(qid) or {"runs": {}})["runs"].items():
                print(f"{qid} {side} r{k}: {r['verdict']} · 인용 {r['cited']} · {r['reason'][:60]}")
    if any(summarize(per)["cache_hit=true"] for _, per in sides):
        print("⚠️ cache_hit=true 응답이 있음 → 서버를 ANSWER_CACHE=0 으로 다시 띄워야 함")
    print(f"\n{time.time() - t:.0f}초 · 결과 {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
