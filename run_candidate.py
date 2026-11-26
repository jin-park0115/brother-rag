"""Isolated candidate server using existing 8004 assets; never starts evaluation."""
import hashlib
import importlib
import os
from pathlib import Path
import runpy
import sys

ROOT = Path(__file__).resolve().parent
SOURCE = Path(r'C:\dev\brother-rag-5th-candidate')
INDEX = SOURCE / 'data/indexes/chroma_5th_8004'
CHUNKS = ROOT / 'data/processed/chunks.jsonl'
EXPECTED = '9e4a9619ac840976af052e4799839dff65f9efc7202961c440d7b9ea68bb7ff0'
if hashlib.sha256(CHUNKS.read_bytes()).hexdigest() != EXPECTED:
    raise RuntimeError('Candidate chunks do not match the existing 8004 dataset')
if not (INDEX / 'chroma.sqlite3').is_file():
    raise RuntimeError('Existing 8004 index missing')
from dotenv import load_dotenv
load_dotenv(SOURCE / '.env')
for key, value in {
    'CHROMA_INDEX_DIR': str(INDEX),
    'CHROMA_COLLECTION': 'brother_5th_candidate_8004',
    'RETRIEVAL_TABLE_SLOTS': '1', 'RETRIEVAL_RERANK': '1',
    'RETRIEVAL_SIBLING_K': '3', 'RETRIEVAL_REWRITE': '0',
    'RETRIEVAL_EVIDENCE_LINKS': str(Path.home() / 'Downloads/links_8004.jsonl'),
    'ANSWER_CONFIRMED_FIRST': '0', 'ABSTAIN_SEGMENT_RULE': '1', 'ANSWER_CACHE': '0', 'OPENAI_MODEL': 'gpt-6-luna',
    'OPENAI_EMBEDDING_MODEL': 'text-embedding-3-small',
}.items():
    os.environ[key] = value
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))
pipeline = importlib.import_module('src.pipeline')
generation = importlib.import_module('src.generate')
diagnostics = runpy.run_path(str(ROOT / 'stage_diagnostics.py'))
diagnostics['instrument'](pipeline, generation, None)
server = importlib.import_module('server')
# Avoid the sample embedding query from the standard startup warm-up.
server.app.router.on_startup = [fn for fn in server.app.router.on_startup if fn.__name__ != 'warm_up']
print(f'8019 candidate | cache=0 | index={INDEX} | log={server.LOG_PATH}', flush=True)
import uvicorn
uvicorn.run(server.app, host='127.0.0.1', port=8019)
