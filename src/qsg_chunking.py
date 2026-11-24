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
# 레이저 가이드 5단계(언어)·8단계(수동 무선)의 '터치스크린 모델 / LCD 모델' 경로가 어느 대상 모델인지 (v1.9)
# 가이드에는 모델 목록이 없어서 설명서 사양으로 채움: 대상 5모델 중 터치스크린(2.7인치)은 MFC-L2885DW뿐, 나머지는 2줄 LCD
SCREEN_SOURCE = "사용자 설명서 MAN-LASER-CVL2508 622쪽 LCD 사양"
SCREEN_TYPE = {"QSG-LASER-CVL2480": {"터치스크린": ["MFC-L2885DW"],
                                     "LCD": ["HL-L2464DW", "DCP-L2605DW", "DCP-L2640DW", "MFC-L2805DW"]}}
MAX_CHARS = 800
NOISE = re.compile(r"^(\d{1,2}|KO|KOR|다음 열에서 계속|[«»•]|[a-z]|D0\w+-\d+|버전 \w+|©.*)$")   # 그림 번호·쪽 번호·문서 코드·판권


def _num(span):
    if "BrotherNum" in span["font"] and re.fullmatch(r"\s*[a-z]\s*", span["text"]):
        return span["text"].replace(span["text"].strip(), str(ord(span["text"].strip()) - 96))
    return span["text"]


def _lines(page):
    out = []
    for bi, b in enumerate(page.get_text("dict")["blocks"]):
        for l in b.get("lines", []):
            # 잉크젯 가이드의 단계 번호는 BrotherNum 글꼴로 'a'~'m'을 찍어 ①~⑬으로 보이게 함 → 화면과 같은 숫자로 (v1.8)
            t = "".join(_num(s) for s in l["spans"]).replace("\t", " ").strip()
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
            m = re.match(r"^(\d{1,2}) (.+)", ln["t"])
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


def _branch_paths(lines, targets):
    """'2-A', '2-B' 경로 표시 → 같은 줄 높이(왼쪽)에 적힌 모델 목록 (예: 2-A = DCP-T530DW/T730DW)"""
    out = {}
    for lab in [l for l in lines if re.fullmatch(r"\d-[A-Z]", l["t"])]:
        near = [l for l in lines if l is not lab and l["x"] < lab["x"] and -4 <= l["y"] - lab["y"] <= 14]
        codes = {m for l in near for m in A.MODEL_RE.findall(l["t"])}
        models = [m for m in targets if m in codes]
        if models and lab["t"] not in out:
            out[lab["t"]] = models
    return out


def _split_by_model_type(body):
    """한 단계 안에 '○○ 모델의 경우:' 소제목이 2개 이상이면(나란히 놓인 칸) 소제목별로 나눔.
    줄은 자기보다 왼쪽·위에 있는 가장 가까운 소제목에 붙이고, 소제목 앞 줄은 공통으로 둠."""
    subs = [l for l in body if re.search(r"(\S+) 모델의 경우\s*:", l["t"])]
    # 같은 높이에 나란히 놓인 경우만 나눔 (레이저 5단계). 위아래로 놓인 경우(8단계)는 뒤 칸이 공통 절차라 나누지 않음
    if len(subs) < 2 or max(s["y"] for s in subs) - min(s["y"] for s in subs) > 10:
        return [("", body)]
    groups = {id(s): [] for s in subs}
    common = []
    for ln in body:
        cand = [s for s in subs if s["x"] <= ln["x"] + 12 and s["y"] <= ln["y"] + 2]
        if not cand:
            common.append(ln)
            continue
        groups[id(max(cand, key=lambda s: (s["x"], s["y"])))].append(ln)
    out = []
    for s in subs:
        name = re.sub(r"^\W+", "", re.search(r"([^•■]+?) 모델의 경우", s["t"]).group(1)).strip() + " 모델"
        out.append((name, common + [l for l in groups[id(s)] if l is not s]))
    return out


