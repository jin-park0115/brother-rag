"""Leaderboard across variants from reports/compare_<tag>_<variant>.jsonl.
Usage: python evaluation/variant_table.py <tag> <questions...>
Evidence(strict) = compare_runs 방식(evidence_parts마다 인용 1개 이상). Evidence(any) = 정답 쪽 하나라도 인용(공식 '문서·페이지 일치'에 가까운 관대한 판정)."""
import glob, json, sys, collections
tag, files = sys.argv[1], sys.argv[2:]
qs = {}
for f in files:
    for l in open(f, encoding="utf-8"):
        if l.strip():
            q = json.loads(l); qs[q["question_id"]] = q

def gold_pages(q):
    pages = {(q.get("source_document"), p) for p in q.get("source_pdf_pages") or []}
    pages |= {(a.get("document_id"), a.get("pdf_page")) for a in q.get("alt_evidence") or []}
    for part in q.get("evidence_parts") or []:
        pages |= {(part.get("document_id"), p) for p in part.get("pdf_pages") or []}
    return pages

out = []
for path in sorted(glob.glob(f"reports/compare_{tag}_*.jsonl")):
    name = path.split(f"compare_{tag}_")[1].rsplit(".", 1)[0]
    per = collections.defaultdict(list)
    for l in open(path, encoding="utf-8"):
        r = json.loads(l)
        if r["id"] in qs:
            per[r["id"]].append(r)
    if not per:
        continue
    la, le, lany, allr, fa, wa, full = [], [], [], [], 0, 0, 0
    for qid, rs in per.items():
        q = qs[qid]; allr += rs
        a = min(r["score"] for r in rs); la.append(a)
        full += a == 1
        if q["answerable"]:
            le.append(min(r["evidence"] for r in rs))
            lany.append(min(1.0 if {tuple(c) for c in r["cited"]} & gold_pages(q) else 0.0 for r in rs))
            wa += sum(r["abstained"] for r in rs)
        else:
            fa += sum(not r["abstained"] for r in rs)
    lat = sorted(r["sec"] for r in allr)
    A = 100 * sum(la) / len(la); E = 100 * sum(le) / max(1, len(le)); EA = 100 * sum(lany) / max(1, len(lany))
    out.append((A, name, len(per), E, EA, full, fa, wa, lat[len(lat)//2], lat[int(len(lat)*.95)-1], lat[-1], sum(x > 50 for x in lat),
                sum(r["tokens"] for r in allr) // len(allr)))
print(f"{'variant':26s} {'n':>4} {'Answer':>7} {'EvStrict':>8} {'EvAny':>6} {'full':>5} {'FalseAns':>8} {'WrongAbst':>9} {'P50':>5} {'P95':>5} {'max':>5} {'>50s':>4} {'tok':>6}")
for A, name, n, E, EA, full, fa, wa, p50, p95, mx, over, tok in sorted(out, reverse=True):
    print(f"{name:26s} {n:4d} {A:7.1f} {E:8.1f} {EA:6.1f} {full:5d} {fa:8d} {wa:9d} {p50:5.1f} {p95:5.1f} {mx:5.1f} {over:4d} {tok:6d}")
