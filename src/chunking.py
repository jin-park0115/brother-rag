"""A / 청킹 v1 — 페이지 안에서 약 800자 단위 + 절 제목·관련 모델 머리말 (Day 2 개선안 1번)

규칙
- 청크는 페이지 경계를 넘지 않는다 → evidence.pdf_page가 정확해진다.
- 각 청크 맨 앞에 [절 경로]와 '관련 모델:' 줄을 붙인다 (토픽 첫 페이지에서 이어받음).
- 위첨자: 단위(g/m², mm²)는 ², 그 외 숫자 위첨자는 [각주N]로 표시하고, 각주 원문을 청크 끝에 붙인다.
  각주 정의가 다음 쪽에 있으면(여러 쪽 표) related_pdf_pages에 그 쪽을 넣는다.
- 표지·목차·마지막 판권 페이지, 장·절 첫 페이지의 링크 목록, '관련 정보' 링크 목록, 쪽번호 줄은 버린다.
- 크기로 자를 때는 절차 번호·글머리 줄 앞에서 자르고, 150자 미만 꼬리 조각은 앞 청크에 합친다.
- applicable_models: 토픽에 '관련 모델:' 줄이 있으면 그 중 대상 모델만, 없으면 그 PDF의 대상 5개 전체.

실행: python src/chunking.py  → data/processed/chunks.jsonl
"""
import json
import re
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

import pymupdf

ROOT = Path(__file__).resolve().parents[1]
TARGETS = json.loads((ROOT / "config/model_catalog.json").read_text(encoding="utf-8"))
SCOPE = json.loads((ROOT / "config/model_scope.json").read_text(encoding="utf-8"))
MANIFEST = json.loads((ROOT / "docs/source_manifest.json").read_text(encoding="utf-8"))
URLS = {d["document_id"]: d["url"] for d in MANIFEST["documents"]}
VERSIONS = {d["document_id"]: d.get("version") for d in MANIFEST["documents"]}
DOCS = list(SCOPE["page_offset"])
MODEL_RE = re.compile(r"(?:DCP|MFC|HL)-[TL]\d{3,4}[A-Z]{0,4}")
MAX_CHARS = 800
OVERLAP_LINES = 1
DATA_VERSION = "a_chunk800_v1.1"
KST = timezone(timedelta(hours=9))
SKIP_HEADINGS = {"참고", "중요", "관련 정보", "관련 내용:"}


def page_lines(page):
    """span 단위로 읽어 위첨자를 ²/[각주N]로 바꾼 줄 목록과 (줄 y, 각주 표시) 정보를 돌려준다."""
    lines, marks, defs = [], [], []
    pending_def = None
    for b in page.get_text("dict")["blocks"]:
        for l in b.get("lines", []):
            spans = l["spans"]
            out = ""
            for i, s in enumerate(spans):
                t = s["text"]
                if s["flags"] & 1 and t.strip().isdigit():
                    if out.rstrip().endswith(("g/m", "mm", "cm", "m")) and t.strip() in ("2", "3"):
                        out = out.rstrip() + ("²" if t.strip() == "2" else "³")
                    else:
                        n = int(t.strip())
                        out = out.rstrip() + f"[각주{n}]"
                        marks.append((n, l["bbox"][1]))
                else:
                    out += t
            out = out.strip()
            if not out:
                continue
            first = spans[0]["text"].strip()
            if pending_def is not None:  # 숫자만 있는 각주 줄 다음 줄 = 각주 본문
                defs.append((pending_def[0], pending_def[1], out))
                pending_def = None
            if re.fullmatch(r"\d", first) and not (spans[0]["flags"] & 1) and l["bbox"][0] < 70:
                if len(spans) > 1 and out[len(first):].strip():
                    defs.append((int(first), l["bbox"][1], out[len(first):].strip()))
                else:
                    pending_def = (int(first), l["bbox"][1])
            size, font = spans[0]["size"], spans[0]["font"]
            # 소제목: Gulim 12.5~12.7pt (사양표 '팩스 사양', 절차의 모델별 블록 'DCP-T530DW/...') 또는 메뉴표 굵은 글씨
            is_sub = (12.4 <= size <= 12.8 and (font.startswith("Gulim") or "Bold" in font)
                      and out not in SKIP_HEADINGS and not out.startswith("•") and len(out) <= 60)
            lines.append((l["bbox"][1], out, is_sub))
    return lines, marks, defs


