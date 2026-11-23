"""A / 부록 사양표 → 행 단위 청크 + 행별 applicable_models (Day 2)

- find_tables()로 표의 행·칸 위치만 얻고, 칸 글자는 글자 좌표로 직접 모은다
  (table.extract()는 'MFC-L2805DW' → 'MFC L2805DW'처럼 글자가 깨짐).
- 세로로 합쳐진 칸(항목 이름)은 아래 행으로 이어받는다 → '용지 입력 > 다용도 용지함 > 최대 용지 용량'.
- 값 칸 안의 '• (모델들) 값' / '모델들 값' 묶음은 모델 묶음마다 따로 청크로 만든다.
- 적용 모델 = (항목 이름에 적힌 모델) ∩ (값 묶음에 적힌 모델) ∩ 대상 모델. 모델 표시가 없으면 그 PDF 대상 전체.
"""
import re

MODEL_RE = re.compile(r"(?:DCP|MFC|HL)-[TL]\d{3,4}[A-Z]{0,4}")
LEAD_MODELS = re.compile(r"^\(?\s*((?:(?:DCP|MFC|HL)-[TL]\d{3,4}[A-Z]{0,4}\s*/?\s*)+)\)?\s*")


HANGUL1 = re.compile(r"^[가-힣]$")


def glue_lines(lines):
    """좁은 항목 칸에서 단어 중간이 줄바꿈된 경우('용지 입' + '력') 공백 없이 잇는다 (v1.7, 항목 이름 전용).
    앞 줄 마지막 토큰이나 다음 줄 첫 토큰이 한글 한 글자일 때만 붙인다."""
    out = ""
    for ln in lines:
        if out and HANGUL1.match(out.split()[-1]) or (out and HANGUL1.match(ln.split()[0])):
            out += ln
        else:
            out += (" " if out else "") + ln
    return out


def cell_text(raw_blocks, rect, marks_out, glue=False):
    """rect 안 글자를 줄 순서대로 모은다. 위첨자: g/m² 는 ², 그 외 숫자는 [각주N]. glue=True: 항목 칸용 줄 잇기."""
    x0, y0, x1, y1 = rect
    lines = []
    for b in raw_blocks:
        for l in b.get("lines", []):
            ly = (l["bbox"][1] + l["bbox"][3]) / 2
            if not (y0 - 1 <= ly <= y1 + 1):
                continue
            out, prev = "", None
            for s in l["spans"]:
                sup = bool(s["flags"] & 1)
                buf = ""
                for ch in s["chars"]:
                    cx = (ch["bbox"][0] + ch["bbox"][2]) / 2
                    if not (x0 - 1 <= cx <= x1 + 1):
                        continue
                    if prev is not None and ch["bbox"][0] - prev > 4 and not (out + buf).endswith(" ") and ch["c"] != " ":
                        buf += " "
                    buf += ch["c"]
                    prev = ch["bbox"][2]
                if not buf:
                    continue
                t = buf.strip()
                if sup and re.fullmatch(r"\d( \d)*", t):
                    if out.rstrip().endswith(("g/m", "mm", "cm")) and t in ("2", "3"):
                        out = out.rstrip() + ("²" if t == "2" else "³")
                    else:
                        for n in map(int, t.split()):
                            out = out.rstrip() + f"[각주{n}]"
                            marks_out.append((n, l["bbox"][1]))
                else:
                    out += buf
            if out.strip():
                lines.append(out.strip())
    return (glue_lines(lines) if glue else " ".join(lines)).strip()


GROUP_START = re.compile(r"\s(?=\((?:DCP|MFC|HL)-[TL]\d)")   # 값 중간에서 '(모델/모델…)'로 새 묶음이 시작하는 곳


