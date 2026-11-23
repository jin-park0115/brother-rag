"""A / 페이지별 PDF 추출 점검 (Day 1)

페이지마다 텍스트 레이어·OCR 필요 여부·표 개수·각주 표시/정의·연결 페이지(related_pdf_pages)를 CSV로 기록한다.
실행: python src/page_check.py MAN-INKJET-CVT830 data/raw/MAN-INKJET-CVT830.pdf reports/page_extraction_MAN-INKJET-CVT830.csv
"""
import csv, re, sys, json
import pymupdf

OFFSET = {"MAN-INKJET-CVT830": 6, "MAN-LASER-CVL2508": 7}

def markers_and_defs(page):
    markers, defs = [], []   # (번호, y좌표)
    d = page.get_text("dict")
    for b in d["blocks"]:
        for l in b.get("lines", []):
            spans = l["spans"]
            for i, s in enumerate(spans):
                t = s["text"].strip()
                if s["flags"] & 1 and re.fullmatch(r"\d", t):
                    prev = spans[i-1]["text"] if i else ""
                    if prev.endswith(("g/m", "m", "c")):   # g/m², mm², cm² 같은 단위 위첨자 제외
                        continue
                    markers.append((int(t), l['bbox'][1]))
            # 각주 정의 줄: 줄 맨 앞이 작은 숫자 하나, 왼쪽 여백 근처
            if spans and re.fullmatch(r"\d", spans[0]["text"].strip()) and l["bbox"][0] < 70 and not (spans[0]["flags"] & 1):
                rest = "".join(s["text"] for s in spans[1:]).strip()
                if rest or len(spans) == 1:
                    defs.append((int(spans[0]["text"].strip()), l['bbox'][1]))
    return markers, defs

def main(doc_id, path, out):
    doc = pymupdf.open(path)
    info = [markers_and_defs(p) for p in doc]
    rows = []
    for i, p in enumerate(doc, 1):
        text = p.get_text()
        chars = len(text.strip())
        markers, defs = info[i-1]
        # 마지막 각주 정의보다 아래에 있는 표시(=다음 페이지에 정의) 또는 정의가 아예 없는 표시
        last_def_y = max((y for _, y in defs), default=-1)
        dangling = sorted({n for n, y in markers if y > last_def_y})
        related = []
        for j in range(i, min(i + 3, len(doc))):          # 다음 3쪽 안에서 각주 정의 찾기 (여러 쪽 표)
            if dangling and set(dangling) & {n for n, _ in info[j][1]}:
                related = [j + 1]; break
        markers = {n for n, _ in markers}; defs = {n for n, _ in defs}
        rows.append({
            "document_id": doc_id, "source_pdf_page": i,
            "printed_page": (i - OFFSET[doc_id]) if OFFSET[doc_id] < i < len(doc) else "",
            "chars": chars, "text_layer": chars > 0,
            "ocr_needed": chars == 0, "tables_found": len(p.find_tables().tables),
            "footnote_markers": " ".join(map(str, sorted(markers))),
            "dangling_markers": " ".join(map(str, dangling)),
            "footnote_defs": " ".join(map(str, sorted(defs))),
            "related_pdf_pages": " ".join(map(str, related)),
        })
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=rows[0].keys()); w.writeheader(); w.writerows(rows)
    return rows

if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3])