def footnote_lookup(pages_info, pidx, n, y):
    """각주 n의 정의: 같은 쪽에서 표시보다 아래 첫 정의 → 없으면 다음 3쪽 안의 첫 정의."""
    same = [d for d in pages_info[pidx][2] if d[0] == n and d[1] > y]
    if same:
        return pidx, same[0][2]
    for j in range(pidx + 1, min(pidx + 4, len(pages_info))):
        cand = [d for d in pages_info[j][2] if d[0] == n]
        if cand:
            return j, cand[0][2]
    return None, None


def clean(lines, printed):
    out, skip = [], False
    for y, t, sub in lines:
        if t.startswith("Home >"):
            continue
        if t in ("관련 정보", "관련 내용:"):
            skip = True
            continue
        if skip and (t.startswith("•") or t == "관련 내용:"):
            continue
        skip = False
        if printed is not None and t == str(printed):
            continue
        out.append((y, t, sub))
    return out


STEP_RE = re.compile(r"^(\d{1,2}\.|[a-z]\.|•)(\s|$)")
MIN_CHARS = 150


def _size(group):
    return sum(len(x[1]) + 1 for x in group)


def split(lines, limit):
    """소제목(사양표 '팩스 사양', 절차의 모델별 블록)에서 새로 시작하고, 그 외엔 limit자 이하로 묶는다.
    - 크기 때문에 자를 때는 가능하면 절차 번호(1. / a.)나 글머리(•) 줄 앞에서 자른다 → 단계 중간이 잘리지 않게.
    - 소제목으로 시작하지 않는 150자 미만 꼬리 조각은 앞 묶음에 합친다.
    """
    groups, cur = [], []
    for item in lines:
        if cur and item[2] and not cur[-1][2]:   # 연속된 소제목 줄(두 줄로 넘어간 모델 목록)은 한 덩어리
            groups.append(cur)
            cur = []
        elif cur and _size(cur) + len(item[1]) + 1 > limit:
            cut = len(cur)
            for j in range(len(cur) - 1, 0, -1):     # 뒤에서부터 단계/글머리 시작 줄 찾기
                if STEP_RE.match(cur[j][1]) and _size(cur[:j]) >= limit * 0.4:
                    cut = j
                    break
            groups.append(cur[:cut])
            carry = cur[cut:]
            cur = carry if carry else (cur[-OVERLAP_LINES:] if OVERLAP_LINES else [])
        cur.append(item)
    if cur:
        groups.append(cur)
    merged = []
    for g in groups:
        if merged and not g[0][2] and _size(g) < MIN_CHARS and _size(merged[-1]) + _size(g) <= limit * 1.3:
            merged[-1] = merged[-1] + g
        else:
            merged.append(g)
    return merged


def is_index_page(body):
    """장·절 첫 페이지의 링크 목록(제목 + '•' + 하위 절 이름만 반복) → 근거가 아니므로 청크에서 뺀다."""
    texts = [x[1] for x in body]
    bullets = sum(t == "•" or t.startswith("• ") for t in texts)
    return len(texts) >= 3 and bullets >= (len(texts) - 1) / 2 and all(len(t) <= 60 for t in texts)


