"""Per-category adoption table for two variants (run1 / run2 / lower-of-two).
Usage: python evaluation/adoption_table.py <tag> <variantA> <variantB>"""
import collections, glob, json, sys
tag, A, B = sys.argv[1:4]
cats = {}
for f in glob.glob("evaluation/day_mock/*.jsonl"):
    for l in open(f, encoding="utf-8"):
        q = json.loads(l); cats[q["question_id"]] = (q["category"], q)
for l in open("evaluation/gold_official_240.jsonl", encoding="utf-8"):
    q = json.loads(l); cats[q["question_id"]] = ("OFFICIAL240", q)

def load(v):
    per = collections.defaultdict(dict)
    for l in open(f"reports/compare_{tag}_{v}.jsonl", encoding="utf-8"):
        r = json.loads(l); per[r["id"]][r["run"]] = r
    return per

def stats(per, cat):
    ids = [i for i in per if cats[i][0] == cat] if cat != "DAY100" else [i for i in per if cats[i][0] != "OFFICIAL240"]
    s1 = sum(per[i][1]["score"] for i in ids); s2 = sum(per[i][2]["score"] for i in ids)
    lo = sum(min(per[i][1]["score"], per[i][2]["score"]) for i in ids)
    fa = sum(1 for i in ids for k in (1, 2) if not cats[i][1]["answerable"] and not per[i][k]["abstained"])
    wa = sum(1 for i in ids for k in (1, 2) if cats[i][1]["answerable"] and per[i][k]["abstained"])
    n = len(ids)
    return n, 100 * s1 / n, 100 * s2 / n, 100 * lo / n, fa, wa

pa, pb = load(A), load(B)
print(f"| 유형 | 문항 | 현재 1회 | 현재 2회 | 현재 낮은값 | ①+② 1회 | ①+② 2회 | ①+② 낮은값 | 차이(낮은값) | 판정 |")
print("|---|---:|---:|---:|---:|---:|---:|---:|---:|---|")
rows = []
for cat in ["BASELINE", "SCALE", "STRUCTURE", "REASONING", "MAXIMUM", "DAY100", "OFFICIAL240"]:
    a, b = stats(pa, cat), stats(pb, cat)
    d = b[3] - a[3]
    both_drop = b[1] < a[1] and b[2] < a[2]
    both_up = b[1] > a[1] and b[2] > a[2]
    verdict = "2회 모두 하락" if both_drop else ("2회 모두 상승" if both_up else "흔들림 범위")
    print(f"| {cat} | {a[0]} | {a[1]:.1f} | {a[2]:.1f} | {a[3]:.1f} | {b[1]:.1f} | {b[2]:.1f} | {b[3]:.1f} | {d:+.1f} | {verdict} |")
print()
for name, p in ((A, pa), (B, pb)):
    _, _, _, _, fa, wa = stats(p, "DAY100"); _, _, _, _, fa2, wa2 = stats(p, "OFFICIAL240")
    print(f"{name}: False Answer {fa + fa2} / 부당 거부 {wa + wa2} (실행 수, Day100+공식240 2회 합계)")
