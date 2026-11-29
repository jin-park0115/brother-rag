"""Local rubric. Grade completed runs separately from evidence and abstention."""
import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from evaluation.judge import judge, gold_pages, evidence_score


def load_rubrics():
    rubrics = {}
    for file in (ROOT / "evaluation").glob("*.jsonl"):
        for i, line in enumerate(file.read_text(encoding="utf-8-sig").splitlines(), 1):
            if line.strip():
                rubrics[f"{file.stem}-{i}"] = json.loads(line)
    return rubrics


def grade(run, rubrics):
    q = rubrics[run["id"]]
    response = run.get("response") or {}
    abstain = response.get("abstained")
    expected = q.get("expected_abstained", not q.get("answerable", True))
    item = {"id": run["id"], "run": run["run"], "expected_abstained": expected,
            "flag_correct": abstain is expected, "latency_s": run["latency_s"]}
    cited = {(e["document_id"], e["pdf_page"]) for e in response.get("evidence", [])}
    if "evidence" in q:
        pages = set(map(tuple, q["evidence"]))
        item["evidence"] = int(pages <= cited) if pages else None
        item["exact_pages"] = pages == cited
    else:
        pages = gold_pages(q)
        item["evidence"] = evidence_score(q, cited) if pages and not expected else None
    gold = q.get("gold_answer") or q.get("gold")
    if not response:
        verdict, reason = "wrong", "HTTP request failed"
    elif abstain is not expected:
        verdict, reason = "wrong", "abstention mismatch"
    elif expected:
        verdict, reason = "correct", "expected abstention"
    elif not gold:
        verdict, reason = "ungraded", "no fact rubric"
    else:
        verdict, reason = judge({**q, "gold_answer": gold}, response["answer"])
    item.update(verdict=verdict, reason=reason)
    return item


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    rubrics = load_rubrics()
    rows = [json.loads(l) for l in args.runs.read_text(encoding="utf8").splitlines()]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x", encoding="utf8", buffering=1) as dest, ThreadPoolExecutor(args.workers) as pool:
        for result in pool.map(lambda row: grade(row, rubrics), rows):
            dest.write(json.dumps(result, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()

