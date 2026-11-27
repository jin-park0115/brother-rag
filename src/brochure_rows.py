"""C / 9차: 브로슈어 2종(BRO-INKJET-T830 8쪽, BRO-LASER-L2805 6쪽)을 청크로 만든다.

사양표(잉크젯 p6·p7, 레이저 p5)는 자동 표 추출이 안 되므로 대상 모델 열만 원문을 보고 옮겨 적는다.
  - 병합 셀 값은 그 셀이 걸친 대상 모델 각각에 펼쳐 넣는다 (원본 이미지로 범위 확인).
  - 대상이 아닌 모델 열(DCP-T236, DCP-T436W, DCP-T536DW, MFC-T935DW, HL-L2400D)은 버린다.
    "MFC-T930DW/MFC-T935DW" 열은 MFC-T930DW로만 저장한다.
  - 각주는 행마다 조건 문장으로 붙인다.
  - 사양표 1행 = 청크 1개(spec_row). 값이 같은 모델은 한 줄로 묶는다.
홍보 문구는 기능 블록(제목 + 본문) 1개 = 청크 1개(promo). "최대", "약", "* A4 전용" 같은 조건 문구는 남긴다.
색인하지 않는 쪽: 잉크젯 p1(표지, 값은 p6과 중복)·p2(비대상 모델 카드)·p8(뒷면), 레이저 p1(표지)·p3(IDC 순위)·p6(뒷면).
잉크젯 p3는 대상 모델 적용이 사양표로 확인되는 '잉크 세트 제공' 블록만 넣는다 (Day-5 페이지 맵 기준).

실행할 때마다 옮겨 적은 값·각주·홍보 문장이 그 쪽 PDF 글자에 있는지 공백을 무시하고 대조한다. 틀리면 멈춘다.
실행: python src/brochure_rows.py  → data/processed/brochure_rows_c.jsonl
"""
import json
import re
import sys
from datetime import datetime
from pathlib import Path

import pymupdf

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/processed/brochure_rows_c.jsonl"
REC = ROOT / "data/processed/brochure_records_c.jsonl"   # 모델 × 항목 × 조건 × 출처 조회 레코드 (다라 직접 조회용)
DATA_VERSION = "c_brochure_v1"
INK, LAS = "BRO-INKJET-T830", "BRO-LASER-L2805"
NAME = {INK: "잉크젯 브로슈어", LAS: "흑백 레이저 브로슈어"}
T730, T830, T930, L2805 = "DCP-T730DW", "DCP-T830DW", "MFC-T930DW", "MFC-L2805DW"
B = (T830, T930)                                  # 잉크젯 p7 두 열이 병합된 셀
NONE = "해당 없음(표에 '-' 표기)"                   # 사양표의 '-'

# 각주: 문서 → 기호 → 원문 (잉크젯 각주는 p6 하단에만 있고 p7 표도 같은 기호를 씀)
FOOT_PAGE = {INK: 6, LAS: 5}
FOOT = {
    INK: {
        "i": "ISO/IEC 24734 기준.", "ii": "ISO/IEC 17629 기준.",
        "iii": "자동 문서 급지대가 없는 모델은 ISO/IEC 29183 기준.",
        "iv": "자동 문서 급지대가 있는 모델은 ISO/IEC 24735 기준.",
        "v": "ISO/IEC 24735 부록 D 기준.", "vi": "ITU-T Test Chart No 1/MMR 기준.",
        "vii": "수신은 Windows®만 해당.",
        "ix": "Mac에서 인쇄와 스캔을 이용하려면 AirPrint를 이용하거나 Mac 앱스토어에서 iPrint&Scan Desktop 앱을 다운로드하세요. "
              "Brother iPrint&Scan 애플리케이션 인쇄는 PDF/JPG/BMP/PNG 파일 형식만 지원합니다. MacOS 드라이버는 제공되지 않습니다.",
        "x": "Mac과 Linux에서는 미지원.",
        "xi": "출력 가능 매수는 ISO/IEC 24712 테스트 패턴을 활용하는 브라더 자체 방식에 근거하여 추정한 값입니다.",
        "xii": "http://support.brother.com에서 최신 드라이버 업데이트",
        "#": "모델에 따라 제공 잉크 수량이 다릅니다. 표시된 출력 가능 매수는 ISO/IEC 24712 테스트 패턴을 활용하는 브라더 자체 방식에 "
             "근거하여 추정한 값입니다. 표시된 용량은 ISO/IEC 24711에 근거한 값이 아닙니다.",
        "+": "일부 모델만 해당",
    },
    LAS: {
        "i": "ISO/IEC17991 기준", "ii": "ISO7779 기준", "iii": "ISO/IEC 19752 기준",
        "*": "* A4 전용", "**": "** 일부 기능은 일부 모델에 한함.",
    },
}
SPEED_URL = " 자세한 내용은 www.brother.com/rd/printspeed를 참조하세요."  # 잉크젯 i~iv 공통 꼬리
SPEED_NOTES = {"i", "ii", "iii", "iv"}

