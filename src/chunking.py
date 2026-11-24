"""A / 청킹 v1 — 페이지 안에서 약 800자 단위 + 절 제목·관련 모델 머리말 (Day 2 개선안 1번)

규칙
- 청크는 페이지 경계를 넘지 않는다 → evidence.pdf_page가 정확해진다.
- 각 청크 맨 앞에 [절 경로]와 '관련 모델:' 줄을 붙인다 (토픽 첫 페이지에서 이어받음).
- 위첨자: 단위(g/m², mm²)는 ², 그 외 숫자 위첨자는 [각주N]로 표시하고, 각주 원문을 청크 끝에 붙인다.
  각주 정의가 다음 쪽에 있으면(여러 쪽 표) related_pdf_pages에 그 쪽을 넣는다.
- 표지·목차·마지막 판권 페이지, 장·절 첫 페이지의 링크 목록, '관련 정보' 링크 목록, 쪽번호 줄은 버린다.
- 크기로 자를 때는 절차 번호·글머리 줄 앞에서 자르고, 150자 미만 꼬리 조각은 앞 청크에 합친다.
- applicable_models: 토픽에 '관련 모델:' 줄이 있으면 그 중 대상 모델만, 없으면 그 PDF의 대상 5개 전체.
- 부록 사양표는 src/spec_rows.py로 행 단위 청크(chunk_type=table_row). 행별 적용 모델은 row_models에 기록하고,
  applicable_models는 문서 단위로 둔다 (필터가 '지원 목록에 없음' 근거를 지우지 않게).

실행: python src/chunking.py
  → data/processed/chunks_inkjet.jsonl (A 잉크젯)
  → data/processed/chunks.jsonl (잉크젯 + C의 chunks_laser.jsonl 이어 붙임, B에게 인계) + chunks.meta.json
  chunk_doc(doc_id)는 C의 src/laser_chunking.py도 불러 쓴다 (레이저 사양표 행 청크는 C가 따로 만듦).
"""
import json
import re
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

import pymupdf

try:
    from src.spec_rows import table_rows, section_scope, error_rows, END_SYL
except ImportError:  # python src/chunking.py 로 실행할 때
    from spec_rows import table_rows, section_scope, error_rows, END_SYL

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
DATA_VERSION = "a_chunk800_v1.9"   # v1.9: 레이저 가이드 터치스크린/LCD 경로 적용 모델 줄 · v1.8: 빠른 설정 가이드(QSG) 2종 추가 (BROTHER10-PUBLIC-v2)
KST = timezone(timedelta(hours=9))
A_DOCS = ["MAN-INKJET-CVT830"]          # A 담당 (노션 Day 2): 잉크젯. 레이저는 C의 src/laser_chunking.py
ERROR_ROW_DOCS = {"MAN-INKJET-CVT830"}  # v1.7: 오류 메시지 표 → 메시지별 청크 (레이저는 C와 협의 후)
SPEC_ROW_DOCS = {"MAN-INKJET-CVT830"}   # 사양표 행 청크는 잉크젯만 (레이저 사양표는 C가 spec_fact로 만듦 → 중복 방지)
LASER_FILE = ROOT / "data/processed/chunks_laser.jsonl"
SKIP_HEADINGS = {"참고", "중요", "관련 정보", "관련 내용:"}


def span_text(span):
    """글자 좌표로 span 글자를 잇는다. 표의 칸 사이(글자 간격 > 4pt)에는 공백을 넣는다.
    (예: '최대 용지 용량일반 용지' → '최대 용지 용량 일반 용지')"""
    out, prev = "", None
    for ch in span.get("chars", []):
        c = ch["c"]
        if prev is not None and ch["bbox"][0] - prev > 4 and not out.endswith(" ") and c != " ":
            out += " "
        out += c
        prev = ch["bbox"][2]
    return out