def _screen_lines(doc_id, sub, body, targets):
    """'터치스크린 모델 / LCD 모델' 경로 → 적용 모델 줄. 나눈 청크(5단계)는 그 경로만, 안 나눈 청크(8단계)는 소제목별로"""
    types = SCREEN_TYPE.get(doc_id)
    if not types:
        return []
    kind = sub.replace(" 모델", "")
    if kind in types:
        inc = [m for m in targets if m in types[kind]]
        exc = [m for m in targets if m not in inc]
        return [f"이 경로({sub})의 적용 모델(대상 모델 중): {', '.join(inc)}",
                f"이 경로를 따르지 않는 대상 모델: {', '.join(exc) or '없음'}",
                f"(화면 종류 근거: {SCREEN_SOURCE})"]
    out = []
    for name in dict.fromkeys(m.group(1).strip() for ln in body
                              for m in [re.search(r"([^•■]+?) 모델의 경우\s*:", ln["t"])] if m):
        name = re.sub(r"^\W+", "", name)
        kind, fam = name.split()[0], (name.split()[1] if len(name.split()) > 1 else "")
        if kind in types:
            models = [m for m in targets if m in types[kind] and m.startswith(fam)]
            out.append(f"'{name} 모델의 경우' 적용 모델(대상 모델 중): {', '.join(models)}")
    return out + [f"(화면 종류 근거: {SCREEN_SOURCE})"] if out else []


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
        paths = _branch_paths(raw, targets)   # 2-A / 2-B 같은 모델별 경로 표시 (그림 옆 모델 목록)
        for _, (h, body) in sorted(groups.items(), key=order):
            if not body and not h:
                continue
            cont = h is not None and id(h) not in on_page   # 앞 쪽에서 이어지는 단계
            label = (f"{h['no']}단계 {h['title']}" if h and h["no"] else h["title"]) if h else "표지·준비 사항"
            title = h["title"] if h else "빠른 설정 가이드 안내"
            base_models = _models_for(title, targets)
            for sub, sub_body in _split_by_model_type(body):   # '터치스크린 모델의 경우:' / 'LCD 모델의 경우:' 경로 분리
                sub_label = label + (f" — {sub}" if sub else "") + (" (앞 쪽에서 이어짐)" if cont else "")
                header = f"[빠른 설정 가이드({spec['family']}) > {sub_label}]"
                extra = [f"경로 {k}의 적용 모델(대상 모델 중): {', '.join(v)}" for k, v in paths.items()
                         if any(ln["t"] == k for ln in sub_body)]
                extra += _screen_lines(doc_id, sub, sub_body, targets)
                parts, buf = [], []
                for ln in sub_body:
                    if buf and sum(len(x) for x in buf) + len(ln["t"]) > MAX_CHARS - len(header):
                        parts.append(buf)
                        buf = []
                    buf.append(ln["t"])
                if buf or not parts:
                    parts.append(buf)
                for n_part, p in enumerate(parts):
                    text = "\n".join(p)
                    if len(text) < 10:   # 그림 위주 단계 ('뒤쪽', '앞쪽' 같은 그림 표시만 있음) → 제목으로 내용을 채움
                        if not h or len(parts) > 1 or cont:
                            continue
                        text = f"{title} (그림으로 안내된 단계)" + (f"\n{text}" if text else "")
                    only = re.search(r"((?:(?:DCP|MFC|HL)-[TL]\d{3,4}[A-Z]*\s*/?\s*)+)모델만\s*이\s*단계", " ".join(p))
                    if only and n_part == 0:   # '○○ 모델만 이 단계를 따르십시오' → 단계 적용 범위를 줄로 명시 (가이드 9단계 등)
                        inc = [m for m in targets if m in A.MODEL_RE.findall(only.group(1))]
                        exc = [m for m in targets if m not in inc]
                        extra = extra + [f"이 단계의 적용 모델(대상 모델 중): {', '.join(inc)}",
                                         f"이 단계를 따르지 않는 대상 모델: {', '.join(exc) or '없음'}"]
                    if extra and n_part == 0:
                        text = "\n".join(extra) + "\n" + text
                    k += 1
                    chunks.append({
                        "document_id": doc_id, "chunk_id": f"{doc_id}#p{pno}#{k:02d}", "document_type": "quick_setup_guide",
                        "title": title, "section": f"빠른 설정 가이드 > {label}" + (f" — {sub}" if sub else ""),
                        "content": f"{header}\n관련 모델: {', '.join(base_models)}\n{text}",
                        "applicable_models": base_models, "source_pdf_page": pno,
                        "printed_page": pno if doc_id.startswith("QSG-INKJET") else None,   # 잉크젯 가이드만 쪽 번호 인쇄
                        "related_pdf_pages": [], "source_url": man["url"], "version": man.get("version"),
                        "collected_at": now, "data_version": A.DATA_VERSION, "chunk_type": "quick_setup",
                        "_step": (h["no"], h["title"]) if h else None,
                    })
    # 쪽을 넘어가는 단계(잉크 채우기 3→4쪽, 수동 무선 설정 6→7쪽 등)는 서로의 쪽을 related_pdf_pages로 연결
    pages_of = {}
    for c in chunks:
        if c["_step"]:
            pages_of.setdefault(c["_step"], set()).add(c["source_pdf_page"])
    for c in chunks:
        st = c.pop("_step")
        if st:
            c["related_pdf_pages"] = sorted(pages_of[st] - {c["source_pdf_page"]})
    return chunks


if __name__ == "__main__":
    for d in QSG_DOCS:
        cs = chunk_qsg(d)
        print(f"== {d}: {len(cs)} chunks")
        for c in cs:
            print(f"  {c['chunk_id']:28} {len(c['content']):4}자 {c['section'][:60]}")