# 사양표: (쪽, 분류, 항목, [(모델들, [원문 줄...])], [각주], [풀이 줄(원문 대조 제외)])
SPEC = {INK: [
    # ── p6: DCP-T730DW는 항상 맨 오른쪽 열 (병합 셀이면 왼쪽 비대상 모델과 같은 값)
    (6, "일반", "기능", [((T730,), ["인쇄, 스캔, 복사"])], [], []),
    (6, "일반", "메모리", [((T730,), ["128MB"])], [], []),
    (6, "일반", "디스플레이", [((T730,), ["한 줄 LCD(영문 16자)"])], [], []),
    (6, "일반", "기기 색상", [((T730,), ["블랙"])], [], []),
    (6, "컬러 인쇄 기능", "인쇄 속도(ESAT)", [((T730,), ["최대 16.0 ipm(흑백) 및 15.5 ipm(컬러)"])], ["i"], []),
    (6, "컬러 인쇄 기능", "인쇄 속도(에코 모드)", [((T730,), ["최대 27.0 ppm(흑백) 및 23.0 ppm(컬러)"])], [], []),
    (6, "컬러 인쇄 기능", "첫 장 인쇄 시간(FPOT)", [((T730,), ["최대 6.2초(흑백) 및 6.5초(컬러)"])], ["ii"], []),
    (6, "컬러 인쇄 기능", "인쇄 해상도", [((T730,), ["최대 1,200 x 6,000 dpi"])], [], []),
    (6, "컬러 인쇄 기능", "양면 인쇄", [((T730,), ["자동(A4/LTR (일부 용지 크기 불가))"])], [], []),
    (6, "컬러 인쇄 기능", "보더리스 인쇄", [((T730,), ["지원"])], [], []),
    (6, "컬러 복사 기능", "최대 복사 크기", [((T730,), ["최대 A4/LTR"])], [], []),
    (6, "컬러 복사 기능", "복사 속도(ESAT/sESAT)", [((T730,), ["최대 11.0 ipm(흑백) 및 8.0 ipm(컬러)"])], ["iv"], []),
    (6, "컬러 복사 기능", "복사 속도(FCOT)", [((T730,), ["최대 13.0초(흑백) 및", "25.0초(컬러)"])], ["v"], []),
    (6, "컬러 복사 기능", "복사 해상도", [((T730,), ["1,200 x 2,400 dpi"])], [], []),
    (6, "컬러 복사 기능", "확대/축소 비율", [((T730,), ["25% - 400%(1% 단위 조정)"])], [], []),
    (6, "컬러 복사 기능", "N in 1 복사", [((T730,), ["2-in-1 / 2-in-1(ID) / 4-in-1"])], [], []),
    (6, "컬러 스캔 기능", "최대 스캔 크기", [((T730,), ["최대 A4/LTR"])], [], []),
    (6, "컬러 스캔 기능", "스캔 해상도", [((T730,), ["광학: 최대 1,200 x 2,400 dpi", "(ADF: 최대 1,200 x 600 dpi)",
                                                 "확장: 최대 19,200 x 19,200 dpi", "(TWAIN을 사용하는 Windows 10/11의 경우)"])], [], []),
    (6, "컬러 스캔 기능", "스캔 속도(100 dpi 기준)", [((T730,), ["평판 스캐너 : 3.35초 / 4.38초(흑백/컬러)"])], [], []),
    (6, "컬러 스캔 기능", "Scan To 기능", [((T730,), ["이미지, OCR, 이메일, 파일"])], [], []),
    (6, "연결/네트워크", "인터페이스", [((T730,), ["Hi-Speed USB 2.0, WiFi Direct, 무선랜(2.4 GHz / 5.0 GHz)"])], [],
     ["이 표의 DCP-T730DW 인터페이스 칸에는 이더넷이 적혀 있지 않음"]),
    (6, "연결/네트워크", "모바일 솔루션", [((T730,), ["Brother Mobile Connect App(Android/iOS/Harmony OS), AirPrint(iOS), Mopria, "
                                                 "Brother Print Service Plugin(Android)"])], [], []),
    (6, "연결/네트워크", "데스크탑 솔루션", [((T730,), ["iPrint&Scan Desktop App"])], [], []),
    (6, "연결/네트워크", "이메일 인쇄", [((T730,), ["지원"])], [], []),
    (6, "용지 사용", "용지함 용량(표준 용지함)", [((T730,), ["최대 150매(80g/m2)"])], [], []),
    (6, "용지 사용", "용지함 용량(수동 급지대)", [((T730,), ["1매"])], [],
     ["DCP-T730DW 사양표에는 다목적 용지함 행이 없음(수동 급지대 1매)"]),
    (6, "용지 사용", "1회 출력 가능 매수", [((T730,), ["최대 50매(최대 A4)"])], [], []),
    (6, "용지 사용", "자동 문서 급지대", [((T730,), ["최대 20매(80g/m2)"])], [], []),
    (6, "용지 사용", "사용 가능 용지 크기(표준 용지함)", [((T730,), [
        "A4, LTR, LGL, Folio, EXE, A5, A6, Photo(102x152mm/4x6\"), Indexcard(127x203mm/5x8\"), Photo-2L(127x178mm/5x7\"), "
        "C5 Envelope, Com-10, DL Envelope, Monarch, Photo-L(89x127mm/3.5x5\"), Mexico Legal, India Legal"])], [], []),
    (6, "용지 사용", "사용 가능 용지 크기(수동 급지대)", [((T730,), [
        "A4, LTR, LGL, Folio, EXE, A5, A6, Photo(102x152mm/4x6\"), Indexcard(127x203mm/5x8\"), Photo-2L(127x178mm/5x7\"), "
        "C5 Envelope, Com-10, DL Envelope, Monarch, Photo-L(89x127mm/3.5x5\"), Mexico Legal, India Legal"])], [], []),
    (6, "용지 사용", "사용 가능 용지 종류(표준 용지함)", [((T730,), ["일반, 잉크젯, Glossy (cast/resin), 재생지(용지 무게 64-220g/m2)"])], [], []),
    (6, "용지 사용", "사용 가능 용지 종류(수동 급지대)", [((T730,), ["일반, 잉크젯, Glossy (cast/resin), 재생지(용지 무게 64-300g/m2)"])], [], []),
    (6, "지원되는 OS 및 소프트웨어", "지원되는 운영체제", [((T730,), ["Windows: 10 / 11 / Server 2016 / 2019 / 2022", "macOS(ix) v12/13/14",
                                                          "Linux OS", "Chrome OS", "Unity OS", "Kylin OS"])], ["xii", "ix"], []),
    (6, "지원되는 OS 및 소프트웨어", "관리 도구", [((T730,), ["BRAdmin Light(x), EWS"])], ["x"], []),
    (6, "소모품", "잉크", [((T730,), ["BTD100 BK: A4 약 7,500매", "BTD100 C/M/Y: A4 약 5,000매",
                                     "(DCP-T730DW의 경우 블랙 1병 추가 제공)"])], ["xi", "#"], []),
    (6, "크기[W X D X H(무게)]", "제품 크기", [((T730,), ["390mm x 343mm x 182.5mm", "(8.6kg)"])], [], []),
    # ── p7: 왼쪽 열 DCP-T830DW, 오른쪽 열 MFC-T930DW/MFC-T935DW(→ MFC-T930DW만). 가운데 병합 셀은 두 모델 모두
    (7, "기능", "기능", [((T830,), ["인쇄, 스캔, 복사"]), ((T930,), ["인쇄, 스캔, 복사, 팩스"])], [], []),
    (7, "일반", "메모리", [(B, ["128MB"])], [], []),
    (7, "일반", "디스플레이", [((T830,), ["한 줄 LCD(영문 16자)"]), ((T930,), ["1.8\" 컬러 LCD(한글)"])], [], []),
    (7, "일반", "기기 색상", [(B, ["블랙"])], [], []),
    (7, "컬러 인쇄 기능", "인쇄 속도(ESAT)", [(B, ["최대 17.0 ipm(흑백) 및 16.5 ipm(컬러)"])], ["i"], []),
    (7, "컬러 인쇄 기능", "인쇄 속도(에코 모드)", [(B, ["최대 30.0 ppm(흑백) 및 26.0 ppm(컬러)"])], [], []),
    (7, "컬러 인쇄 기능", "첫 장 인쇄 시간(FPOT)", [(B, ["최대 6.0초(흑백) 및 6.5초(컬러)"])], ["ii"], []),
    (7, "컬러 인쇄 기능", "인쇄 해상도", [(B, ["최대 1,200 x 6,000 dpi"])], [], []),
    (7, "컬러 인쇄 기능", "양면 인쇄", [(B, ["자동(A4/LTR (일부 용지 크기 불가))"])], [], []),
    (7, "컬러 인쇄 기능", "보더리스 인쇄", [(B, ["지원"])], [], []),
    (7, "컬러 복사 기능", "최대 복사 크기", [(B, ["최대 A4/LTR"])], [], []),
    (7, "컬러 복사 기능", "복사 속도(ESAT/sESAT)", [(B, ["최대 13.0 ipm(흑백) 및 10.5 ipm(컬러)"])], ["iv"], []),
    (7, "컬러 복사 기능", "복사 속도(FCOT)", [(B, ["최대 10.5초(흑백) 및 21.0초(컬러)"])], ["v"], []),
    (7, "컬러 복사 기능", "복사 해상도", [(B, ["1,200 x 2,400 dpi"])], [], []),
    (7, "컬러 복사 기능", "확대/축소 비율", [(B, ["25% - 400%(1% 단위 조정)"])], [], []),
    (7, "컬러 복사 기능", "N in 1 복사", [(B, ["2-in-1 / 2-in-1(ID) / 4-in-1"])], [], []),
    (7, "컬러 스캔 기능", "최대 스캔 크기", [(B, ["최대 A4/LTR"])], [], []),
    (7, "컬러 스캔 기능", "스캔 해상도", [(B, ["광학: 최대 1,200 x 2,400 dpi(ADF: 최대 1,200 x 600 dpi)",
                                          "확장: 최대 19,200 x 19,200 dpi(TWAIN을 사용하는 Windows 10/11의 경우)"])], [], []),
    (7, "컬러 스캔 기능", "스캔 속도(100 dpi 기준)", [(B, ["평판 스캐너 : 3.35초 / 4.38초(흑백/컬러)"])], [], []),
    (7, "컬러 스캔 기능", "Scan To 기능", [((T830,), ["이미지, OCR, 이메일, 파일"]),
                                        ((T930,), ["이미지, OCR, 이메일, 파일, USB 메모리"])], [], []),
    (7, "팩스 기능", "최대 팩스 크기", [((T830,), [NONE]), ((T930,), ["A4, LTR, LEGAL(ADF 사용 시)"])], [], []),
    (7, "팩스 기능", "모뎀 속도", [((T830,), [NONE]), ((T930,), ["14.4kbps"])], [], ["14.4kbps = 14,400bps"]),
    (7, "팩스 기능", "메모리 전송 / 용지 부족 수신", [((T830,), [NONE]), ((T930,), ["최대 170매"])], ["vi"], []),
    (7, "팩스 기능", "스피드 다이얼", [((T830,), [NONE]), ((T930,), ["40"])], [], []),
    (7, "팩스 기능", "그룹 다이얼", [((T830,), [NONE]), ((T930,), ["최대 6개 그룹"])], [], []),
    (7, "팩스 기능", "PC 팩스(흑백)", [((T830,), [NONE]), ((T930,), ["전송 및 수신"])], ["vii"], []),
    (7, "연결/네트워크", "인터페이스", [(B, ["High Speed USB 2.0, WiFi 다이렉트, 무선랜(2.4 GHz / 5.0 GHz), 이더넷"])], [], []),
    (7, "연결/네트워크", "모바일 솔루션", [(B, ["Brother Mobile Connect App(Android/iOS/Harmony OS), AirPrint(iOS), Mopria, "
                                            "Brother Print Service Plugin(Android)"])], [], []),
    (7, "연결/네트워크", "데스크탑 솔루션", [(B, ["iPrint&Scan Desktop App"])], [], []),
    (7, "연결/네트워크", "이메일 인쇄", [(B, ["지원"])], [], []),
    (7, "연결/네트워크", "Brother 클라우드 앱", [((T830,), [NONE]), ((T930,), ["지원"])], [], []),
    (7, "연결/네트워크", "WebConnect", [((T830,), [NONE]), ((T930,), ["지원"])], [], []),
    (7, "용지 사용", "용지함 용량(표준 용지함)", [(B, ["최대 150매(80g/m2)"])], [], []),
    (7, "용지 사용", "용지함 용량(다목적 용지함)", [(B, ["80매(일반 용지 - 80g/m2)", "20매(Glossy Paper)"])], [], []),
    (7, "용지 사용", "1회 출력 가능 매수", [(B, ["최대 50매(최대 A4)"])], [], []),
    (7, "용지 사용", "자동 문서 급지대", [(B, ["최대 20매(80g/m2)"])], [], []),
    (7, "용지 사용", "사용 가능 용지 크기(표준 용지함)", [(B, [
        "A4, LTR, LGL, Folio, EXE, A5, A6, Photo(102x152mm/4x6\"), Indexcard(127x203mm/5x8\"), Photo-2L(127x178mm/5x7\"),",
        "C5 Envelope, Com-10, DL Envelope, Monarch, Photo-L(89x127mm/3.5x5\"), Mexico Legal, India Legal"])], [], []),
    (7, "용지 사용", "사용 가능 용지 크기(다목적 용지함)", [(B, [
        "A4, LTR, LGL, Folio, EXE, A5, A6, Photo(102x152mm/4x6\"), Indexcard (127x203mm/5x8\"), Photo-2L(127x178mm/5x7\"),",
        "C5 Envelope, Com-10, DL Envelope, Monarch, Photo-L(89x127mm/3.5x5\"), Mexico Legal, India Legal "
        "(*LGL, Folio, Mexico Legal, India Legal은 한 번에 1매씩)"])], [], []),
    (7, "용지 사용", "사용 가능 용지 종류(표준 용지함)", [(B, ["일반, 잉크젯, Glossy (cast/resin), 재생지(용지 무게 64-220g/m2)"])], [], []),
    (7, "용지 사용", "사용 가능 용지 종류(다목적 용지함)", [(B, ["일반, 잉크젯, Glossy (cast/resin), 재생지(용지 무게 64-220g/m2)"])], [], []),
    (7, "지원되는 OS 및 소프트웨어", "지원되는 운영 체제", [(B, ["Windows: 10 / 11 / Server 2016 / 2019 / 2022 , macOS(ix) v12/13/14 , "
                                                     "Linux OS , Chrome OS , Unity OS , Kylin OS"])], ["xii", "ix"], []),
    (7, "지원되는 OS 및 소프트웨어", "관리 도구", [(B, ["BRAdmin Light(x), EWS"])], ["x"], []),
    (7, "소모품", "잉크", [(B, ["BTD100 BK: A4 약 7,500매", "BTD100 C/M/Y: A4 약 5,000매",
                              "(DCP-T830DW, MFC-T930DW, MFC-T935DW의 경우 블랙 1병 추가 제공)"])], ["xi", "#"], []),
    (7, "크기[W X D X H(무게)]", "제품 크기", [((T830,), ["435mm x 418mm x 180mm", "(9.6kg)"]),
                                           ((T930,), ["435mm x 418mm x 180mm", "(9.7kg)"])], [], []),
], LAS: [
    # ── p5: 왼쪽 열 MFC-L2805DW, 오른쪽 HL-L2400D(버림). 가운데 병합 셀은 MFC-L2805DW에도 해당
    (5, "주요 기능", "주요 기능", [((L2805,), ["인쇄, 스캔, 복사 및 팩스"])], [], []),
    (5, "주요 기능", "인쇄 속도 (A4/Letter)", [((L2805,), ["최대 34/36 ppm"])], [], ["A4: 최대 34 ppm / Letter: 최대 36 ppm"]),
    (5, "주요 기능", "인쇄 해상도", [((L2805,), ["최대 1,200 x 1,200 dpi"])], [], []),
    (5, "주요 기능", "첫 장 인쇄 시간 (대기 모드)", [((L2805,), ["8.5 초 미만"])], [], []),
    (5, "주요 기능", "양면 인쇄", [((L2805,), ["자동 양면 인쇄 지원 (A4 전용)"])], [], []),
    (5, "복사 기능", "복사 속도 (A4/Letter)", [((L2805,), ["최대 34/36 cpm"])], [], ["A4: 최대 34 cpm / Letter: 최대 36 cpm"]),
    (5, "복사 기능", "복사 해상도", [((L2805,), ["600 × 600 dpi"])], [], []),
    (5, "복사 기능", "축소/확대 비율", [((L2805,), ["25 % - 400 % (1 % 단위 조정)"])], [], []),
    (5, "복사 기능", "복사 기능", [((L2805,), ["다중 복사: Sort/Stack, N in 1"])], [], []),
    (5, "스캔 기능", "스캔 속도 (흑백/컬러)", [((L2805,), ["[A4] 22.5 / 7.5 ipm"])], ["i"], ["흑백: [A4] 22.5 ipm / 컬러: [A4] 7.5 ipm"]),
    (5, "스캔 기능", "스캐너 (방식)", [((L2805,), ["CIS"])], [], []),
    (5, "스캔 기능", "해상도", [((L2805,), ["[광학] 최대 1,200 × 1,200 dpi / [확장] 최대 19,200 × 19,200 dpi"])], [], []),
    (5, "스캔 기능", "Scan To 기능", [((L2805,), ["Sharepoint (Windows 전용), 이메일, 이메일 서버, 이미지, OCR, 파일, FTP, FTPS"])], [], []),
    (5, "팩스 기능", "모뎀 속도", [((L2805,), ["33,600 bps (팩스)"])], [], ["33.6kbps"]),
    (5, "팩스 기능", "전송 속도", [((L2805,), ["약 2.5 초", "(ITU-T 테스트 차트, 표준 해상도, JBIG)"])], [], []),
    (5, "팩스 기능", "메모리 전송/ 용지 부족 수신", [((L2805,), ["최대 400 페이지", "(ITU-T 테스트 차트, 표준 해상도, JBIG)"])], [], []),
    (5, "팩스 기능", "스피드 다이얼", [((L2805,), ["200 개"])], [], []),
    (5, "팩스 기능", "그룹 다이얼", [((L2805,), ["20 개 그룹"])], [], []),
    (5, "팩스 기능", "브로드캐스팅", [((L2805,), ["260 개"])], [], []),
    (5, "팩스 기능", "PC 팩스", [((L2805,), ["수신: Windows 전용", "송신: Windows, Linux (LPR/CUPS PC-FAX Send Driver)"])], [], []),
    (5, "연결/네트워크", "인터페이스", [((L2805,), ["이더넷 (10Base-T / 100Base-TX), USB (Hi-Speed 2.0, 케이블 포함), Wi-Fi 다이렉트, "
                                                "무선 랜 (2.4 GHz / 5.0 GHz)"])], [], []),
    (5, "연결/네트워크", "모바일 솔루션", [((L2805,), ["AirPrint, Mopria, Mobile Connect"])], [], []),
    (5, "용지 사용", "표준 용지함", [((L2805,), ["250 매"])], [], []),
    (5, "용지 사용", "수동 급지대", [((L2805,), ["1 매"])], [], []),
    (5, "용지 사용", "출력 용지함 (인쇄면이 아래로)", [((L2805,), ["120 매"])], [], []),
    (5, "용지 사용", "자동 문서 급지대 (ADF)", [((L2805,), ["50 매"])], [], []),
    (5, "용지 사용", "사용 가능 용지 무게 (표준 용지함/수동 급지대)", [((L2805,), ["60 - 163 g/㎡ / 60 - 230 g/㎡"])], [],
     ["표준 용지함: 60 - 163 g/㎡ / 수동 급지대: 60 - 230 g/㎡"]),
    (5, "용지 사용", "사용 가능 용지 크기 (표준 용지함)", [((L2805,), [
        "A4, Letter, B5 (ISO), A5, A5 (긴 쪽), A6, Executive, A4 Short, 16 K (195 × 270 mm)"])], [], []),
    (5, "기타", "프로세서 속도", [((L2805,), ["600 MHz"])], [], []),
    (5, "기타", "메모리", [((L2805,), ["256 MB"])], [], []),
    (5, "기타", "에뮬레이션", [((L2805,), ["PCL6, BR-Script3, PDF Version 1.7"])], [], []),
    (5, "기타", "디스플레이", [((L2805,), ["10글자 2줄 백라이트 LCD (한글 지원)"])], [], []),
    (5, "기타", "지원 운영체제", [((L2805,), ["Windows: Win10, 11 / Server 2012 / 2012R2 / 2016 / 2019 / 2022",
                                          "Linux: CUPS, LPD/LPRng (x86/x64 환경)"])], [], []),
    (5, "기타", "유틸리티 및 솔루션", [((L2805,), ["BRAdmin Light, BRAdmin Pro4: Windows (Download 방식)"])], [], []),
    (5, "기타", "보안 기능", [((L2805,), ["잠금 세팅, 네트워크 보안"])], [], []),
    (5, "기타", "전력 소비량 (인쇄/대기)", [((L2805,), ["약 470 W / 43 W"])], [], ["인쇄: 약 470 W / 대기: 43 W"]),
    (5, "기타", "전원", [((L2805,), ["220 - 240 V, AC 50/60 Hz"])], [], []),
    (5, "기타", "소음 수준 (인쇄/저소음 인쇄)", [((L2805,), ["LpAm = 49 dB(A) / 44 dB(A)"])], ["ii"],
     ["인쇄: 49 dB(A) / 저소음 인쇄: 44 dB(A)"]),
    (5, "소모품", "표준 토너", [((L2805,), ["TN2560", "1,200 페이지"])], ["iii"], []),
    (5, "소모품", "대용량 토너", [((L2805,), ["TN2560XL", "3,000페이지"])], ["iii"], []),
    (5, "소모품", "드럼", [((L2805,), ["DR2560", "15,000페이지"])], [], []),
    (5, "크기 및 무게", "크기 (W X D X H)", [((L2805,), ["410 × 399 × 319 mm"])], [], []),
    (5, "크기 및 무게", "무게", [((L2805,), ["11.6 kg"])], [], []),
]}

