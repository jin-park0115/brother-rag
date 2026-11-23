"""A / 빠른 설정 가이드(QSG) 2종 청킹 — BROTHER10-PUBLIC-v2 (공지 Day-2, 11/24)

QSG-INKJET-CVT830 (7쪽, 2단 흐름: 왼쪽 단 → 오른쪽 단, 단계 a~m)
QSG-LASER-CVL2480 (2쪽, 격자 배치: 단계 1~8이 칸마다 놓임)

규칙
- 청크 단위 = 단계(step) 하나. 단계가 길면 800자 안에서 줄 단위로 나눔. 쪽 경계는 넘지 않음 (pdf_page 정확도)
- 머리말: [빠른 설정 가이드 > <단계 번호> <단계 제목>]
- 그림 번호(1, 2 …), 쪽 번호, '다음 열에서 계속' 같은 줄은 버림. 모델 이름 줄은 남김 (그림 옆 모델별 안내)
- applicable_models: 그 가이드의 대상 모델 5종. 단계 제목에 'MFC 모델' 같은 범위가 있으면 그 계열만
- document_id = 저장 이름에서 .pdf 뺀 값, source_pdf_page = 1부터 세는 쪽 (공지 기준)

실행: chunking.py main()이 불러서 chunks.jsonl에 이어 붙임 (단독: python src/qsg_chunking.py → 미리보기)
"""
import json
import re
import sys
from datetime import datetime
from pathlib import Path

import pymupdf

sys.path.insert(0, str(Path(__file__).resolve().parent))
import chunking as A  # noqa: E402

QSG_DOCS = {
    "QSG-INKJET-CVT830": {"layout": "flow", "family": "잉크젯"},
    "QSG-LASER-CVL2480": {"layout": "grid", "family": "레이저"},
}
MAX_CHARS = 800
NOISE = re.compile(r"^(\d{1,2}|KO|KOR|다음 열에서 계속|[«»•]|[a-z]|D0\w+-\d+|버전 \w+|©.*)$")   # 그림 번호·쪽 번호·문서 코드·판권


def _lines(page):
    out = []
    for bi, b in enumerate(page.get_text("dict")["blocks"]):
        for l in b.get("lines", []):
            t = "".join(s["text"] for s in l["spans"]).replace("\t", " ").strip()
            if not t:
                continue
            size = max(s["size"] for s in l["spans"])
            font = l["spans"][0]["font"]
            out.append({"x": l["bbox"][0], "y": l["bbox"][1], "t": re.sub(r"\s+", " ", t), "size": size, "font": font, "b": bi})
    return out


def _headings(lines, layout):
    """단계 제목 줄: 잉크젯 = BrotherNum 13.9pt 'a 제목', 레이저 = 24pt 숫자 + 같은 높이 14pt 제목"""
    hs = []
    if layout == "flow":
        for ln in lines:
            m = re.match(r"^([a-z]) (.+)", ln["t"])
            if m and ln["size"] >= 13 and "BrotherNum" in ln["font"]:
                hs.append({"x": ln["x"], "y": ln["y"], "no": m.group(1), "title": m.group(2), "lines": [ln]})
        heads = {id(h["lines"][0]) for h in hs}
        for h in hs:   # 제목이 다음 줄(들)로 넘어간 경우 ('… 잉크 탱크 채' + '우기', '전화선 코드 연결' + '(MFC-T930DW /' + 'MFC-T935DW)')
            for ln in sorted(lines, key=lambda l: l["y"]):
                last = h["lines"][-1]
                if id(ln) not in heads and ln not in h["lines"] and ln["size"] >= 13 and 0 < ln["y"] - last["y"] < 22 \
                        and abs(ln["x"] - h["x"]) < 40:
                    h["title"] += ("" if re.search(r"[가-힣]$", h["title"]) and re.match(r"[가-힣]", ln["t"]) else " ") + ln["t"]
                    h["lines"].append(ln)
    else:
        nums = [ln for ln in lines if ln["size"] >= 20 and re.fullmatch(r"\d", ln["t"])]
        for n in nums:
            tl = [ln for ln in lines if 13 <= ln["size"] < 20 and 0 < ln["x"] - n["x"] < 45 and -2 <= ln["y"] - n["y"] < 30]
            tl.sort(key=lambda l: l["y"])
            if tl:
                hs.append({"x": n["x"], "y": n["y"], "no": n["t"], "title": " ".join(l["t"] for l in tl), "lines": [n] + tl})
        used = {id(l) for h in hs for l in h["lines"]}
        for ln in lines:   # 번호 없는 큰 제목 ('제품 포장 풀기 및 구성품 점검') → 번호 없는 단계
            if id(ln) not in used and 13 <= ln["size"] < 20 and ln["x"] < 60 and re.search(r"[가-힣]{2}", ln["t"]):
                hs.append({"x": ln["x"], "y": ln["y"], "no": "", "title": ln["t"], "lines": [ln]})
    return hs