def page_lines(page):
    """span 단위로 읽어 위첨자를 ²/[각주N]로 바꾼 줄 목록과 (줄 y, 각주 표시) 정보를 돌려준다."""
    lines, marks, defs = [], [], []
    pending_def = None
    for b in page.get_text("rawdict")["blocks"]:
        for l in b.get("lines", []):
            spans = l["spans"]
            for s in spans:
                s["text"] = span_text(s)
            out = ""
            for i, s in enumerate(spans):
                t = s["text"]
                if s["flags"] & 1 and re.fullmatch(r"\d( \d)*", t.strip()):   # 위첨자 숫자 ('4 5'처럼 여러 개 포함)
                    if out.rstrip().endswith(("g/m", "mm", "cm", "m")) and t.strip() in ("2", "3"):
                        out = out.rstrip() + ("²" if t.strip() == "2" else "³")
                    else:
                        for n in map(int, t.split()):
                            out = out.rstrip() + f"[각주{n}]"
                            marks.append((n, l["bbox"][1]))
                else:
                    out += t
            out = out.strip()
            if not out:
                continue
            first = spans[0]["text"].strip()
            x0, y = l["bbox"][0], l["bbox"][1]
            is_num = bool(re.fullmatch(r"\d", first)) and not (spans[0]["flags"] & 1) and x0 < 70
            if pending_def is not None:  # 숫자만 있는 각주 줄 다음 줄 = 각주 본문
                defs.append([pending_def[0], pending_def[1], out, x0, y])
                pending_def = None
            elif is_num:
                if len(spans) > 1 and out[len(first):].strip():
                    defs.append([int(first), y, out[len(first):].strip(), spans[1]["bbox"][0], y])
                else:
                    pending_def = (int(first), y)
            elif defs and abs(x0 - defs[-1][3]) < 3 and 0 < y - defs[-1][4] < 16:
                defs[-1][2] += " " + out          # 두 줄로 넘어간 각주 본문 이어 붙이기
                defs[-1][4] = y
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
    out, skip, jump_cont = [], False, False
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
        if t.startswith(">>") or (jump_cont and re.fullmatch(r"[A-Z0-9/\- ]+", t)):
            # 페이지 안 바로가기 링크 (>> 일반 사양, >> DCP-T530DW/...)와 다음 줄로 넘어간 모델 목록
            jump_cont = t.endswith("/")
            continue
        jump_cont = False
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
    spec_carry, spec_scope_carry = [], [None]
    err_last = None   # 쪽을 넘어가는 오류 메시지를 이어 붙일 마지막 청크
    now = datetime.now(KST).isoformat(timespec="seconds")
    chunks = []
    for i, page in enumerate(pdf):
        pno = i + 1
        if pno <= off or pno == len(pdf):  # 표지·목차·판권
            continue
        raw_lines, marks, _ = info[i]
        texts = [x[1] for x in raw_lines]
        new_crumb = next((t for t in texts[:3] if t.startswith("Home >")), None)
        crumb_tail = None
        if new_crumb:  # 새 토픽 시작
            # v1.7: 경로가 길어 둘째 줄로 넘어간 경우('…에서 사' + '진 인쇄 > …') 이어 붙이고 본문에서 뺀다
            ci = texts.index(new_crumb)
            if ci + 1 < len(raw_lines) and raw_lines[ci + 1][0] - raw_lines[ci][0] <= 14 and len(new_crumb) >= 40 \
                    and not raw_lines[ci + 1][2] and not texts[ci + 1].startswith("관련 모델"):
                crumb_tail = (raw_lines[ci + 1][0], texts[ci + 1])
                a, b = new_crumb[-1], crumb_tail[1][0]
                same = (re.match(r"[가-힣]", a) and re.match(r"[가-힣]", b) and not re.match(END_SYL, a)) \
                    or (re.match(r"[A-Za-z]", a) and re.match(r"[A-Za-z]", b))   # '…용지에' + '인쇄' 는 띄움
                new_crumb = new_crumb + ("" if same else " ") + crumb_tail[1]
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
        if crumb_tail:
            body = [x for x in body if not (abs(x[0] - crumb_tail[0]) < 1 and x[1] == crumb_tail[1])]
        rows = []
        if crumb.startswith("부록 > 사양") and doc_id in SPEC_ROW_DOCS:   # 사양표: 표 안 줄은 행 단위 청크로, 표 밖 줄(소제목·참고·각주)은 기존 방식
            # 소제목별 적용 범위 ('이 기능은 MFC 모델에서 사용할 수 있습니다') → 그 소제목 아래 행에 적용
            marks_sub = []
            for y, t, is_sub in raw_lines:
                if is_sub:
                    marks_sub.append([y, None])
                elif marks_sub and marks_sub[-1][1] is None:
                    sc = section_scope(t, doc_targets)
                    if sc is not None:
                        marks_sub[-1][1] = sc
            def scope_at(y, _m=marks_sub):
                above = [sc for yy, sc in _m if yy <= y]
                if above:
                    return above[-1]
                return spec_scope_carry[0]
            rows, rects, spec_carry = table_rows(page, page.get_text("rawdict")["blocks"], doc_targets,
                                                 spec_carry, scope_at)
            if marks_sub:
                spec_scope_carry[0] = marks_sub[-1][1]
            if not rects:   # 표를 못 찾은 쪽 → 이어받던 항목 이름은 더 이상 믿을 수 없음
                spec_carry = []
            body = [x for x in body if x[2] or not any(r[1] - 1 <= x[0] <= r[3] + 1 for r in rects)]
        errs = []
        if crumb.startswith("문제 해결 > 오류 및 유지보수 메시지") and doc_id in ERROR_ROW_DOCS:
            # v1.7: 3칸 표(오류 메시지|원인|조치)를 메시지 하나 = 청크 하나로. 800자 자르기에서 메시지가 쪼개지던 문제
            errs, erects = error_rows(page, page.get_text("rawdict")["blocks"])
            body = [x for x in body if x[2] or not any(r[1] - 1 <= x[0] <= r[3] + 1 for r in erects)]
        if (sum(len(x[1]) for x in body) < 20 or is_index_page(body)) and not rows and not errs:
            continue
        k = 0
        # 두 줄로 넘어간 소제목(예: 'DCP-T530DW/…/DCP-T735DW/' + 'DCP-T830DW/DCP-T835DW')은 한 소제목으로 합친다 (v1.7)
        # → 다음 쪽으로 이어받을 때 둘째 줄만 남아 적용 모델이 줄어들던 문제 (오류 메시지 표 298~301p)
        subs_on_page = []
        for j, x in enumerate(body):
            if x[2]:
                if j and body[j - 1][2] and subs_on_page:
                    subs_on_page[-1] = (subs_on_page[-1][0], subs_on_page[-1][1] + x[1])
                else:
                    subs_on_page.append((x[0], x[1]))
        page_start_sub = sub
        for grp in split(body, MAX_CHARS - len(crumb) - len(related_line) - 30) if sum(len(x[1]) for x in body) >= 20 else []:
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
            if len(text.replace(title, "", 1).strip()) < 15:   # 제목만 남은 빈 조각
                continue
            k += 1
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
        for r in rows:   # 사양표 행 청크
            if r["restricted"] and not r["models"]:
                continue   # 대상 외 모델에만 적용되는 행은 버림 (C 레이저 행과 같은 규칙)
            above = [t for y, t in subs_on_page if y <= r["y"]]
            rsub = above[-1] if above else page_start_sub
            if "컴퓨터 요구 사항" in (rsub or "") or "컴퓨터 요구 사항" in crumb:
                continue   # v1.7: 칸마다 글자가 쪼개져 깨진 행만 나옴 → 제외 (C 레이저 628~629p와 같은 처리)
            path = crumb + (f" > {rsub}" if rsub else "")
            line = (" > ".join(r["labels"]) + ": " if r["labels"] else "(앞 쪽 표에서 이어지는 값) ") + r["value"]
            notes, related = [], []
            for n in sorted({int(x) for x in re.findall(r"\[각주(\d)\]", line)}):
                j, d = footnote_lookup(info, i, n, r["y"])
                if d:
                    notes.append(f"각주{n}" + ("" if j == i else f"(PDF {j + 1}쪽)") + f": {d}")
                    if j != i and (j + 1) not in related:
                        related.append(j + 1)
            k += 1
            chunks.append({
                "document_id": doc_id, "chunk_id": f"{doc_id}#p{pno}#{k:02d}", "document_type": "manual",
                "title": rsub or (crumb.split(">")[-1].strip() if crumb else ""), "section": path or None,
                "content": f"[{path}]\n{line}" + ("\n" + "\n".join(notes) if notes else ""),
                # applicable_models는 문서 단위(그 PDF 대상 5개)로 둔다: 모델 필터가 '지원 목록에 없음' 근거 행을
                # 지워 버리지 않게. 행이 실제로 적용되는 모델은 row_models에 따로 기록 (B 필터·C 프롬프트에서 활용)
                "applicable_models": doc_targets, "row_models": r["models"],
                "source_pdf_page": pno, "printed_page": printed,
                "related_pdf_pages": related, "source_url": URLS.get(doc_id), "version": VERSIONS.get(doc_id),
                "collected_at": now, "data_version": DATA_VERSION, "chunk_type": "table_row",
                "_item": (rsub, re.sub(r"\[각주\d\]", "", " > ".join(r["labels"]))), "_restricted": r["restricted"],
            })
        for e in errs:   # 오류 메시지 청크
            pairs = "\n".join((f"원인: {c}\n" if c else "") + (f"조치: {a}" if a else "") for c, a in e["pairs"]).strip()
            if e["cont"]:
                if err_last is not None and pairs:   # 앞 쪽 마지막 메시지에 이어 붙임
                    c0, a0 = e["pairs"][0]
                    if not c0 and a0:   # 조치 칸만 이어지는 경우 → 앞 조치 문장에 바로 붙임 ('재설정합니' + '다.')
                        joiner = "" if re.search(r"[가-힣]$", err_last["content"]) and re.match(r"[가-힣]", a0) else " "
                        rest = "\n".join((f"원인: {c}\n" if c else "") + (f"조치: {a}" if a else "") for c, a in e["pairs"][1:]).strip()
                        err_last["content"] += joiner + a0 + ("\n" + rest if rest else "")
                    else:
                        err_last["content"] += "\n" + pairs
                    if pno not in err_last["related_pdf_pages"]:
                        err_last["related_pdf_pages"].append(pno)
                continue
            above = [t for y, t in subs_on_page if y <= e["y"]]
            rsub = above[-1] if above else page_start_sub
            sub_models = set(MODEL_RE.findall(rsub or ""))
            models = [m for m in applicable if m in sub_models] if sub_models else applicable
            if not models:
                continue   # 대상 외 모델 전용 표
            path = crumb + (f" > {rsub}" if rsub else "")
            k += 1
            err_last = {
                "document_id": doc_id, "chunk_id": f"{doc_id}#p{pno}#{k:02d}", "document_type": "manual",
                "title": e["msg"], "section": path,
                "content": f"[{path}]\n오류 메시지: {e['msg']}\n{pairs}",
                "applicable_models": models, "source_pdf_page": pno, "printed_page": printed,
                "related_pdf_pages": [], "source_url": URLS.get(doc_id), "version": VERSIONS.get(doc_id),
                "collected_at": now, "data_version": DATA_VERSION, "chunk_type": "error_message",
            }
            chunks.append(err_last)
        if subs_on_page:   # 다음 쪽으로 넘어가는 표의 소제목 이어받기
            sub = subs_on_page[-1][1]
    add_scope_lines(chunks, doc_targets)
    return chunks