# 홍보 블록: (쪽, 제목, [원문 문장...], 적용 모델, [각주], 범위 메모)
BIZ = (T730, T830, T930)
PROMO = {INK: [
    (3, "잉크 세트 제공",
     ["흑백 7,500매#, 컬러 5,000매#까지 인쇄할 수 있는", "잉크 세트가 기본 제공되어 설치 후 바로 인쇄할 수 있습니다."], BIZ, ["#"],
     "가정용 소개 면의 블록이지만 같은 잉크 출력 매수가 6·7쪽 사양표에서 대상 모델에도 확인됨"),
    (4, "비즈니스용 — 업무 공간 개선, 생산성 향상: DCP-T730DW",
     ["인쇄 | 스캔 | 복사", "합리적인 초기 비용", "사용자 친화적인 LCD 패널", "양면 인쇄 기능", "편리한 자동 문서 급지대",
      "150매 표준 용지함", "DCP-T730DW"], (T730,), [], ""),
    (4, "비즈니스용 — 업무 공간 개선, 생산성 향상: DCP-T830DW",
     ["인쇄 | 스캔 | 복사", "경제적인 운용 비용", "사용자 친화적인 LCD 패널", "양면 인쇄 기능", "편리한 자동 문서 급지대",
      "150매 표준 용지함", "80매 다목적 용지함", "DCP-T830DW"], (T830,), [], ""),
    (4, "비즈니스용 — 업무 공간 개선, 생산성 향상: MFC-T930DW",
     ["인쇄 | 스캔 | 복사 | 팩스", "경제적인 운용 비용", "편리한 1.8\" 컬러 LCD", "양면 인쇄 기능", "편리한 자동 문서 급지대",
      "150매 표준 용지함", "80매 다목적 용지함", "MFC-T930DW"], (T930,), [], ""),
    (5, "인쇄할 때마다 비용 효과 실현",
     ["고품질 인쇄라고 해서 비용이 많이 들어서는 안 된다는 것이 브라더의 생각입니다. 브라더 무한잉크 프린터를 사용하면 인쇄당 비용이 "
      "매우 적게 들어 비즈니스에 필요한 문서와 자료를 안심하고 제작할 수 있습니다."], BIZ, [], "비즈니스용 면(DCP-T730DW·DCP-T830DW·MFC-T930DW) 공통 소개"),
    (5, "전문가의 실력이 담긴 다양한 크기의 출력물",
     ["처음부터 끝까지 안정적인 인쇄를 지원합니다. 브라더 프린터는 일관되게 뛰어난 품질의 출력물을 A4, A5+, A6+, LTR, 포토 크기로 "
      "구현할 수 있습니다. 프레젠테이션이든 고객 사진이든, 뛰어난 결과물로 비즈니스의 품격을 높여줍니다."], BIZ, ["+"],
     "비즈니스용 면(DCP-T730DW·DCP-T830DW·MFC-T930DW) 공통 소개"),
    (5, "업무 효율성에 초점을 맞춘 설계",
     ["업무 효율성에 초점을 맞추어 설계된 브라더 프린터는 한 번만 누르면 작동하는 편리한 단축키+와 같이 생산성을 높여주는 기능들이 "
      "탑재되어 있습니다.",
      "투명한 잉크 탱크를 통해 잉크 잔량을 바로 확인할 수 있으며, 핸즈프리 잉크 충전 기능이 있어 업무에 집중할 수 있습니다.",
      "한 번에 최대 20매까지 스캔하는 ADF 스캔+ 기능으로 빠르고 효율적으로 문서를 처리할 수 있어 비즈니스의 성공을 지원합니다."],
     BIZ, ["+"], "비즈니스용 면(DCP-T730DW·DCP-T830DW·MFC-T930DW) 공통 소개"),
    (5, "이동 시에도 중단되지 않는 인쇄 워크플로우",
     ["연결 상태 유지가 핵심입니다. 브라더 프린터의 모바일 및 이메일 인쇄 기능으로 어디서든 아이디어를 실현해 보세요. "
      "중요 문서를 스마트폰으로 바로 인쇄하거나 이메일로 첨부파일을 전송함으로써 간편하게 출력이 가능합니다."], BIZ, [],
     "비즈니스용 면(DCP-T730DW·DCP-T830DW·MFC-T930DW) 공통 소개"),
], LAS: [
    (2, "신뢰할 수 있는 비즈니스 파트너와 한 발 더 앞으로",
     ["브라더의 다양한 흑백 레이저 프린터와 복합기를 사용해 최고 수준의 인쇄 속도와 향상된 모바일 연결성, 혁신적인 비용 절감을 누려보세요."],
     (L2805,), [], ""),
    (2, "자원 절감에 최적화 — 인쇄는 두 배로, 용지는 절반만",
     ["자동 양면 인쇄*로 용지 사용량을 최대 50%까지 줄일 수 있습니다."], (L2805,), ["*"], ""),
    (2, "자원 절감에 최적화 — 더욱 효율적인 리소스 활용",
     ["N-in-1 인쇄를 통해 모든 용지를 최대한 활용하여 한 면당 최대 4페이지까지 출력할 수 있습니다."], (L2805,), [], ""),
    (2, "자원 절감에 최적화 — 토너 교체를 줄여 에너지 절약",
     ["해상도를 최적화해 토너 교체 횟수를 줄이면 사용량이 줄고 플라스틱 소모도 줄일 수 있습니다."], (L2805,), [], ""),
    (2, "지속적인 생산성 — 빠른 인쇄 속도",
     ["최대 34ppm**의 속도와 빠른 예열로 첫 장을 8.5초 내로 출력하여 작업 효율이 뛰어납니다."], (L2805,), ["**"], ""),
    (2, "지속적인 생산성 — 속삭이듯 조용히",
     ["저소음 모드로 소음과 에너지 소비를 줄일 수 있습니다."], (L2805,), [], ""),
    (2, "지속적인 생산성 — 간편한 연결",
     ["모바일 프린팅, Wi-Fi Direct와 같은 편리한 기능으로 간편하고 원활하게 작업할 수 있습니다. "
      "듀얼밴드 무선랜(2.4GHz, 5GHz)을 지원하여 빠른 속도를 제공합니다."], (L2805,), ["**"], ""),
    (4, "간편한 연결 — Brother Mobile Connect App·AirPrint·Mopria",
     ["언제든 Brother Mobile Connect App으로 간결한 워크플로를 누려보세요. Android 및 Apple 기기에서 인쇄, 스캔, 복사를 실행할 수 있습니다.",
      "OneDrive, Google Drive, SharePoint, OneNote 등 다양한 클라우드 서비스와 플랫폼 간 호환도 가능합니다.",
      "프린터와 동일한 네트워크 세그먼트에 연결된 AirPrint 지원 기기*에서 무선 인쇄가 가능합니다. Mac, iPhone, iPad와 호환 가능합니다.",
      "어디서나 모바일 기기를 통해 인쇄와 스캔을 실행할 수 있고 토너 잔량을 확인할 수 있습니다.",
      "프린터와 동일한 네트워크 세그먼트에 연결된 지원 가능한 모든 Android™ 기기에서 직접 무선 인쇄를 실행할 수 있습니다.",
      "* 동일 네트워크 연결 시"], (L2805,), [], ""),
    (4, "MFC-L2805DW 주요 특징",
     ["2.4/5.0GHz 무선 랜 및 Wi-Fi Direct", "50매 자동 문서 급지대", "자동 양면 인쇄 (A4 전용)", "모바일 및 클라우드 인쇄 기능",
      "250매 용지함", "최대 34ppm (A4 기준)", "한글 지원 LCD 디스플레이"], (L2805,), [], ""),
]}

