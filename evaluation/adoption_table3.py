"""Three-way per-category table (low-of-2) + regression/fix counts vs the base variant.
Usage: python evaluation/adoption_table3.py <tag> <base> <v2> <v3>
regression = base full score in both runs, candidate below full in both runs.
fixed      = base below full in both runs, candidate full in both runs.
noise ref  = base questions whose two runs disagree (full vs not)."""
import collections, glob, json, sys
tag, *vs = sys.argv[1:]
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

P = {v: load(v) for v in vs}
order = ["BASELINE", "SCALE", "STRUCTURE", "REASONING", "MAXIMUM", "DAY100", "OFFICIAL240", "ALL340"]
def ids(cat, per):
    if cat == "ALL340": return list(per)
    if cat == "DAY100": return [i for i in per if cats[i][0] != "OFFICIAL240"]
    return [i for i in per if cats[i][0] == cat]
def sc(per, i, k): return per[i][k]["score"]
print("| 유형 | 문항 | " + " | ".join(f"{v} (1회/2회/낮은값)" for v in vs) + " |")
print("|---|---:|" + "---:|" * len(vs))
for cat in order:
    cells = []
    for v in vs:
        I = ids(cat, P[v]); n = len(I)
        s1 = 100 * sum(sc(P[v], i, 1) for i in I) / n; s2 = 100 * sum(sc(P[v], i, 2) for i in I) / n
        lo = 100 * sum(min(sc(P[v], i, 1), sc(P[v], i, 2)) for i in I) / n
        cells.append(f"{s1:.1f} / {s2:.1f} / **{lo:.1f}**")
    print(f"| {cat} | {len(ids(cat, P[vs[0]]))} | " + " | ".join(cells) + " |")
base = P[vs[0]]
full2 = lambda per, i: sc(per, i, 1) == 1 and sc(per, i, 2) == 1
bad2 = lambda per, i: sc(per, i, 1) < 1 and sc(per, i, 2) < 1
noise = [i for i in base if (sc(base, i, 1) == 1) != (sc(base, i, 2) == 1)]
print(f"\n기준선 흔들림({vs[0]} 1회·2회 결과가 다른 문항): {len(noise)}개")
for v in vs[1:]:
    reg = [i for i in base if full2(base, i) and bad2(P[v], i)]
    fix = [i for i in base if bad2(base, i) and full2(P[v], i)]
    fa = sum(1 for i in P[v] for k in (1, 2) if not cats[i][1]["answerable"] and not P[v][i][k]["abstained"])
    wa = sum(1 for i in P[v] for k in (1, 2) if cats[i][1]["answerable"] and P[v][i][k]["abstained"])
    print(f"{v}: 2회 연속 퇴행 {len(reg)}개 {reg} | 2회 연속 개선 {len(fix)}개 {fix} | False Answer {fa} | 부당 거부 {wa} (실행 수)")
fa = sum(1 for i in base for k in (1, 2) if not cats[i][1]["answerable"] and not base[i][k]["abstained"])
wa = sum(1 for i in base for k in (1, 2) if cats[i][1]["answerable"] and base[i][k]["abstained"])
print(f"{vs[0]}: False Answer {fa} | 부당 거부 {wa} (실행 수)")