FAMILY = {"MAN-INKJET-CVT830": "잉크젯", "MAN-LASER-CVL2508": "레이저"}

# v1.7: 사양표 항목 이름 ↔ 사용자가 쓰는 말 (BM25·임베딩이 정답 행을 찾게). 정답 값은 넣지 않고 '같은 뜻의 말'만.
# 예) 질문 "프린터 방식" ↔ 표 "프린터 유형", 질문 "유선 LAN" ↔ 표 "LAN"
ALIASES = [
    ("프린터 유형", "프린터 방식, 프린터 종류, 인쇄 방식"),
    ("프린트 헤드", "헤드, 노즐"),
    ("메모리 용량", "메모리, 내장 메모리, RAM"),
    ("액정 크리스탈 디스플레이", "LCD, 화면, 디스플레이, 액정"),
    ("전원", "전압, 전원 사양"),
    ("소비 전력", "소비전력, 전력 소비, 대기 전력, 절전 전력"),
    ("무게", "중량, 본체 무게"),
    ("소음 레벨", "소음, 소리 크기, 데시벨"),
    ("온도", "작동 온도, 사용 환경 온도"),
    ("습도", "작동 습도, 사용 환경 습도"),
    ("자동 문서 공급장치", "ADF, 자동 원고 급지, 문서 급지"),
    ("ADF 너비", "ADF 문서 폭, 자동 문서 공급장치 문서 크기"),
    ("ADF 길이", "ADF 문서 길이, 자동 문서 공급장치 문서 크기"),
    ("스캐너 유리", "평판, 원고대, 유리면"),
    ("용지함", "용지 트레이, 급지함"),
    ("최대 용지 용량", "적재량, 몇 장, 몇 매, 용지 매수"),
    ("다용도 용지함", "MP 트레이, 다목적 용지함, 다용도 트레이"),
    ("수동 급지 슬롯", "수동 급지, 수동 공급"),
    ("용지 출력", "출력 용지함, 배출 매수"),
    ("호환성", "팩스 규격"),
    ("모뎀 속도", "팩스 전송 속도"),
    ("주소록", "단축 다이얼, 전화번호 저장 개수"),
    ("동보 전송", "여러 곳 동시 전송, 일괄 전송"),
    ("자동 재다이얼", "재다이얼, 다시 걸기"),
    ("메모리 전송", "메모리 저장 팩스 매수"),
    ("용지 부족 수신", "용지 없을 때 수신, 메모리 수신"),
    ("다중 복사", "여러 부 복사, 복사 매수"),
    ("확대/축소", "배율, 확대 축소 비율"),
    ("해상도", "dpi, Resolution"),
    ("Resolution", "해상도, dpi"),
    ("호환 가능 미디어", "USB 메모리, USB 플래시 드라이브, 외부 저장 장치"),
    ("파일 형식", "지원 포맷, 파일 포맷"),
    ("TWAIN", "스캐너 드라이버"),
    ("WIA", "스캐너 드라이버"),
    ("색 심도", "비트 심도, 컬러 비트"),
    ("회색조", "그레이스케일"),
    ("인쇄 폭", "인쇄 너비, 인쇄 가능 폭"),
    ("복사 너비", "복사 폭"),
    ("스캔 너비", "스캔 폭"),
    ("테두리 없음", "무테 인쇄, 여백 없는 인쇄, 보더리스"),
    ("자동 양면 인쇄", "양면 인쇄, 2-sided, 듀플렉스"),
    ("인쇄 속도", "ppm, 분당 인쇄 매수"),
    ("USB", "USB 연결, USB 케이블"),
    ("무선 LAN", "Wi-Fi, 와이파이, 무선 네트워크, WLAN"),
    ("LAN", "유선 LAN, 이더넷, 유선 네트워크, 랜선, 네트워크 케이블"),
    ("네트워크 보안", "보안 프로토콜, SSL, TLS"),
    ("WPS", "무선 간편 설정"),
]


