"""Score fact slots, abstention, and page coverage without an external judge."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import re
import unicodedata

ROOT = Path(__file__).resolve().parents[1]


def rows(path):
    with path.open(encoding="utf-8-sig") as stream:
        return [json.loads(line) for line in stream if line.strip() and line.endswith("\n")]


def normalize(text):
    text = unicodedata.normalize("NFKC", text).casefold().replace("*","")
    return re.sub(r"(?<=\d),(?=\d{3}(?:\D|$))", "", text)


def tokens(text):
    matches = re.findall(r"(?<![a-z\d.])\d+(?:\.\d+)?", normalize(text))
    return {m.rstrip("0").rstrip(".") if "." in m else m for m in matches}


def includes(text, alternative):
    if re.fullmatch(r"\d+(?:\.\d+)?", alternative):
        return alternative in tokens(text)
    compact = lambda value: re.sub(r"[^\w]", "", normalize(value))
    phrase = compact(alternative)
    return phrase in compact(text) if phrase else normalize(alternative) in normalize(text)


def grade(case, row):
    r = row.get("response") or {}
    answer = r.get("answer", "")
    facts = case["facts"]
    missing = [alts for alts in facts if not any(includes(answer, alt) for alt in alts)]
    pages = {(e["document_id"],e["pdf_page"]) for e in r.get("evidence",[])}
    gold_pages = set(map(tuple,case["evidence"]))
    correct_flag = r.get("abstained") is case["unanswerable"]
    response_valid = bool(r and answer and row["latency_s"] <= 60 and "usage" in r)
    return dict(id=row["id"], run=row["run"], category=case["category"], answer=bool(response_valid and correct_flag and not missing),
                flag_ok=correct_flag, missing=missing, evidence=(gold_pages <= pages if gold_pages else None),
                pages=sorted(pages), latency_s=row["latency_s"], total_tokens=r.get("usage",{}).get("total_tokens",0))


def percent(n,d):
    return round(100*n/d,3) if d else None


def summarize(results):
    grouped = defaultdict(list)
    for v in results:grouped[v["id"]].append(v)
    latencies = sorted(x["latency_s"] for x in results)
    evidence = [x for x in results if x["evidence"] is not None]
    return dict(runs=len(results), answer=percent(sum(x["answer"] for x in results),len(results)),
                evidence=percent(sum(x["evidence"] for x in evidence),len(evidence)),
                both_ok=percent(sum(len(v)==2 and all(x["answer"] for x in v) for v in grouped.values()),len(grouped)),
                evidence_identical=sum(len(v)==2 and v[0]["pages"]==v[1]["pages"] for v in grouped.values()),
                p95=latencies[max(0,(95*len(latencies)+99)//100-1)] if latencies else None,
                max=max(latencies,default=None),tokens=sum(x["total_tokens"] for x in results))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory",type=Path)
    parser.add_argument("--details",action="store_true")
    parser.add_argument("--questions", type=Path, default=ROOT / "evaluation/expanded_mock.jsonl")
    args=parser.parse_args()
    cases={row["id"]:row for row in rows(args.questions)}
    for path in sorted(args.directory.glob("*.jsonl")):
        if path.name.endswith(".server.jsonl"):
            continue
        results=[grade(cases[r["id"]],r) for r in rows(path)]
        print(json.dumps({"profile":path.stem,**summarize(results)},ensure_ascii=False))
        if args.details:
            for r in results:
                if not r["answer"] or r["evidence"] is False:print(json.dumps(r,ensure_ascii=False))


if __name__=="__main__":
    main()
