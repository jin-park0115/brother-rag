"""Run one fixed configuration against one split, keeping references local."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import logging
import os
from pathlib import Path
import re
import sys
import time

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
PROFILES = {
    "01_baseline": {},
    "02_wide_hybrid": {"RETRIEVAL_GENERAL_SLOTS": "16"},
    "03_api_rerank": {"RETRIEVAL_RERANK_BACKEND": "api", "RETRIEVAL_RERANK_POOL_SIZE": "40"},
    "04_review": {"ANSWER_VERIFY": "1"},
    "05_decompose": {"RETRIEVAL_REWRITE": "1"},
    "06_heading": {"RETRIEVAL_SUPPLEMENT": "heading"},
    "07_neighbors": {"RETRIEVAL_SUPPLEMENT": "neighbor"},
    "08_checklist": {"ANSWER_STRATEGY": "checklist"},
    "09_consensus": {"ANSWER_STRATEGY": "ensemble"},
    "10_combined": {"RETRIEVAL_SUPPLEMENT": "combined", "RETRIEVAL_GENERAL_SLOTS": "13",
                    "ANSWER_STRATEGY": "ensemble"},
    "11_procedure_anchor": {"RETRIEVAL_SUPPLEMENT": "procedure", "RETRIEVAL_GENERAL_SLOTS": "13",
                            "ANSWER_STRATEGY": "ensemble"},
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", choices=PROFILES)
    parser.add_argument("out", type=Path)
    parser.add_argument("--split", choices=["dev", "holdout"], default="dev")
    parser.add_argument("--env-file", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=7)
    parser.add_argument("--official-md", type=Path, help="Replay attached question lines without including archived answers or rubric")
    parser.add_argument("--questions", type=Path, default=ROOT / "evaluation/expanded_mock.jsonl")
    args = parser.parse_args()
    load_dotenv(args.env_file)
    if not os.getenv("OPENAI_API_KEY"):
        raise RuntimeError("No configured model credentials")
    for name in {k for settings in PROFILES.values() for k in settings}:
        os.environ.pop(name, None)
    os.environ.update(PROFILES[args.profile])
    sys.path.insert(0, str(ROOT))
    os.chdir(ROOT)
    logging.getLogger("httpx").setLevel(logging.WARNING)

    from fastapi.testclient import TestClient
    import server
    if args.official_md:
        markdown = args.official_md.read_text(encoding="utf-8-sig")
        questions = re.findall(r"^\*\*Q\d+\.\*\*\s*(.+)$", markdown, re.MULTILINE)
        if not questions:
            raise ValueError("No question headings found in the attached Markdown")
        cases = [{"id":f"MD-{i:03}", "question":q} for i,q in enumerate(questions,1)]
    else:
        cases = [json.loads(line) for line in args.questions.read_text(encoding="utf8").splitlines()]
        cases = [q for q in cases if q["split"] == args.split]

    def invoke(task):
        case, run = task
        start = time.perf_counter()
        row = {"id":case["id"], "run":run}
        try:
            response = client.post("/agent/invoke", json={"question":case["question"],
                        "request_id":f'{args.profile}-{case["id"]}-r{run}'})
            response.raise_for_status()
            row["response"] = response.json()
        except Exception as exc:
            row["error"] = type(exc).__name__
        row["latency_s"] = round(time.perf_counter()-start,3)
        return row

    dest = args.out.resolve()
    dest.parent.mkdir(parents=True, exist_ok=True)
    previous = [json.loads(line) for line in dest.read_text(encoding="utf8").splitlines()] if dest.exists() else []
    completed = {(r["id"],r["run"]) for r in previous}
    server.LOG_PATH = dest.with_suffix(".server.jsonl")
    remaining = sum((q["id"],j) not in completed for q in cases for j in (1,2))
    if not remaining:
        return
    with TestClient(server.app) as client, ThreadPoolExecutor(args.workers) as pool, dest.open("a", encoding="utf8", buffering=1) as log:
        for run in (1,2):
            jobs = ((case,run) for case in cases if (case["id"],run) not in completed)
            for row in pool.map(invoke, jobs):
                log.write(json.dumps(row,ensure_ascii=False)+"\n")


if __name__ == "__main__":
    main()
