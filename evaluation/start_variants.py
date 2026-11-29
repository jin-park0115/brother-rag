"""Start one uvicorn server per variant (evaluation/variants.json). Usage: python evaluation/start_variants.py [name ...]"""
import json, os, subprocess, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
cfg = json.loads((ROOT / "evaluation/variants.json").read_text(encoding="utf-8-sig"))
names = sys.argv[1:] or list(cfg)
logdir = ROOT / "logs"; logdir.mkdir(exist_ok=True)
for n in names:
    v = cfg[n]
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", **v["env"], "AGENT_LOG_PATH": str(logdir / f"agent_runs_{n}.jsonl")}
    out = open(logdir / f"server_{n}.log", "w", encoding="utf-8")
    p = subprocess.Popen([sys.executable, "-m", "uvicorn", "server:app", "--host", "127.0.0.1", "--port", str(v["port"])],
                         cwd=ROOT, env=env, stdout=out, stderr=subprocess.STDOUT,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    print(n, v["port"], p.pid)
