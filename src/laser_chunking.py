"""C / 레이저 설명서(MAN-LASER-CVL2508, 633p) 전용 청킹.

A의 src/chunking.py(잉크젯·공통)는 수정하지 않고 가져다 쓴다:
  1) A의 chunk_doc()로 절·800자 단위 청크를 만든다 (각주·절 경로·모델별 블록 처리 포함).
  2) 레이저만의 처리:
     - 대상 모델이 0개인 청크(MFC-L2920DW 전용 절 등)는 버린다 → 모델명 없는 질문의 전체 검색에 섞이지 않게.
     - 사양표(부록 > 사양, 622~629p)를 **행 단위 사실 청크**로 추가한다.
       표의 행마다 (항목, 그 행의 모델 목록, 값)을 뽑고, 대상 모델이 하나도 없는 행은 버린다.
       "이 항목의 적용 모델 목록에 없는 대상 모델"도 적어서 '지원 목록에 없음' 질문에 답할 수 있게 한다.

실행: python src/laser_chunking.py  → data/processed/chunks_laser.jsonl
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import pymupdf  # noqa: E402

import chunking as A  # noqa: E402  (A 소유 — 수정 금지, 함수만 사용)

DOC = "MAN-LASER-CVL2508"
# v2: 각주 원문 첨부, v3: 모델 구분 없는 행을 "공통"이라 쓰지 않음
# 절 청크는 A의 chunk_doc()로 만들어서 A 버전이 바뀌면 레이저 내용도 바뀜 → A 버전을 붙여 표시 (예: c_laser_v3+a_chunk800_v1.7)
DATA_VERSION = f"c_laser_v3+{A.DATA_VERSION}"
SPEC_PAGES = range(622, 628)  # Home > 부록 > 사양 (628~629 컴퓨터 요구 사항 표는 글자가 칸마다 쪼개져 제외 — 절 청크로만)
MODEL_RE = re.compile(r"(?:DCP|MFC|HL)-[TL]\d{3,4}[A-Z]{0,4}")
LABEL_X = 100    # 이보다 왼쪽 = 표의 항목(레이블) 열
BODY_SIZE = 9.0  # 이보다 작은 글자 = 각주 본문·쪽번호


def targets():
    """대상 10개 코드. model_catalog.json이 리스트든 dict(target_models)든 읽는다."""
    cat = json.loads((ROOT / "config/model_catalog.json").read_text(encoding="utf-8"))
    if isinstance(cat, dict):
        cat = [m["product_code"] if isinstance(m, dict) else m for m in cat.get("target_models", [])]
    return cat


TARGETS = targets()
LASER = [m for m in TARGETS if "-L" in m]


def page_rows(page):
    """(y, x, size, text) 줄 목록. 같은 줄의 span은 합친다."""
    rows = []
    for b in page.get_text("dict")["blocks"]:
        for l in b.get("lines", []):
            t = "".join(s["text"] for s in l["spans"]).strip()
            if t:
                rows.append((round(l["bbox"][1], 1), l["bbox"][0], l["spans"][0]["size"], t))
    return sorted(rows)


MODEL_OPEN = re.compile(r"\((?=[^)]*(?:DCP|MFC|HL)-)")  # '(모델/...' 시작


def cell_lines(page, cell):
    """표 칸 안의 글자를 원문 그대로 (find_tables의 extract는 'MFC-L2805DW'를 'MFC L2805DW'로 깨뜨림)."""
    if cell is None:
        return None
    lines = [l.strip() for l in page.get_text("text", clip=pymupdf.Rect(cell)).splitlines()]
    return [l for l in lines if l and l != "•"]


def split_models(lines):
    """칸의 줄들을 [앞부분(모델 목록 앞 글자), [(모델들, 값 줄들), ...]]로 나눈다.
    모델 목록은 '/'로 끝나면 다음 줄로 이어지고 ')'로 닫힌다. '양면 인쇄 수신(MFC-.../' 처럼 글자 뒤에 붙기도 한다."""
    head, groups, i = [], [], 0
    while i < len(lines):
        t = lines[i]
        m = MODEL_OPEN.search(t)
        if m:
            before, text = t[:m.start()].strip(), t[m.start():]
            while ")" not in text and i + 1 < len(lines):
                i += 1
                text += lines[i]
            close = text.index(")")
            if before:
                head.append(before)
            groups.append((MODEL_RE.findall(text[:close]), [text[close + 1:].strip()] if text[close + 1:].strip() else []))
        elif groups:
            groups[-1][1].append(t)
        else:
            head.append(t)
        i += 1
    return head, groups


def label_text(parts):
    """'인쇄 속도 1 2' · '음압 5' → 각주 번호 떼고 ' > '로 잇기."""
    out = []
    for p in parts:
        p = re.sub(r"(?:\s\d)+\s*$", "", " ".join(p)).strip()
        if p and p not in out:
            out.append(p)
    return " > ".join(out)


def headings(page):
    """(y, 제목) — 사양표 절 제목('프린터 사양')은 12.5pt."""
    return [(y, t) for y, x, s, t in page_rows(page) if 12.0 <= s <= 13.0]


FOOTNOTE = re.compile(r"(?<=\S)((?:\s[1-9])+)\s*$")  # 줄 끝 각주 번호: '인쇄 속도 1 2', '…(ADF에서) 1'


def footnote_nums(lines):
    out = []
    for t in lines or []:
        m = FOOTNOTE.search(t)
        if m:
            out += [int(n) for n in m.group(1).split()]
    return out


def row_facts(section, carry, value, pno, y=0.0):
    """한 행(항목 칸들 + 값 칸) → 사실 목록. 항목 칸의 각주 번호는 그 행의 모든 사실에, 값 칸의 번호는 그 묶음에 붙인다."""
    label_parts, label_models, label_notes = [], [], []
    for c in carry:
        if c:
            label_notes += footnote_nums(c)
            head, groups = split_models(c)
            label_parts.append(head)
            for ms, _ in groups:
                label_models += ms
    head, groups = split_models(value)
    item = label_text(label_parts)
    base = {"section": section, "item": item, "page": pno, "y": y}
    if groups:
        return [{**base, "models": ms, "values": head + vals, "notes": label_notes + footnote_nums(head + vals)}
                for ms, vals in groups]
    return [{**base, "models": label_models or list(LASER), "values": head, "common": not label_models,
             "notes": label_notes + footnote_nums(head)}]


def borderless_rows(page, bounds):
    """테두리가 끊겨 find_tables()가 못 찾는 쪽(623p): 앞 쪽 표의 열 위치로 줄을 칸에 나눠 행을 다시 만든다.
    → (윗쪽 행 이어짐 값, [(항목 칸들, 값 줄들), ...])"""
    lines = [(y, x, t) for y, x, s, t in page_rows(page)
             if s >= BODY_SIZE and not t.startswith("Home >") and not (t.isdigit() and x > 450) and t != "•"
             and not re.fullmatch(r"\*+", t)]  # 그림 속 치수 표시(*, **)는 버림
    col = lambda x: max([i for i, b in enumerate(bounds) if x >= b - 3] or [0])
    nlab = len(bounds) - 1
    carry, rows, top, cur = [None] * nlab, [], [], None
    first_label_y = min((y for y, x, t in lines if 0 < col(x) < nlab), default=None)  # 첫 하위 항목 줄
    in_models = False  # 항목 칸의 모델 목록이 다음 줄로 이어지는 중
    for y, x, t in lines:
        c = col(x)
        if c < nlab:
            if first_label_y is not None and y < first_label_y and c == 0:
                carry[0] = (carry[0] or []) + [t]  # 쪽 맨 위에 되풀이된 큰 항목 ('소비 전력 (평균)') — 부모 이름으로만
                continue
            is_models = t.startswith("(") and bool(MODEL_RE.search(t))
            if in_models or (t.startswith("(") and not is_models and cur is not None):
                # 모델 목록의 이어지는 줄, 또는 '(저소음 모드)' 같은 바로 윗 항목의 꾸밈말 → 현재 행 이름에 붙임
                carry[c] = (carry[c] or []) + [t]
                cur[0][c] = list(carry[c])
                in_models = in_models and not t.rstrip().endswith(")")
                continue
            if is_models:  # 항목 칸의 모델 목록('무게' 아래 '(HL-L2464DW/...)') → 같은 부모로 새 행
                parent = [p for p in (carry[c] or []) if not (p.startswith("(") and MODEL_RE.search(p))][:1]
                carry[c] = parent + [t]
                carry[c + 1:] = [None] * (nlab - c - 1)
                cur = ([list(x) if x else None for x in carry], [])
                rows.append(cur)
                in_models = not t.rstrip().endswith(")")
                continue
            label_has_models = cur is not None and any(
                p.startswith("(") and MODEL_RE.search(p) for p in (cur[0][c] or []))
            if cur is None or cur[1] or label_has_models:  # 값이 이미 붙었거나 모델 목록 뒤의 새 항목이면 새 행
                carry[c] = [t]
                carry[c + 1:] = [None] * (nlab - c - 1)
                cur = ([list(x) if x else None for x in carry], [])
                rows.append(cur)
            else:  # 여러 줄로 된 항목 이름
                carry[c] = (carry[c] or []) + [t]
                cur[0][c] = list(carry[c])
        elif cur is None:
            top.append(t)
        else:
            cur[1].append(t)
    return top, rows


def spec_facts(pdf, pages):
    """사양표 쪽들에서 표의 행마다 (절, 항목, 모델 목록, 값) 사실을 뽑는다.

    - 칸 경계는 find_tables(), 글자는 칸 영역을 잘라 원문으로 읽는다.
    - 왼쪽 칸(항목)이 비어 있으면(병합 칸) 윗행 값을 이어받는다.
    - 값 칸 안의 '(모델/...)'가 모델별 하위 행을 연다. 항목 칸에 모델 목록이 붙은 경우(ADF)도 있다.
    - 모델 목록이 없는 행 = 이 설명서의 모든 모델 공통.
    - 쪽이 바뀌며 끊긴 행(값만 다음 쪽 맨 위에 있음)은 앞 사실에 이어 붙인다.
    """
    facts, section, bounds = [], "", None
    for pno in pages:
        page = pdf[pno - 1]
        heads = headings(page)
        tables = page.find_tables().tables
        if not tables and bounds:
            top, rows = borderless_rows(page, bounds)
            if top and facts and not facts[-1]["values"]:
                facts[-1]["values"] = top
                facts[-1]["notes"] = facts[-1].get("notes", []) + footnote_nums(top)
            for carry, vals in rows:
                if vals:
                    facts += row_facts(section, carry, vals, pno)
            continue
        for tb in tables:
            above = [t for y, t in heads if y < tb.bbox[1]]
            if above:
                section = above[-1]
            if tb.rows:  # 열마다 가장 왼쪽 칸 위치 (병합 칸은 None이라 행 하나로는 열이 빠짐)
                bounds = [min((r.cells[j][0] for r in tb.rows if r.cells[j]), default=None) for j in range(tb.col_count)]
                bounds = [b for b in bounds if b is not None]
            carry = [None] * (tb.col_count - 1)
            for r, row in enumerate(tb.rows):
                cells = [cell_lines(page, c) for c in row.cells]
                value = cells[-1]
                for j, c in enumerate(cells[:-1]):  # 병합된 항목 칸은 윗행 값을 이어받음
                    if c is not None:
                        carry[j] = c
                        carry[j + 1:] = [None] * (len(carry) - j - 1)
                if not value:
                    continue
                if r == 0 and not any(carry) and facts:  # 앞 쪽에서 넘어온 행의 나머지 값
                    facts[-1]["values"] += value
                    continue
                facts += row_facts(section, carry, value, pno, y=row.bbox[1])
    for f in facts:  # 값 끝 각주 번호는 떼고(본문은 아래 각주 줄로 따로 붙임)
        f["values"] = [FOOTNOTE.sub("", v).strip() for v in f["values"]]
    return facts


def footnote_lines(f, info):
    """A의 footnote_lookup()으로 각주 원문 찾기 (같은 쪽 행 아래 → 다음 3쪽). → (줄 목록, 다른 쪽 번호들)"""
    lines, related = [], []
    for n in sorted(set(f.get("notes", []))):
        j, d = A.footnote_lookup(info, f["page"] - 1, n, f.get("y", 0.0))
        if d:
            where = "" if j == f["page"] - 1 else f"(PDF {j + 1}쪽)"
            lines.append(f"각주{n}{where}: {d}")
            if j != f["page"] - 1 and (j + 1) not in related:
                related.append(j + 1)
    return lines, related


def fact_chunk(f, k, crumb, item_models, info):
    """item_models = 같은 항목(절+항목 이름)의 모든 행에 나온 모델. '목록에 없음'은 행이 아니라 **항목 전체** 기준.
    (예: 단면 인쇄 속도는 28/30/34ppm 세 행으로 나뉘어 5개 모델이 다 있음 → 어느 행에도 '목록에 없음'을 쓰면 안 됨)"""
    rows_targets = [m for m in LASER if m in f["models"]]
    missing = [m for m in LASER if m not in item_models]
    item = f["item"]
    path = f"{crumb} > {f['section']}" + (f" > {item}" if item else "")
    if f.get("common"):
        # 모델 목록이 없는 행. '모든 모델에 적용'이라고 쓰면 안 됨 — 'ADF 폭'처럼 각주로 'ADF 모델에만 해당'인 행이 있고,
        # 그걸 'L2605DW도 ADF 지원'으로 읽은 오답이 나옴 (Q09). 구분 표기가 없다는 사실만 적는다.
        scope = "이 행에는 모델별 구분 표기가 없음 (적용 조건은 아래 각주와 같은 절의 다른 항목 참고)\n"
    elif missing:
        scope = (f"이 값의 적용 모델(대상 모델 중): {', '.join(rows_targets)}\n"
                 f"이 항목의 적용 모델 목록에 없는 대상 레이저 모델: {', '.join(missing)}\n")
    else:  # 다른 모델은 같은 항목의 다른 행에 다른 값으로 있음
        others = [m for m in LASER if m not in rows_targets]
        scope = (f"이 값의 적용 모델(대상 모델 중): {', '.join(rows_targets)}\n"
                 + (f"({', '.join(others)}의 값은 같은 항목의 다른 행에 따로 기재)\n" if others else ""))
    notes, related = footnote_lines(f, info)  # 각주 조건 (#31 리뷰: 'ADF 모델만 해당', '단면 인쇄용 ISO/IEC 24734')
    content = f"[{path}]\n" + scope + "\n".join(f["values"] + notes)
    return {
        "document_id": DOC,
        "chunk_id": f"{DOC}#p{f['page']}#f{k:02d}",
        "document_type": "manual",
        "title": f"{f['section']} — {item}" if item else f["section"],
        "section": path,
        "content": content,
        # 적용 모델 = 레이저 대상 5개 전체: '목록에 없음' 질문(예: L2605DW ADF)도 이 사실을 찾을 수 있게
        "applicable_models": list(LASER),
        "row_models": rows_targets,  # 그 행이 실제로 적용되는 대상 모델 (A의 spec_rows.py와 같은 필드명)
        "source_pdf_page": f["page"],
        "printed_page": f["page"] - A.SCOPE["page_offset"][DOC],
        "related_pdf_pages": related,
        "source_url": A.URLS.get(DOC),
        "version": A.VERSIONS.get(DOC),
        "data_version": DATA_VERSION,
        "chunk_type": "table_row",  # A의 spec_rows.py와 같은 값
    }


def build():
    A.TARGETS = TARGETS  # A 모듈은 리스트 형식 카탈로그를 기대 — 파일 형식과 무관하게 맞춰 준다
    base = A.chunk_doc(DOC)
    # A v1.3부터 chunk_doc()이 사양표 행(table_row)도 만든다 → 레이저 사양표 행은 이 파일(C)이 맡으므로 A 것은 빼서 중복 방지
    a_rows = [c for c in base if c.get("chunk_type") == "table_row"]
    base = [c for c in base if c.get("chunk_type") != "table_row"]
    kept = [c for c in base if c["applicable_models"]]
    for c in kept:
        c["data_version"] = DATA_VERSION
        c.setdefault("chunk_type", "section")
    pdf = pymupdf.open(ROOT / f"data/raw/{DOC}.pdf")
    raw = spec_facts(pdf, SPEC_PAGES)
    # A의 page_lines()로 각주 정의를 읽는다 (사양표 쪽 + 각주가 넘어갈 수 있는 다음 3쪽만)
    info = [([], [], [])] * len(pdf)
    for p in range(SPEC_PAGES.start, min(SPEC_PAGES.stop + 3, len(pdf) + 1)):
        info[p - 1] = A.page_lines(pdf[p - 1])
    item_models = {}  # (절, 항목) → 그 항목의 모든 행에 나온 모델
    for f in raw:
        item_models.setdefault((f["section"], f["item"]), set()).update(f["models"])
    facts, k = [], 0
    for f in raw:
        if any(v.startswith("*") for v in f["values"]) or f["values"] == ["단위: mm"]:
            continue  # 크기(치수)는 그림 속 *, **, *** 표시와 함께 봐야 해서 사실로는 안 만듦 (절 청크에 원문 있음)
        if f["values"] and any(m in LASER for m in f["models"]):  # 대상 모델이 하나도 없는 행은 버림
            k += 1
            facts.append(fact_chunk(f, k, "부록 > 사양", item_models[(f["section"], f["item"])], info))
    report = {"base_chunks": len(base), "replaced_a_table_rows": len(a_rows), "dropped_no_target": len(base) - len(kept),
              "section_chunks": len(kept), "spec_facts": len(facts)}
    return kept + facts, report


def main(out=ROOT / "data/processed/chunks_laser.jsonl"):
    chunks, report = build()
    ids = [c["chunk_id"] for c in chunks]
    assert len(ids) == len(set(ids)), "중복 chunk_id"
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(json.dumps(c, ensure_ascii=False) for c in chunks) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False), "→", out)


if __name__ == "__main__":
    main(*sys.argv[1:])
