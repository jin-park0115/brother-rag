"""Day-5 common comparison tool: 126 questions, two candidate runs, saved A."""
import os
from pathlib import Path
import runpy
import sys
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
load_dotenv(Path(r'C:\dev\brother-rag-5th-candidate\.env'))
os.environ.update(ANSWER_CONFIRMED_FIRST='0', ABSTAIN_SEGMENT_RULE='1', ANSWER_CACHE='0')
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))
sys.argv = ['compare_runs.py', '--a-from', 'reports/compare_d5_base.jsonl',
            '--b', 'http://127.0.0.1:8019', '--tag', 'd5_b8018c_full',
            '--questions', 'evaluation/structure_day3_combined.jsonl',
            'evaluation/reasoning_day4_a.jsonl', 'evaluation/regression_unans23.jsonl',
            '--runs', '2', '--workers', '4', '--log-b', str(ROOT/'logs/agent_runs.jsonl')]
runpy.run_path(str(ROOT/'evaluation/compare_runs.py'), run_name='__main__')