# 검색어 보강 (항목 이름에 이 말이 있으면 붙임) — 사람이 묻는 말 ↔ 표 용어
SYNONYMS = [
    ("속도", "속도, 분당 매수, ipm, ppm"), ("첫 장", "첫 장 출력 시간, 웜업, FPOT"), ("해상도", "해상도, dpi, 화질"),
    ("양면", "양면 인쇄, 자동 양면, duplex"), ("메모리", "메모리, RAM, 용량"), ("디스플레이", "디스플레이, 화면, LCD, 액정"),
    ("크기", "크기, 치수, 사이즈, 가로 세로 높이, 무게"), ("무게", "무게, 중량, kg"), ("소음", "소음, dB, 데시벨, 조용"),
    ("전력", "전력, 소비 전력, W, 와트"), ("전원", "전원, 전압, V, Hz"), ("인터페이스", "인터페이스, 연결, 이더넷, 유선 LAN, 무선 LAN, Wi-Fi, USB"),
    ("용지함", "용지함, 급지, 용량, 매"), ("급지", "급지, 용지함, 매"), ("자동 문서 급지대", "ADF, 자동 문서 급지대, 원고 급지"),
    ("토너", "토너, 소모품, 출력 매수, 수명"), ("드럼", "드럼, 소모품, 수명"), ("잉크", "잉크, 잉크병, 소모품, 출력 가능 매수"),
    ("팩스", "팩스, FAX"), ("다이얼", "단축 다이얼, 스피드 다이얼, 그룹 다이얼, 팩스"), ("모뎀", "모뎀 속도, bps, kbps, 팩스"),
    ("운영", "운영체제, OS, Windows, macOS, Linux"), ("프로세서", "프로세서, CPU, MHz"),
]


