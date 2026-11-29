"""Supplement a Hybrid result with model-scoped title matches or adjacent pages."""
from functools import lru_cache
import json
import os
from pathlib import Path
import re

from kiwipiepy import Kiwi
import numpy as np
from rank_bm25 import BM25Okapi

from src.bm25_search import _tokenize
from src.vector_search import remove_model_codes

ROOT = Path(__file__).resolve().parents[1]


@lru_cache(maxsize=1)
def index():
    path = ROOT / os.getenv("CHUNKS_PATH", "data/processed/chunks.jsonl")
    with path.open(encoding="utf-8-sig") as stream:
        rows = [json.loads(line) for line in stream if line.strip()]
    kiwi = Kiwi(num_workers=1)
    heading = [(row.get("title") or "") + " " + (row.get("section") or "").split(">")[-1] for row in rows]
    bodies = [row["content"] for row in rows]
    return rows, kiwi, BM25Okapi([_tokenize(text, kiwi) for text in heading]), BM25Okapi([
        _tokenize(text, kiwi) for text in bodies])


def requested_documents(question):
    if "브로슈어" in question and not re.search("설명서|가이드", question):
        return {"brochure"}
    if "빠른 설정 가이드" in question and not re.search("설명서|브로슈어", question):
        return {"guide"}
    if "설명서" in question and not re.search("가이드|브로슈어", question):
        return {"manual"}
    return set()


def doc_type(row):
    return {"BRO": "brochure", "QSG": "guide", "MAN": "manual"}[row["document_id"].split("-")[0]]


def procedure_key(text):
    """Strip generic title suffixes to match the name of a specific operation."""
    phrase = re.sub(r"(?:\s+(?:설정|변경|사용|기능|방법))+$", "", text.strip())
    return re.sub(r"[^가-힣a-z0-9]", "", phrase.casefold())


def supplement(question, hits, models, mode):
    rows, kiwi, titles, bodies = index()
    terms = _tokenize(remove_model_codes(question), kiwi)
    if not terms:
        return hits
    title_scores = titles.get_scores(terms)
    body_scores = bodies.get_scores(terms)
    normalize = lambda values: values / max(float(np.max(values)), 1)
    combined = 2 * normalize(title_scores) + normalize(body_scores)
    scoped = set(models)
    have = {h["chunk_id"] for h in hits}
    documents = requested_documents(question)
    anchors = hits[:5]

    def scoped_match(row):
        return not scoped or bool(scoped.intersection(row.get("applicable_models") or []))

    def adjacent(row):
        pdf = row["document_id"]
        page = row["source_pdf_page"]
        return any(h["document_id"] == pdf and abs(h["source_pdf_page"] - page) <= 1 for h in anchors)

    extra = []
    if mode == "procedure":
        query = procedure_key(remove_model_codes(question))
        ranked = []
        for i, row in enumerate(rows):
            title = procedure_key(row.get("title") or "")
            if (len(title) >= 4 and title in query and scoped_match(row)
                    and (not documents or doc_type(row) in documents)):
                ranked.append((len(title), float(combined[i]), row["document_id"], row["source_pdf_page"]))
        pages = list(dict.fromkeys((doc, page) for _, _, doc, page in sorted(ranked, reverse=True)))[:2]
        for doc, page in pages:
            page_rows = [row for row in rows if row["document_id"] == doc and row["source_pdf_page"] == page]
            for row in page_rows:
                if scoped_match(row) and row["chunk_id"] not in have:
                    have.add(row["chunk_id"])
                    extra.append(row)
                    if len(extra) == 6:
                        break
            if len(extra) == 6:
                break
    if mode in {"heading", "combined", "procedure"}:
        cap = len(extra) + 5
        for i in np.argsort(-combined, kind="stable"):
            row = rows[i]
            if combined[i] <= 0:
                break
            if row["chunk_id"] not in have and scoped_match(row) and (not documents or doc_type(row) in documents):
                have.add(row["chunk_id"])
                extra.append(row)
                if len(extra) == cap:
                    break
    if mode in {"neighbor", "combined", "procedure"}:
        cap = len(extra) + 4
        for i in np.argsort(-body_scores, kind="stable"):
            row = rows[i]
            if body_scores[i] <= 0:
                break
            if row["chunk_id"] not in have and scoped_match(row) and adjacent(row):
                have.add(row["chunk_id"])
                extra.append(row)
                if len(extra) == cap:
                    break
    # Give the supplements early attention while preserving the strongest original hits.
    if mode == "procedure" and extra:
        return hits[:2] + extra + hits[2:]
    return hits[:4] + extra + hits[4:]
