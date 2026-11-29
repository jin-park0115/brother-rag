"""Run compare_runs (single side) for each variant in parallel. Usage:
python evaluation/run_variants.py <tag_prefix> <questions...> [--only V01_base,V02_gap] [--workers 3]"""
import argparse, json, os, subprocess, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
ap = argparse.ArgumentParser()
ap.add_argument("tag")
ap.add_argument("questions", nargs="+")
ap.add_argument("--only", default="")
ap.add_argument("--workers", default="3")
ap.add_argument("--runs", default="2")
a = ap.parse_args()
cfg = json.loads((ROOT / "evaluation/variants.json").read_text(encoding="utf-8-sig"))
names = [n for n in cfg if not a.only or n in a.only.split(",")]
procs = []
for n in names:
    log = open(ROOT / f"logs/run_{a.tag}_{n}.txt", "w", encoding="utf-8")
    cmd = [sys.executable, "-X", "utf8", "evaluation/compare_runs.py", "--a", f"http://127.0.0.1:{cfg[n]['port']}",
           "--tag", f"{a.tag}_{n}", "--questions", *a.questions, "--runs", a.runs, "--workers", a.workers,
           "--log-a", str(ROOT / f"logs/agent_runs_{n}.jsonl")]
    procs.append((n, subprocess.Popen(cmd, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, env={**os.environ, "PYTHONIOENCODING": "utf-8"})))
for n, p in procs:
    print(n, "exit", p.wait(), flush=True)
