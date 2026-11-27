"""9차(Day-5) 예주 ① 청크 수정 — chunks_8004.jsonl에 그림 정보 보완을 적용해 새 파일로 저장.

실행: python src/chunk_patch_day5.py
  입력: data/processed/chunks_8004.jsonl (8차 제출판 청크, 2,359개)
  출력: data/processed/chunks_8004_a5.jsonl (같은 개수, 아래 청크만 내용 변경)

모든 보완 문구는 PDF 쪽 이미지를 보고 옮긴 것 (PDF 텍스트 층에 없거나 기호만 있음).
- C-F01: 잉크젯 p206 외선·내선 전화 그림 범례 (텍스트 층에는 "3 1 2" 숫자만 있음) + 같은 그림 레이저 p238
- 잉크젯 p177 수신 모드 선택 흐름도 (흐름도 전체가 이미지)
- 잉크젯 p372 잉크병 ✓(사용 가능)/⊘(사용 금지) 구분, 외부 TAD 연결 ✗/✓ 그림 + 범례(잉크젯 p201, 레이저 p234)
- ST28: 레이저 p623 크기 기호 뜻 (* 너비, ** 높이, *** 깊이) — 표 쪽 조각에도 '높이'가 검색되게
- C-F03: 잉크젯 p26 그림 설명의 '외부 측면' → '외부' (본문은 '제품 외부'만 씀. '측면'은 근거 없는 해석)
- Q06 별칭(텍스트 근거): 기지국 ID ↔ 스테이션 ID ↔ 송신 팩스 머리글 이름 — 설정 절 4개 + 메뉴 행 3개
- 레이저 메뉴 행 시작 버튼(RC06·RC09): 2줄 LCD 표 '메뉴 >', 터치 설정표 '[설정] >' (+2줄 MFC 팩스 행 (팩스) 버튼 참고)
- RC05: 2줄 LCD DCP 표의 에뮬레이션 조건 메뉴 행 18개에 'HL-L2464DW는 에뮬레이션 적용 모델 아님' 참고
"""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "data/processed/chunks_8004.jsonl"
OUT = ROOT / "data/processed/chunks_8004_a5.jsonl"

SIZE_NOTE = ("\n크기 기호 뜻(623쪽 그림 기준): * = 너비(정면 그림 아래 가로), ** = 높이(정면 그림 옆 세로), "
             "*** = 깊이(측면 그림 아래 가로). 단위: mm")
# 근거: 레이저 p549 "전송하는 각 팩스의 상단에 기지국 ID … 인쇄", 설정 표 "[스테이션 ID] 팩스로 송신하는 페이지 각각에 나타날 이름 및 팩스 번호"
ID_SET = "\n별칭: 기지국 ID = 스테이션 ID(메뉴 표기 [스테이션 ID]) — 송신하는 팩스 페이지 상단(머리글)에 인쇄되는 이름·팩스 번호"
ID_MENU = "\n별칭: 스테이션 ID = 기지국 ID(설명서 '기지국 ID 설정' 절) — 송신하는 팩스 페이지 상단(머리글)에 인쇄되는 이름·팩스 번호"

APPEND = {
    "MAN-INKJET-CVT830#p206#01": "\n그림 범례: 1 내선 전화 / 2 외선 전화 / 3 보호용 캡",
    "MAN-LASER-CVL2508#p238#01": "\n그림 범례: 1 내선 전화 / 2 외선 전화 / 3 보호 캡",
    "MAN-INKJET-CVT830#p177#01": (
        "\n수신 모드 선택 다이어그램: (1) 기기의 전화 기능(사용 가능한 경우)을 사용하시겠습니까? 아니면 기기와 같은 회선에 "
        "연결된 외선 전화나 외부 자동 응답기를 사용하시겠습니까? 아니요 → 팩스만 / 예 → (2). "
        "(2) 외부 자동 응답기의 음성 메시지 기능을 사용하고 계십니까? 예 → 외부 TAD / 아니요 → (3). "
        "(3) 팩스 및 전화 호출에 자동으로 응답하시겠습니까? 예 → 팩스/전화 / 아니요 → 수동"),
    # 인수인계 F2 그림 정보 중 청크에 없던 것 (p155 ID 카드는 값이 본문에 있어 제외)
    "MAN-INKJET-CVT830#p372#02": (
        "\n그림 표(라벨에서 잉크병 모델 이름 확인): 사용 가능(✓ 표시): BTD100BK, BTD100CMY / "
        "사용하면 안 됨(⊘ 표시): BT6000BK, BT6001BK, BT6009BK, BTD60BK, BT5000CMY, BT5001CMY, BT5009CMY"),
    "MAN-INKJET-CVT830#p201#01": (
        "\n그림: TAD(1)를 같은 전화 회선의 다른 잭에 연결 → ✗(잘못된 연결) / TAD(1)를 제품의 EXT. 잭에 연결 → ✓(올바른 연결). "
        "그림 범례: 1 TAD / 2 보호용 캡"),
    "MAN-LASER-CVL2508#p234#01": (
        "\n그림: TAD(1)를 같은 전화 회선의 다른 잭에 연결 → ✗(잘못된 연결) / TAD(1)를 제품의 EXT. 잭에 연결 → ✓(올바른 연결). "
        "그림 범례: 1 TAD / 2 보호 캡"),
    "MAN-LASER-CVL2508#p623#01": SIZE_NOTE,
    "MAN-LASER-CVL2508#p623#02": SIZE_NOTE,
    # Q06: 절 제목은 '기지국 ID', 메뉴는 '[스테이션 ID]' — 같은 설정임을 양쪽 청크에 붙임
    **{cid: ID_SET for cid in ("MAN-INKJET-CVT830#p423#01", "MAN-LASER-CVL2508#p549#01",
                               "MAN-LASER-CVL2508#p549#02", "MAN-LASER-CVL2508#p549#03")},
    **{cid: ID_MENU for cid in ("MAN-INKJET-CVT830#p443#menu07", "MAN-LASER-CVL2508#p576#menu06",
                                "MAN-LASER-CVL2508#p594#menu06")},
}
REPLACE = {
    "MAN-INKJET-CVT830#p26#g01": ("USB 포트가 제품 외부 측면에 있음", "USB 포트가 제품 외부에 있음"),
}