def squash(s):
    return re.sub(r"\s+", "", s)


def foot_text(doc, key):
    t = FOOT[doc][key]
    return t + (SPEED_URL if doc == INK and key in SPEED_NOTES else "")


def check(pdfs):
    """옮겨 적은 원문 줄·각주·홍보 문장이 해당 쪽 PDF 글자에 있는지 (공백 무시). 풀이 줄은 대조하지 않는다."""
    bad = []
    for doc, rows in SPEC.items():
        for p, _, item, cells, feet, _ in rows:
            page = squash(pdfs[doc][p - 1].get_text())
            for _, lines in cells:
                bad += [(doc, p, item, s) for s in lines if s != NONE and squash(s) not in page]
            foot = squash(pdfs[doc][FOOT_PAGE[doc] - 1].get_text())
            bad += [(doc, p, item, f"각주 {k}") for k in feet if squash(FOOT[doc][k]) not in foot]
    for doc, rows in PROMO.items():
        for p, title, lines, *_ in rows:
            page = squash(pdfs[doc][p - 1].get_text())
            bad += [(doc, p, title, s[:30]) for s in lines if squash(s) not in page]
    return bad


def related(item):
    hits = [s for k, s in SYNONYMS if k in item]
    return f"\n관련 검색어: {'; '.join(dict.fromkeys(hits))}" if hits else ""


