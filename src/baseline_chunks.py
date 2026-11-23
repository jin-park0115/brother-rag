"""C / Day-1 임시 기준선: PDF 1쪽 = 청크 1개.

A의 chunking.py(표·각주·절차 청킹)가 나오면 대체한다. 형식은 docs/interfaces.md 청크 계약과 같다.
실행: python src/baseline_chunks.py  → data/processed/chunks.jsonl
"""
import json
import re
from pathlib import Path

import pymupdf

ROOT = Path(__file__).resolve().parents[1]
CATALOG = json.loads((ROOT / "config/model_catalog.json").read_text(encoding="utf-8"))
DOCS = {
    "MAN-INKJET-CVT830": [m for m in CATALOG if "-T" in m],
    "MAN-LASER-CVL2508": [m for m in CATALOG if "-L" in m],
}
MODEL_RE = re.compile(r"(?:DCP|MFC|HL)-[TL]\d{3,4}[A-Z]{0,3}")


def page_chunk(doc_id, page_no, text):
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    crumb = next((l for l in lines[:3] if l.startswith("Home >")), "")
    title = crumb.split(">")[-1].strip() if crumb else (lines[0] if lines else "")
    # "관련 모델: A/B/C" 줄이 있으면 그 페이지는 해당 모델 한정, 없으면 이 PDF 대상 5개 공통
    # ponytail: 한 페이지에 절이 여러 개면 관련 모델을 합집합으로 본다 → A의 절 단위 청킹에서 정확해짐
    related = [l for l in lines if l.startswith("관련 모델")]
    if related:
        found = set(MODEL_RE.findall(" ".join(related)))
        applicable = [m for m in DOCS[doc_id] if m in found]
    else:
        applicable = DOCS[doc_id]
    return {
        "document_id": doc_id,
        "chunk_id": f"{doc_id}#p{page_no}#01",
        "document_type": "manual",
        "title": title,
        "section": crumb.removeprefix("Home >").strip() or None,
        "content": "\n".join(lines),
        "applicable_models": applicable,
        "source_pdf_page": page_no,
        "printed_page": None,
        "related_pdf_pages": [],
        "data_version": "baseline_page_v1",
    }


def main():
    out = ROOT / "data/processed/chunks.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with out.open("w", encoding="utf-8") as f:
        for doc_id in DOCS:
            for i, page in enumerate(pymupdf.open(ROOT / f"data/raw/{doc_id}.pdf"), 1):
                text = page.get_text()
                if len(text.strip()) < 30:  # 빈 페이지
                    continue
                f.write(json.dumps(page_chunk(doc_id, i, text), ensure_ascii=False) + "\n")
                n += 1
    print(f"{n} chunks → {out}")


if __name__ == "__main__":
    main()
