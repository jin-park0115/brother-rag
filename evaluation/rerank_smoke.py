"""Compare local OFF/ON answers through the real /agent/invoke route."""

import argparse
import json
import os
import uuid
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--questions", nargs="+", type=Path, help="Local test JSONL files")
    args = parser.parse_args()
    cases = [{"question_id": "qsg-09-mfc",
              "question": "MFC-T930DW 빠른 설정 가이드 9단계에서 무엇을 설정하나요?"}]
    if args.questions:
        cases = [
            json.loads(line)
            for path in args.questions
            for line in path.read_text(encoding="utf-8-sig").splitlines()
            if line.strip()
        ]
        if not cases:
            parser.error("No questions found")

    from server import app
    import server

    logs = []
    with patch.dict(os.environ, {"ANSWER_CACHE": "0", "RETRIEVAL_TABLE_SLOTS": "1"}):
        with patch.object(server, "write_run_log", logs.append), TestClient(app) as client:
            for case in cases:
                for enabled in ("0", "1"):
                    os.environ["RETRIEVAL_RERANK"] = enabled
                    response = client.post("/agent/invoke", json={
                        "question": case["question"],
                        "request_id": f"local-rerank-{uuid.uuid4()}",
                    })
                    response.raise_for_status()
                    row = logs[-1]
                    print(json.dumps({
                        "question_id": case.get("question_id") or case.get("id"),
                        "rerank": enabled == "1",
                        "status": row["status"],
                        "latency_ms": row["latency_ms"],
                        **response.json(),
                        "rerank_debug": (row.get("debug") or {}).get("rerank"),
                    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