def base(doc, cid, p, title, section, content, models, ctype, now):
    return {
        "document_id": doc, "chunk_id": cid, "document_type": "brochure", "title": title, "section": section,
        "content": content, "applicable_models": list(models), "source_pdf_page": p, "printed_page": p,
        "related_pdf_pages": [], "source_url": None, "version": "브로슈어 (Day-5 공지 배포본)", "collected_at": now,
        "data_version": DATA_VERSION, "chunk_type": ctype,
    }


def build():
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    out = []
    for doc, rows in SPEC.items():
        for n, (p, group, item, cells, feet, notes) in enumerate(rows, 1):
            sec = f"사양표 > {group} > {item}" if group != item else f"사양표 > {item}"
            lines = [f"{', '.join(ms)}: {' '.join(vals)}" for ms, vals in cells]
            lines += [f"풀이: {s}" for s in notes]
            lines += [f"조건(각주 {k}): {foot_text(doc, k)}" for k in feet]
            models = [m for ms, _ in cells for m in ms]
            content = (f"[{NAME[doc]}({doc}) > {sec}] (브로슈어 {p}쪽 사양표 기준)\n" + "\n".join(lines) + related(item))
            out.append(base(doc, f"{doc}#p{p}#s{n:02d}", p, item, sec, content, dict.fromkeys(models), "spec_row", now))
    for doc, rows in PROMO.items():
        for n, (p, title, lines, models, feet, scope) in enumerate(rows, 1):
            body = "\n".join(lines) + "".join(f"\n조건(각주 {k}): {FOOT[doc][k]}" for k in feet)
            head = f"[{NAME[doc]}({doc}) > 소개 > {title}] (브로슈어 {p}쪽)\n적용 모델: {', '.join(models)}"
            head += f"\n범위: {scope}" if scope else ""
            out.append(base(doc, f"{doc}#p{p}#b{n:02d}", p, title, f"소개 > {title}", f"{head}\n{body}", models, "promo", now))
    return out