def alias_line(label):
    """항목 이름에 맞는 동의어 줄. '무선 LAN'에 걸리면 그 안의 'LAN'은 빼는 식으로 더 긴 이름을 우선."""
    hit = [(k, v) for k, v in ALIASES if k in label]
    hit = [(k, v) for k, v in hit
           if not any(k != k2 and k in k2 and label.count(k) == label.count(k2) for k2, _ in hit)]
    words = []
    for _, v in hit:
        for w in v.split(", "):
            if w not in label and w not in words:
                words.append(w)
    return f"관련 검색어: {', '.join(words)}" if words else ""


def add_scope_lines(chunks, doc_targets):
    """사양표 행 청크 본문에 적용 범위 줄을 넣는다 (LLM이 row_models를 직접 보게 — C 레이저 행과 같은 문구).
    '목록에 없는 대상 모델'은 같은 항목의 모든 행(예: 단면 인쇄 28/30/34ppm 묶음)을 합쳐서 계산한다
    → 일부 행만 검색돼도 '목록에 없음'으로 잘못 답하지 않게."""
    rows = [c for c in chunks if c.get("chunk_type") == "table_row"]
    # v1.7: 쪽 끝에서 잘린 항목 이름의 모델 목록('수동 급지 슬롯 (DCP-T530DW/ … DCP-T536DW/')을
    # 다음 쪽에서 완성된 같은 항목 이름('… DCP-T735DW)')으로 채운다 → 459p 행이 '구분 없음'으로 나오던 문제
    for c in rows:
        lab = c["_item"][1]
        if lab.count("(") <= lab.count(")"):
            continue
        cut = lab.rfind("(")
        head, part = lab[:cut], re.sub(r"\s+", "", lab[cut:].split(" > ")[0])
        for o in rows:
            ol = o["_item"][1]
            if o is c or not ol.startswith(head) or ol.count("(") != ol.count(")"):
                continue
            full = ol[cut:ol.find(")", cut) + 1]
            if re.sub(r"\s+", "", full).startswith(part):
                models = set(MODEL_RE.findall(full))
                c["row_models"] = [m for m in c["row_models"] if m in models]
                c["_restricted"] = True
                break
    union = {}
    for c in rows:
        union.setdefault(c["_item"], set()).update(c["row_models"])
    for c in rows:
        fam = FAMILY.get(c["document_id"], "")
        if c["_restricted"]:
            missing = [m for m in doc_targets if m not in union[c["_item"]]]
            scope = (f"이 값의 적용 모델(대상 모델 중): {', '.join(c['row_models'])}\n"
                     f"이 항목의 적용 모델 목록에 없는 대상 {fam} 모델: {', '.join(missing) or '없음'}")
        else:
            # '공통'이라고 단정하면 각주 조건('ADF 모델에만 해당')을 무시한 오답이 나옴 → 중립 문구 (C 레이저 v3와 동일)
            scope = "이 행에는 모델별 구분 표기가 없음 (적용 조건은 각주 참고)"
        # 순서: [절 경로] → 항목: 값 → 적용 범위 줄 → 각주
        # 범위 줄을 맨 앞에 두면 모든 행이 비슷한 모델 코드 문장으로 시작해 임베딩에서 항목 이름('LAN')이 묻힘 (Q04 하락 원인)
        lines = c["content"].split("\n")
        head, body = lines[0], lines[1:]
        k = next((i for i, l in enumerate(body) if re.match(r"각주\d", l)), len(body))
        al = alias_line(c["_item"][1])   # v1.7: 항목: 값 바로 뒤에 동의어 줄
        c["content"] = "\n".join([head] + body[:k] + ([al] if al else []) + [scope] + body[k:])
        del c["_item"], c["_restricted"]


