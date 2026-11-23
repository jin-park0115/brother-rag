"""C / 레이저 청크 검사 — 사양표 사실이 원본 페이지·모델과 맞는지. 실행: python tests/test_laser_chunks.py

기대값은 PDF 원문(MAN-LASER-CVL2508)에서 직접 확인한 것. 정답 데이터를 청크에 넣는 게 아니라 청킹이 원문을 맞게 옮겼는지 보는 검사.
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import pymupdf  # noqa: E402

import laser_chunking as L  # noqa: E402

chunks, report = L.build()
facts = [c for c in chunks if c.get("chunk_type") == "table_row"]
OUT = ["HL-L2480DW", "DCP-L2680DW", "MFC-L2800DW", "MFC-L2820DW", "MFC-L2880DW", "MFC-L2880DWXL", "MFC-L2920DW"]


def fact(page, title_part, value_part):
    hits = [f for f in facts if f["source_pdf_page"] == page and title_part in f["title"] and value_part in f["content"]]
    assert len(hits) == 1, (page, title_part, value_part, [h["title"] for h in hits])
    return hits[0]


# 1) 기능 지원 행 — 행마다 적용 모델이 다름 (오늘 틀리던 Q07·Q09·양면 팩스)
assert fact(624, "자동 문서 공급장치(ADF)", "최대 50매")["row_models"] == ["DCP-L2640DW", "MFC-L2805DW", "MFC-L2885DW"]
assert fact(625, "자동 양면 송신", "가능 (ADF에서)")["row_models"] == ["MFC-L2885DW"]
assert fact(625, "양면 인쇄 수신", "Yes")["row_models"] == ["MFC-L2805DW", "MFC-L2885DW"]
assert fact(627, "자동 양면 스캔", "가능 (ADF에서)")["row_models"] == ["MFC-L2885DW"]
assert fact(626, "자동 양면 복사", "가능 (ADF에서)")["row_models"] == ["MFC-L2885DW"]
assert "DCP-L2605DW" in fact(624, "자동 문서 공급장치(ADF)", "최대 50매")["content"].split("목록에 없는")[1]  # '목록에 없음' 근거
assert fact(627, "LAN", "10Base-T")["row_models"] == ["DCP-L2605DW", "DCP-L2640DW", "MFC-L2805DW", "MFC-L2885DW"]  # HL-L2464DW 유선 LAN 목록에 없음

# 2) 수치 — 모델별 값
assert fact(627, "단면 인쇄", "분당 최대 28페이지(A4 크기)")["row_models"] == ["HL-L2464DW"]
assert fact(627, "단면 인쇄", "분당 최대 30페이지(A4 크기)")["row_models"] == ["DCP-L2605DW"]
assert fact(627, "단면 인쇄", "분당 최대 34페이지(A4 크기)")["row_models"] == ["DCP-L2640DW", "MFC-L2805DW", "MFC-L2885DW"]
assert fact(622, "피크", "약 920 W")["source_pdf_page"] == 622
assert fact(622, "메모리 용량", "128 MB")["row_models"] == ["HL-L2464DW"]
assert fact(622, "메모리 용량", "256 MB")["row_models"] == ["DCP-L2605DW", "DCP-L2640DW", "MFC-L2805DW", "MFC-L2885DW"]
assert fact(622, "복사", "약 490 W")["row_models"] == ["DCP-L2640DW", "MFC-L2885DW"]  # 쪽이 바뀌며 값만 623p로 넘어간 행
assert fact(623, "최대 절전", "약 0.7 W")["row_models"] == ["MFC-L2885DW"]               # 테두리 없는 623p
assert fact(623, "중량", "11.8 kg")["row_models"] == ["MFC-L2885DW"]
assert fact(626, "메모리 전송", "최대 500페이지")["row_models"] == ["MFC-L2885DW"]
assert fact(626, "메모리 전송", "최대 400페이지")["row_models"] == ["MFC-L2805DW"]

# 3) 대상 외 모델 혼입 없음, 빈 적용 모델 없음, ID 유일
assert all(c["applicable_models"] for c in chunks)
assert not any(m in OUT for c in chunks for m in c["applicable_models"])
assert not any(m in f["content"] for f in facts for m in OUT), "사실 청크 본문에 대상 외 모델"
assert len({c["chunk_id"] for c in chunks}) == len(chunks)
assert all(c["document_id"] == "MAN-LASER-CVL2508" and isinstance(c["source_pdf_page"], int) for c in chunks)

# 4) 전제 확인: '관련 모델' 목록은 최대 2줄 (A 파서가 다음 1줄만 이어 읽음 → 3줄이면 모델이 빠짐)
pdf = pymupdf.open(L.ROOT / "data/raw/MAN-LASER-CVL2508.pdf")
for page in pdf:
    lines = [l.strip() for l in page.get_text().splitlines() if l.strip()]
    for j, l in enumerate(lines):
        if l.startswith("관련 모델"):
            assert not (l.endswith("/") and lines[j + 1].endswith("/")), "관련 모델 목록이 3줄 이상"
            break

print("OK", report)

# 5) '목록에 없음'은 항목 전체 기준 — 여러 행으로 나뉜 항목(단면 속도)에선 아무 행에도 쓰지 않음 (Q10 오답 원인)
for f in facts:
    if f["source_pdf_page"] == 627 and "단면 인쇄" in f["title"]:
        assert "목록에 없는" not in f["content"], f["content"]
assert "목록에 없는 대상 레이저 모델: HL-L2464DW" in fact(627, "LAN", "10Base-T")["content"]  # LAN은 항목 전체에 HL 없음
print("OK 목록에 없음 = 항목 기준")

# 6) 각주 조건 보존 (#31 리뷰) — 다른 쪽 각주는 related_pdf_pages로 연결
res = fact(626, "Resolution", "600 x 600 dpi(ADF에서)")
assert "각주1(PDF 627쪽): ADF 모델만 해당" in res["content"] and 627 in res["related_pdf_pages"]
assert "ISO/IEC 24734" in fact(627, "단면 인쇄", "분당 최대 28페이지(A4 크기)")["content"]
assert "대각선 방향으로 측정" in fact(622, "액정 디스플레이", "2.7인치")["content"]
assert not any(re.search(r"(?<=\S)\s[1-9]$", v) for f in facts for v in f["content"].splitlines() if not v.startswith("각주"))  # 값 끝 각주 번호는 뗌
print("OK 각주")