BW = re.compile(r"^(최대 )?(.+?)\(흑백\) 및 (.+?)\(컬러\)$")
COND = re.compile(r"^([^:/]{1,20}): (.+)$")   # 풀이 줄 "A4: 최대 34 ppm / Letter: 최대 36 ppm" → 조건별 값


def records(rows):
    """같은 검수 데이터(SPEC)에서 모델 × 항목 × 조건 × 출처 조회 레코드. 행 청크와 chunk_id로 연결된다."""
    ids = {(r["document_id"], r["source_pdf_page"], r["section"]): r["chunk_id"] for r in rows}
    out = []
    for doc, spec in SPEC.items():
        for p, group, item, cells, feet, notes in spec:
            sec = f"사양표 > {group} > {item}" if group != item else f"사양표 > {item}"
            split = [m.groups() for s in notes for part in s.split(" / ") if (m := COND.match(part.strip()))]
            if not split and (m := BW.match(" ".join(cells[0][1]))):   # "최대 X(흑백) 및 Y(컬러)" → 흑백/컬러 레코드
                split = [("흑백", f"{m[1]}{m[2]}".strip()), ("컬러", f"{m[1]}{m[3]}".strip())]
            for ms, vals in cells:
                raw = " ".join(vals)
                pairs = split if split and raw != NONE else [(None, raw)]
                for model in ms:
                    for cond, value in pairs:
                        out.append({
                            "model": model, "document_id": doc, "source_pdf_page": p, "group": group, "item": item,
                            "condition": cond, "value": value, "raw_value": raw, "available": raw != NONE,
                            "footnotes": [{"mark": k, "text": foot_text(doc, k)} for k in feet],
                            "chunk_id": ids[(doc, p, sec)], "data_version": DATA_VERSION,
                        })
    return out