def split_value(value):
    """'• (A/B) 값1 • (C) 값2', '• A/B 값1 • C 값2', '(A/B) 값1 (C) 값2' → [(모델집합|None, 조각)]"""
    parts = []
    for p in re.split(r"(?:^|\s)•\s*", value):
        parts += [q.strip() for q in GROUP_START.split(p)]
    parts = [p for p in parts if p]
    if not parts:
        return [(None, value)]
    out = []
    for p in parts:
        m = LEAD_MODELS.match(p)
        if m and MODEL_RE.search(m.group(1)):
            out.append((set(MODEL_RE.findall(m.group(1))), p))
        else:
            out.append((None, p))
    # '값1 (A/B) 값2 (C/D)'처럼 모델 묶음이 값 '뒤에' 붙는 칸 (v1.7):
    # 그대로 두면 값이 한 칸씩 밀림(A → 값2, C → 빈 값). 마지막 조각이 모델 목록뿐이면 뒤 모델을 앞 값에 짝지운다
    if len(out) >= 2 and out[0][0] is None and all(m for m, _ in out[1:]):
        leads = [LEAD_MODELS.match(p).group(0).strip() for _, p in out[1:]]
        rests = [out[0][1]] + [p[LEAD_MODELS.match(p).end():].strip() for _, p in out[1:]]
        if not rests[-1]:
            return [(out[i + 1][0], f"{leads[i]} {rests[i]}") for i in range(len(out) - 1)]
    # 모델 없는 조각이 앞 모델 조각의 이어지는 내용이면(예: 'Letter 크기' 줄) 앞 조각에 붙인다
    merged = []
    for models, p in out:
        if models is None and merged and merged[-1][0] is not None and len(parts) > 1:
            merged[-1] = (merged[-1][0], merged[-1][1] + " " + p)
        else:
            merged.append((models, p))
    return merged


def section_scope(text, doc_targets):
    """소제목 아래 '이 기능은 MFC-T930DW/MFC-T935DW에서 사용할 수 있습니다' / 'MFC 모델에서' → 적용 모델 집합"""
    # '…에서 사용할 수 있습니다' / '…에 사용할 수 있습니다' 둘 다 (v1.7: 461p USB 사양은 '에')
    m = re.search(r"이 기능은 (.+?)(?:에서|에)\s*사용할 수 있습니다", text)
    if not m:
        return None
    codes = set(MODEL_RE.findall(m.group(1)))
    if codes:
        return {x for x in doc_targets if x in codes}
    fam = re.findall(r"\b(MFC|DCP|HL)\s*모델", m.group(1))
    if fam:
        return {x for x in doc_targets if x.split("-")[0] in fam}
    return None


def table_rows(page, raw_blocks, doc_targets, prev_carry=None, scope_at=None):
    """페이지의 표들을 행 레코드로: dict(labels, value, models, y, marks)
    prev_carry: 앞 쪽 마지막 표의 이어받는 항목 이름 (쪽을 넘어간 표). scope_at(y): 그 위치 소제목의 적용 모델 집합."""
    records, rects = [], []
    carry = list(prev_carry or [])
    first_table = True
    for t in page.find_tables().tables:
        rects.append(t.bbox)
        if not first_table:
            carry = []
        first_table = False
        for row in t.rows:
            marks = []
            texts = [cell_text(raw_blocks, c, marks) if c else None for c in row.cells]
            if not any(texts):
                continue
            # 마지막으로 글자가 있는 칸 = 값, 그 앞 칸들 = 항목 이름 (비어 있으면 위 행에서 이어받음)
            last = max(i for i, v in enumerate(texts) if v)
            for i in range(last):   # 항목 칸은 단어 중간 줄바꿈을 붙여서 다시 읽음 (각주 표시는 위에서 이미 모음)
                if texts[i]:
                    texts[i] = cell_text(raw_blocks, row.cells[i], [], glue=True)
            labels = []
            before = list(carry)   # 이 행을 읽기 전의 이어받기 값
            for i in range(last):
                v = texts[i]
                if v:
                    # 쪽을 넘어가며 잘린 항목 이름 이어 붙이기: 앞 쪽 '(DCP-T530DW/ …/' + 이 쪽 'DCP-T730DW/ DCP-T735DW)'
                    if i < len(before) and before[i].count("(") > before[i].count(")") and v.count(")") > v.count("("):
                        v = before[i] + " " + v
                    labels.append(v)
                    carry = carry[:i] + [v]
                elif i < len(carry) and row.cells[i] is None:
                    labels.append(carry[i])
            value = texts[last]
            if last == 0:      # 칸이 하나뿐인 행(제목 행 등)
                labels, value = [], texts[0]
            label_models = set()
            for lb in labels:
                # 쪽을 넘어가며 잘린 모델 목록('(DCP-T530DW/ …' 또는 '… DCP-T735DW)')은 불완전 → 범위 제한에 쓰지 않음
                if lb.count("(") != lb.count(")"):
                    continue
                label_models |= set(MODEL_RE.findall(lb))
            for models, piece in split_value(value):
                scope = set(doc_targets)
                sec = scope_at(row.bbox[1]) if scope_at else None
                if sec is not None:
                    scope &= sec
                if label_models:
                    scope &= label_models
                if models:
                    scope &= models
                records.append({
                    "labels": labels, "value": piece, "y": row.bbox[1],
                    "models": [m for m in doc_targets if m in scope], "marks": marks,
                    # 모델 구분이 있는 행인지 (항목·값·소제목 중 어디든 모델 표시가 있으면 True)
                    "restricted": bool(label_models or models or sec is not None),
                })
    return records, rects, carry