def check(chunks, label):
    """통합 검사: chunk_id 유일, 문서 ID, 대상 모델, 빈 본문, 페이지 정수"""
    docs = set(SCOPE["page_offset"])
    ids = [c["chunk_id"] for c in chunks]
    dup = len(ids) - len(set(ids))
    bad = [c["chunk_id"] for c in chunks
           if c.get("document_id") not in docs or not str(c.get("content", "")).strip()
           or not set(c.get("applicable_models") or []) <= set(TARGETS)
           or not isinstance(c.get("source_pdf_page"), int)]
    assert dup == 0 and not bad, f"{label}: 중복 {dup}개, 이상 {bad[:5]}"


def main(out=ROOT / "data/processed/chunks.jsonl"):
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    inkjet = [c for d in A_DOCS for c in chunk_doc(d)]
    check(inkjet, "잉크젯")
    ink_file = out.parent / "chunks_inkjet.jsonl"
    ink_file.write_text("".join(json.dumps(c, ensure_ascii=False) + "\n" for c in inkjet), encoding="utf-8")
    laser = []
    if LASER_FILE.exists():   # C 결과물을 이어 붙여 B에게 줄 단일 파일을 만든다
        laser = [json.loads(l) for l in LASER_FILE.read_text(encoding="utf-8").splitlines() if l.strip()]
        assert all(c["document_id"] == "MAN-LASER-CVL2508" for c in laser), "chunks_laser.jsonl에 레이저 외 문서"
    else:
        print(f"⚠️ {LASER_FILE.name} 없음 → 잉크젯만 저장 (C: python src/laser_chunking.py)")
    from qsg_chunking import QSG_DOCS, chunk_qsg   # v1.8: 빠른 설정 가이드 2종 (A)
    qsg = []
    for d in QSG_DOCS:
        if (ROOT / f"data/raw/{d}.pdf").exists():
            qsg += chunk_qsg(d)
        else:
            print(f"⚠️ data/raw/{d}.pdf 없음 → 빠른 설정 가이드 제외 (공지 Day-2 링크에서 받아 저장)")
    check(qsg, "빠른 설정 가이드") if qsg else None
    allc = inkjet + laser + qsg
    check(allc, "통합")
    with out.open("w", encoding="utf-8") as f:
        for c in allc:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")
    lens = sorted(len(c["content"]) for c in allc)
    meta = {   # B 인계용: 생성 시각·청크 수·스키마 버전 (노션 Day 2)
        "generated_at": datetime.now(KST).isoformat(timespec="seconds"),
        "data_version": {"MAN-INKJET-CVT830": DATA_VERSION,
                         "MAN-LASER-CVL2508": sorted({c.get("data_version") for c in laser}) or None,
                         **{d: DATA_VERSION for d in sorted({c["document_id"] for c in qsg})}},
        "schema": "docs/interfaces.md A→B 청크 v1",
        "chunker": {"MAN-INKJET-CVT830": "src/chunking.py (A)", "MAN-LASER-CVL2508": "src/laser_chunking.py (C)",
                    "QSG-INKJET-CVT830": "src/qsg_chunking.py (A)", "QSG-LASER-CVL2480": "src/qsg_chunking.py (A)"},
        "params": {"max_chars": MAX_CHARS, "overlap_lines": OVERLAP_LINES, "min_tail_chars": MIN_CHARS},
        "chunk_count": len(allc),
        "by_document": {d: sum(c["document_id"] == d for c in allc) for d in DOCS},
        "by_chunk_type": {t: sum((c.get("chunk_type") or "section") == t for c in allc)
                          for t in sorted({c.get("chunk_type") or "section" for c in allc})},
        "avg_chars": sum(lens) // len(lens),
        "max_chars_actual": lens[-1],
        "under_150_chars": sum(n < 150 for n in lens),
        "with_related_pdf_pages": sum(bool(c.get("related_pdf_pages")) for c in allc),
        "empty_applicable_models": sum(not c["applicable_models"] for c in allc),
        "source_sha256": {d["document_id"]: d["sha256"] for d in MANIFEST["documents"]},
    }
    out.with_suffix(".meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"잉크젯 {len(inkjet)} + 레이저 {len(laser)} + 빠른 설정 가이드 {len(qsg)} = {len(allc)} chunks → {out} (+ {ink_file.name}, {out.with_suffix('.meta.json').name})")


if __name__ == "__main__":
    main(*sys.argv[1:])