def demo(rows):
    """함정 값 자가 점검 — 병합 셀·비대상 열 처리가 깨지면 실패."""
    by = {(r["document_id"], r["title"], r["source_pdf_page"]): r["content"] for r in rows}
    assert "DCP-T730DW: 128MB" in by[(INK, "메모리", 6)]
    assert "15.5 ipm(컬러)" in by[(INK, "인쇄 속도(ESAT)", 6)] and "9.0 ipm" not in by[(INK, "인쇄 속도(ESAT)", 6)]
    assert "DCP-T830DW, MFC-T930DW: 최대 17.0 ipm(흑백) 및 16.5 ipm(컬러)" in by[(INK, "인쇄 속도(ESAT)", 7)]
    assert "(9.6kg)" in by[(INK, "제품 크기", 7)] and "(9.7kg)" in by[(INK, "제품 크기", 7)]
    assert "MFC-L2805DW: 120 매" in by[(LAS, "출력 용지함 (인쇄면이 아래로)", 5)]
    assert "MFC-L2805DW: 250 매" in by[(LAS, "표준 용지함", 5)]
    all_text = "\n".join(r["content"] for r in rows)
    for bad in ("HL-L2400D", "DCP-T236", "DCP-T436W", "DCP-T536DW", "150 매", "64 MB", "7.1 kg", "440 W"):
        assert bad not in all_text, bad
    assert len({r["chunk_id"] for r in rows}) == len(rows)
    rec = {(r["model"], r["item"], r["condition"]): r for r in records(rows)}
    assert rec[(L2805, "인쇄 속도 (A4/Letter)", "A4")]["value"] == "최대 34 ppm"
    assert rec[(L2805, "인쇄 속도 (A4/Letter)", "Letter")]["value"] == "최대 36 ppm"
    assert rec[(T930, "제품 크기", None)]["raw_value"].endswith("(9.7kg)")
    assert rec[(T830, "모뎀 속도", None)]["available"] is False
    assert rec[(T930, "모뎀 속도", None)]["value"] == "14.4kbps"
    assert rec[(T730, "인쇄 속도(ESAT)", "컬러")]["value"] == "최대 15.5 ipm"
    assert rec[(T830, "복사 속도(FCOT)", "흑백")]["value"] == "최대 10.5초"   # "14.4kbps = 14,400bps"는 조건 분리 대상 아님


if __name__ == "__main__":
    pdfs = {d: pymupdf.open(ROOT / f"data/raw/{d}.pdf") for d in (INK, LAS)}
    bad = check(pdfs)
    if bad:
        sys.exit("원문 대조 실패:\n" + "\n".join(map(str, bad)))
    rows = build()
    demo(rows)
    OUT.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    recs = records(rows)
    REC.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in recs), encoding="utf-8")
    kinds = {k: sum(r["chunk_type"] == k for r in rows) for k in ("spec_row", "promo")}
    print(f"{len(rows)} chunks {kinds} → {OUT.relative_to(ROOT)}, {len(recs)} records → {REC.relative_to(ROOT)} "
          "(원문 대조·함정 값 점검 통과)")