END_SYL = "[다은는을를의에로고서면할된한인와과도만및등때중수것]"


def glue_hangul(lines):
    """좁은 칸에서 한글 단어가 줄 끝에서 잘린 경우('남' + '아 있는') 공백 없이 잇는다 (오류 메시지 표용)."""
    out = ""
    for ln in lines:
        # 앞 줄이 조사·어미(다/은/는/을/를/할/된…)로 끝나면 단어 경계로 보고 띄운다 → '연결할 수', '급지된 용지'
        if out and re.search(r"[가-힣]$", out) and re.match(r"[가-힣]", ln) and not re.search(END_SYL + "$", out):
            out += ln
        else:
            out += (" " if out else "") + ln
    return out


def _cell_lines(raw_blocks, rect):
    """칸 안 줄 목록 (cell_text와 같은 규칙, 각주 표시는 버림)"""
    x0, y0, x1, y1 = rect
    rows = []
    for b in raw_blocks:
        for l in b.get("lines", []):
            ly = (l["bbox"][1] + l["bbox"][3]) / 2
            if not (y0 - 1 <= ly <= y1 + 1):
                continue
            t = "".join(ch["c"] for s in l["spans"] for ch in s["chars"]
                        if x0 - 1 <= (ch["bbox"][0] + ch["bbox"][2]) / 2 <= x1 + 1).strip()
            if t:
                rows.append((round(l["bbox"][1], 1), t))
    rows.sort()
    return [t for _, t in rows]


def error_rows(page, raw_blocks):
    """'오류 메시지 | 원인 | 조치' 표 → 메시지별 레코드 (v1.7).
    - 첫 칸이 비어 있는('') 맨 위 행 = 앞 쪽 마지막 메시지가 이어지는 부분 → cont=True
    - 첫 칸이 병합(None)된 행 = 같은 메시지의 다른 원인·조치 → 앞 레코드에 붙임
    반환: (records, rects). record = dict(msg, pairs=[(원인, 조치)], y, cont)"""
    records, rects = [], []
    for t in page.find_tables().tables:
        if t.col_count != 3:
            continue
        head = [glue_hangul(_cell_lines(raw_blocks, c)) if c else "" for c in t.rows[0].cells]
        if head[:1] != ["오류 메시지"]:
            continue
        rects.append(t.bbox)
        for row in t.rows[1:]:
            cells = [glue_hangul(_cell_lines(raw_blocks, c)) if c else None for c in row.cells]
            msg, cause, action = (cells + [None, None, None])[:3]
            pair = (cause or "", action or "")
            if not any(pair) and not msg:
                continue
            if msg is None and records:            # 병합된 메시지 칸 → 같은 메시지의 추가 원인·조치
                records[-1]["pairs"].append(pair)
            elif not msg and not records:           # 쪽 맨 위, 메시지 칸이 빈 행 → 앞 쪽에서 이어짐
                records.append({"msg": "", "pairs": [pair], "y": row.bbox[1], "cont": True})
            elif not msg:
                records[-1]["pairs"].append(pair)
            else:
                records.append({"msg": msg, "pairs": [pair], "y": row.bbox[1], "cont": False})
    return records, rects