def _assign(lines, hs, layout, width, carry):
    """줄 → 단계. flow: 왼쪽 단 위→아래, 오른쪽 단 위→아래 순서로 읽으며 제목을 만나면 새 단계.
    grid: 줄보다 왼쪽·위에 있는 제목 중 가장 아래(같으면 가장 오른쪽) 제목의 단계."""
    used = {id(l) for h in hs for l in h["lines"]}
    groups = {}
    if layout == "flow":
        order = sorted(lines, key=lambda l: (l["x"] >= width / 2 - 10, l["y"]))
        cur = carry
        hid = {id(h["lines"][0]): h for h in hs}
        for ln in order:
            if id(ln) in hid:
                cur = hid[id(ln)]
                continue
            if id(ln) in used:
                continue
            groups.setdefault(id(cur) if cur else None, (cur, []))[1].append(ln)
        return groups, cur
    # 글 상자(block) 단위로 배정 → 나란히 놓인 두 글 상자의 줄이 섞이지 않게 (상자 첫 줄 위치로 단계 결정)
    blocks = {}
    for ln in lines:
        if id(ln) not in used:
            blocks.setdefault(ln["b"], []).append(ln)
    for bl in sorted(blocks.values(), key=lambda b: (b[0]["y"], b[0]["x"])):
        first = min(bl, key=lambda l: (l["y"], l["x"]))
        cand = [h for h in hs if h["x"] <= first["x"] + 10 and h["y"] <= first["y"] + 2]
        h = max(cand, key=lambda h: (h["y"], h["x"])) if cand else None
        groups.setdefault(id(h) if h else None, (h, []))[1].extend(sorted(bl, key=lambda l: (l["y"], l["x"])))
    return groups, None


def _models_for(title, targets):
    codes = set(A.MODEL_RE.findall(title))
    if codes:
        return [m for m in targets if m in codes]
    if re.search(r"MFC\s*모델", title):
        return [m for m in targets if m.startswith("MFC")]
    if re.search(r"DCP\s*모델", title):
        return [m for m in targets if m.startswith("DCP")]
    return list(targets)


def chunk_qsg(doc_id):
    spec = QSG_DOCS[doc_id]
    man = next(d for d in A.MANIFEST["documents"] if d["document_id"] == doc_id)
    targets = [m for m in A.TARGETS if m in man["products"]]
    pdf = pymupdf.open(A.ROOT / f"data/raw/{doc_id}.pdf")
    now = datetime.now(A.KST).isoformat(timespec="seconds")
    chunks, carry = [], None
    for i, page in enumerate(pdf):
        pno = i + 1
        raw = _lines(page)
        hs = _headings(raw, spec["layout"])   # 제목 먼저 (레이저 단계 번호 '1'은 그림 번호와 모양이 같아서 거르기 전에 찾음)
        keep = {id(l) for h in hs for l in h["lines"]}
        lines = [l for l in raw if id(l) in keep or (not NOISE.match(l["t"]) and l["t"] != "빠른 설정 가이드")]
        groups, carry = _assign(lines, hs, spec["layout"], page.rect.width, carry)
        for h in hs:   # 그림만 있고 글이 없는 단계도 제목은 남김 ('3 전원 코드를 연결하고 제품의 전원을 켭니다')
            groups.setdefault(id(h), (h, []))
        k = 0
        on_page = [id(h) for h in hs]
        def order(kv):
            h = kv[1][0]
            if h is None or id(h) not in on_page:
                return (-1, -1)   # 표지 또는 앞 쪽에서 이어지는 단계가 먼저
            return (h["x"] >= page.rect.width / 2 - 10 if spec["layout"] == "flow" else 0, h["y"], h["x"])
        for _, (h, body) in sorted(groups.items(), key=order):
            if not body and not h:
                continue
            label = (f"{h['no']} {h['title']}".strip()) if h else "표지·준비 사항"
            title = h["title"] if h else "빠른 설정 가이드 안내"
            models = _models_for(title, targets)
            header = f"[빠른 설정 가이드({spec['family']}) > {label}]"
            parts, buf = [], []
            for ln in body:
                if buf and sum(len(x) for x in buf) + len(ln["t"]) > MAX_CHARS - len(header):
                    parts.append(buf)
                    buf = []
                buf.append(ln["t"])
            if buf or not parts:
                parts.append(buf)
            for p in parts:
                text = "\n".join(p)
                if len(text) < 10:   # 그림 위주 단계 ('뒤쪽', '앞쪽' 같은 그림 표시만 있음) → 제목으로 내용을 채움
                    if not h or len(parts) > 1 or id(h) not in on_page:
                        continue
                    text = f"{title} (그림으로 안내된 단계)" + (f"\n{text}" if text else "")
                k += 1
                chunks.append({
                    "document_id": doc_id, "chunk_id": f"{doc_id}#p{pno}#{k:02d}", "document_type": "quick_setup_guide",
                    "title": title, "section": f"빠른 설정 가이드 > {label}",
                    "content": f"{header}\n관련 모델: {', '.join(models)}\n{text}",
                    "applicable_models": models, "source_pdf_page": pno,
                    "printed_page": pno if doc_id.startswith("QSG-INKJET") else None,   # 잉크젯 가이드만 쪽 번호 인쇄
                    "related_pdf_pages": [], "source_url": man["url"], "version": man.get("version"),
                    "collected_at": now, "data_version": A.DATA_VERSION, "chunk_type": "quick_setup",
                })
    return chunks


if __name__ == "__main__":
    for d in QSG_DOCS:
        cs = chunk_qsg(d)
        print(f"== {d}: {len(cs)} chunks")
        for c in cs:
            print(f"  {c['chunk_id']:28} {len(c['content']):4}자 {c['section'][:60]}")