# 레이저 설정표 메뉴 행: 경로가 표의 첫 열([일반 설정]·[모든 설정])부터라 시작 버튼이 없음 → 절차 쪽 표기대로 붙임
#  - 2줄 LCD 모델 절차: "1. 메뉴을 누릅니다." (예: p552 토너 절약, p559 저소음 — HL-L2464DW/DCP-L2605DW/DCP-L2640DW/MFC-L2800DW/MFC-L2805DW)
#  - 2줄 LCD MFC 팩스 절차 일부: "1. (팩스)를 누릅니다. 2. 메뉴을 누릅니다." (예: p165·p173·p176·p188)
#  - 터치패널 모델 절차: "[설정] > [모든 설정] > …" (예: p549 기지국 ID)
#  - 기능 표(터치)는 홈 화면 버튼([팩스]·[복사] 등)부터라 그대로 둠. 잉크젯 메뉴 행은 이미 '메뉴 >'·'설정 >'로 시작
FAX_NOTE = "\n참고: MFC-L2800DW/MFC-L2805DW의 팩스 관련 절차 일부는 먼저 (팩스) 버튼을 누른 뒤 메뉴를 누릅니다."
EMU_NOTE = ("\n참고: 이 메뉴는 프린터 에뮬레이션 지원 모델에만 있습니다. HL-L2464DW는 사양표(627쪽) 에뮬레이션"
            "(PCL6, BR-Script3, PDF 버전 1.7) 적용 모델 목록에 없습니다(적용: DCP-L2605DW, DCP-L2640DW, MFC-L2805DW, MFC-L2885DW).")


def menu_fix(r):
    t = r["content"]
    if r["document_id"] != "MAN-LASER-CVL2508" or "#menu" not in r["chunk_id"]:
        return t
    head = t.split("\n", 1)[0]
    if "설정 테이블 (2줄 LCD" in head:
        t = t.replace("메뉴 경로: [", "메뉴 경로: 메뉴 > [")
        if "(2줄 LCD MFC 모델)" in head and "메뉴 경로: 메뉴 > [팩스]" in t:
            t += FAX_NOTE
        if "(2줄 LCD DCP 모델)" in head and "(프린터 에뮬레이션 지원 모델의 경우)" in head:
            t += EMU_NOTE
    elif "설정표 (2.7\" 터치패널 MFC 모델" in head:
        t = t.replace("메뉴 경로: [모든 설정]", "메뉴 경로: [설정] > [모든 설정]")
    return t


def main():
    # 바뀌지 않은 줄은 원문 바이트 그대로 둔다 (줄바꿈 LF 유지 — Windows write_text의 CRLF 변환 방지)
    lines = [l for l in SRC.read_bytes().decode("utf-8").split("\n") if l.strip()]
    rows = [json.loads(l) for l in lines]
    ids = {r["chunk_id"] for r in rows}
    missing = (set(APPEND) | set(REPLACE)) - ids
    assert not missing, f"대상 청크 없음: {missing}"
    changed = []
    menu_n = 0
    for i, r in enumerate(rows):
        cid = r["chunk_id"]
        before = r["content"]
        r["content"] = menu_fix(r)
        menu_n += r["content"] != before
        if cid not in APPEND and cid not in REPLACE and r["content"] == before:
            continue
        if cid in APPEND:
            assert APPEND[cid].strip() not in r["content"], f"이미 적용됨: {cid}"
            r["content"] += APPEND[cid]
        if cid in REPLACE:
            old, new = REPLACE[cid]
            assert r["content"].count(old) == 1, f"바꿀 문구가 1번이 아님: {cid}"
            r["content"] = r["content"].replace(old, new)
        lines[i] = json.dumps(r, ensure_ascii=False)
        changed.append(cid)
    assert set(APPEND) | set(REPLACE) <= set(changed) and len(rows) == len(ids)
    print(f"메뉴 행 시작 버튼·에뮬레이션 참고: {menu_n}개")
    OUT.write_bytes(("\n".join(lines) + "\n").encode("utf-8"))
    sha = hashlib.sha256(OUT.read_bytes()).hexdigest()
    print(f"{len(rows)} chunks, {len(changed)} changed → {OUT.relative_to(ROOT)} sha256 {sha}")
    for cid in changed:
        print("  -", cid)


if __name__ == "__main__":
    main()