def chunk_doc(doc_id):
    pdf = pymupdf.open(ROOT / f"data/raw/{doc_id}.pdf")
    off = SCOPE["page_offset"][doc_id]
    doc_targets = [m for m in TARGETS if SCOPE["document_of"][m] == doc_id]
    info = [page_lines(p) for p in pdf]
    crumb, related_line, applicable, sub = "", "", doc_targets, ""
    now = datetime.now(KST).isoformat(timespec="seconds")
    chunks = []
    for i, page in enumerate(pdf):
        pno = i + 1
        if pno <= off or pno == len(pdf):  # 표지·목차·판권
            continue
        raw_lines, marks, _ = info[i]
        texts = [x[1] for x in raw_lines]
        new_crumb = next((t for t in texts[:3] if t.startswith("Home >")), None)
        if new_crumb:  # 새 토픽 시작
            crumb = new_crumb.removeprefix("Home >").strip()
            sub = ""
            rel = [t for t in texts if t.startswith("관련 모델")]
            if rel:
                related_line = rel[0]
                j = texts.index(rel[0])
                if related_line.endswith("/") and j + 1 < len(texts):  # 모델 목록이 다음 줄로 넘어간 경우
                    related_line += texts[j + 1]
                found = set(MODEL_RE.findall(related_line))
                applicable = [m for m in doc_targets if m in found]
            else:
                related_line, applicable = "", doc_targets
        printed = pno - off
        body = clean(raw_lines, printed)
        if sum(len(x[1]) for x in body) < 20 or is_index_page(body):
            continue
        for k, grp in enumerate(split(body, MAX_CHARS - len(crumb) - len(related_line) - 30), 1):
            if grp[0][2]:
                lead = []
                for x in grp:
                    if not x[2]:
                        break
                    lead.append(x[1])
                sub = "".join(lead)
            sub_models = set(MODEL_RE.findall(sub))
            chunk_models = [m for m in applicable if m in sub_models] if sub_models else applicable
            path = crumb + (f" > {sub}" if sub else "")
            title = sub or (crumb.split(">")[-1].strip() if crumb else "")
            text = "\n".join(x[1] for x in grp)
            header = f"[{path}]" + (f"\n{related_line}" if related_line and related_line not in text else "")
            y0, y1 = grp[0][0], grp[-1][0]
            notes, related = [], []
            for n in sorted({int(x) for x in re.findall(r"\[각주(\d)\]", text)}):
                ys = [y for m, y in marks if m == n and y0 - 1 <= y <= y1 + 1] or [y0]
                j, d = footnote_lookup(info, i, n, ys[0])
                if d and d not in text:
                    where = "" if j == i else f"(PDF {j + 1}쪽)"
                    notes.append(f"각주{n}{where}: {d}")
                    if j != i and (j + 1) not in related:
                        related.append(j + 1)
            content = header + "\n" + text + ("\n" + "\n".join(notes) if notes else "")
            chunks.append({
                "document_id": doc_id,
                "chunk_id": f"{doc_id}#p{pno}#{k:02d}",
                "document_type": "manual",
                "title": title,
                "section": path or None,
                "content": content,
                "applicable_models": chunk_models,
                "source_pdf_page": pno,
                "printed_page": printed,
                "related_pdf_pages": related,
                "source_url": URLS.get(doc_id),
                "version": VERSIONS.get(doc_id),
                "collected_at": now,
                "data_version": DATA_VERSION,
            })
    return chunks


def main(out=ROOT / "data/processed/chunks.jsonl"):
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    allc = [c for d in DOCS for c in chunk_doc(d)]
    ids = [c["chunk_id"] for c in allc]
    assert len(ids) == len(set(ids)), "중복 chunk_id"
    with out.open("w", encoding="utf-8") as f:
        for c in allc:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")
    lens = sorted(len(c["content"]) for c in allc)
    print(f"{len(allc)} chunks → {out}  (평균 {sum(lens)//len(lens)}자, 최대 {lens[-1]}자)")


if __name__ == "__main__":
    main(*sys.argv[1:])
