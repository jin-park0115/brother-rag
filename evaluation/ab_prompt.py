"""C / 프롬프트 A/B — 근거(청크)를 고정하고 프롬프트만 바꿔 같은 질문을 여러 번 돌린다.

검색이 매번 같은 근거를 주도록 A가 준 정답 청크 ID를 직접 넣고, 기준 프롬프트(git 태그)와 지금 작업 중인
src/generate.py 프롬프트를 비교한다. LLM 답이 매번 달라서(gpt-6-luna, temperature 고정 불가) 문항마다 --n 회 반복.

python evaluation/ab_prompt.py --cases evaluation/ab_cases.json --n 5 [--base submit1-92.42]
결과: reports/ab_prompt_<시각>.jsonl (답변 원문 → git에 안 올림). 판정은 사람이 expect 칸을 보고 한다.
"""
import argparse
import ast
import json
import logging
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
logging.disable(logging.CRITICAL)

import src.generate as G  # noqa: E402


def system_at(ref):
    """git ref 시점의 generate.SYSTEM 문자열 (코드 실행 없이 AST로 읽음)."""
    src = subprocess.run(["git", "show", f"{ref}:src/generate.py"], cwd=ROOT, capture_output=True,
                         text=True, encoding="utf-8", check=True).stdout
    for node in ast.parse(src).body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", None) == "SYSTEM":
            return ast.literal_eval(node.value)
    raise ValueError(f"SYSTEM not found at {ref}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cases", default="evaluation/ab_cases.json")
    ap.add_argument("--n", type=int, default=5)
    ap.add_argument("--base", default="submit1-92.42")
    args = ap.parse_args()

    chunks = {json.loads(l)["chunk_id"]: json.loads(l)
              for l in open(ROOT / "data/processed/chunks.jsonl", encoding="utf-8") if l.strip()}
    cases = json.loads((ROOT / args.cases).read_text(encoding="utf-8"))
    prompts = {"base": system_at(args.base), "new": G.SYSTEM}
    out = ROOT / f"reports/ab_prompt_{time.strftime('%Y%m%d_%H%M%S')}.jsonl"
    rows = []
    for case in cases:
        missing = [c for c in case["chunk_ids"] if c not in chunks]
        if missing:
            print(case["id"], "청크 없음(청크 버전 확인):", missing)
            continue
        hits = [chunks[c] for c in case["chunk_ids"]]
        print(f"== {case['id']} {case['question']}\n   기대: {case['expect']}")
        for name, system in prompts.items():
            G.SYSTEM = system
            for i in range(args.n):
                r = G.generate(case["question"], hits)
                rows.append({"id": case["id"], "prompt": name, "run": i + 1, "answer": r["answer"],
                             "abstained": r["abstained"], "pages": [e["pdf_page"] for e in r["evidence"]]})
                print(f"   {name:<4} {i + 1}: {r['answer'][:90]}".replace("\n", " "))
    out.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
    print("→", out.relative_to(ROOT))


if __name__ == "__main__":
    main()
