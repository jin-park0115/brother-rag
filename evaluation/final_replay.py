"""Replay a JSONL question set twice through the local Team Agent API."""
import argparse
import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import Request, urlopen


def invoke(job, endpoint):
    qid, question, run = job
    request_id = f"{qid}-r{run}"
    payload = json.dumps({"request_id": request_id, "question": question}).encode()
    req = Request(endpoint + "/agent/invoke", data=payload, headers={"Content-Type": "application/json"})
    started = time.perf_counter()
    result = {"id": qid, "run": run, "question": question}
    try:
        with urlopen(req, timeout=60) as response:
            result["response"] = json.load(response)
    except Exception as exc:
        result["error"] = type(exc).__name__
    result["latency_s"] = round(time.perf_counter() - started, 3)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", nargs="+", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--endpoint", default="http://127.0.0.1:18743")
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    questions = []
    for path in args.files:
        for i, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
            if not line.strip():
                continue
            row = json.loads(line)
            question = row.get("question") or row.get("질문")
            if not question:
                raise ValueError(f"Missing question in {path.name} line {i}")
            questions.append((f"{path.stem}-{i}", question))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x", encoding="utf-8", buffering=1) as dest, ThreadPoolExecutor(args.workers) as pool:
        for run in (1, 2):
            jobs = [(qid, q, run) for qid, q in questions]
            for row in pool.map(lambda j: invoke(j, args.endpoint), jobs):
                dest.write(json.dumps(row, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()

