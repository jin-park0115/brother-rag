"""A / 잉크젯 사양 사실 facts_inkjet.jsonl (스키마 facts_v1 — docs/facts_schema.md)

값은 PDF 원문에서 사람이 확인한 것만 넣는다. 상충 값은 확정하지 않고 claims에 모두 남긴다.
실행: python src/facts_inkjet.py  → data/processed/facts_inkjet.jsonl + 자동 검증
  (① source_chunk_id가 chunks_inkjet.jsonl에 있는지 ② quote_cells가 해당 PDF 쪽 원문에 있는지 ③ 모델이 대상 10개 안인지)
"""
import json
import re
from pathlib import Path

import pymupdf

ROOT = Path(__file__).resolve().parents[1]
DOC = "MAN-INKJET-CVT830"
OFF = 6
DV = "a_chunk800_v1.8"
INK = ["DCP-T530DW", "DCP-T730DW", "DCP-T830DW", "DCP-T835DW", "MFC-T930DW"]

def claim(value, unit, page, chunk_id, quote, condition=None, footnote=None, section=None, row=None):
    return {"value": value, "unit": unit, "condition": condition, "footnote": footnote,
            "location": {"document_id": DOC, "source_pdf_page": page, "printed_page": page - OFF,
                         "section": section, "table_or_row": row},
            "source_chunk_id": chunk_id,
            # 원문 칸 단위 인용 (표는 칸이 떨어져 있어서 칸마다 그대로 옮김)
            "quote_cells": [q.strip() for q in quote.split(" | ")]}

CHECKED = {12: "2026-11-24", 13: "2026-11-24"}   # 사실별 확인 날짜 (기본 11/23)


def fact(n, feature, attribute, kind, models, claims, status="verified", note=None):
    return {"schema_version": "facts_v1", "fact_id": f"{DOC}#fact#{n:03d}", "document_id": DOC,
            "feature": feature, "attribute": attribute, "fact_type": kind,
            "applies_to": models, "not_listed": [m for m in INK if m not in models] if kind == "availability" else [],
            "claims": claims, "verification_status": status, "note": note,
            "chunk_data_version": DV, "checked_by": "A", "checked_at": CHECKED.get(n, "2026-11-23")}

F = [
 fact(1, "자동 문서 공급장치(ADF)", "지원 모델(ADF 너비 행 적용 목록)", "availability",
      ["DCP-T730DW", "DCP-T830DW", "DCP-T835DW", "MFC-T930DW"],
      [claim(True, None, 459, "MAN-INKJET-CVT830#p459#03",
             "ADF 너비 | 139.7 - 215.9mm",
             section="문서 크기 사양", row="ADF 너비")],
      note="DCP-T530DW는 적용 목록에 없음 → 공식 DEV-06 기준 '목록에 없음 = 지원하지 않음'으로 근거를 들어 답한다 (거절 아님)"),
 fact(2, "자동 문서 공급장치(ADF)", "ADF 너비", "spec_value",
      ["DCP-T730DW", "DCP-T830DW", "DCP-T835DW", "MFC-T930DW"],
      [claim("139.7 - 215.9", "mm", 459, "MAN-INKJET-CVT830#p459#03", "139.7 - 215.9mm",
             section="문서 크기 사양", row="ADF 너비")]),
 fact(3, "자동 문서 공급장치(ADF)", "ADF 길이", "spec_value", ["DCP-T730DW"],
      [claim("210 - 355.6", "mm", 459, "MAN-INKJET-CVT830#p459#04", "DCP-T730DW/DCP-T735DW 210 - 355.6mm",
             footnote="각주1: 297mm보다 큰 문서는 한 번에 한 페이지만 급지해야 합니다.",
             section="문서 크기 사양", row="ADF 길이")]),
 fact(4, "자동 문서 공급장치(ADF)", "ADF 길이", "spec_value", ["DCP-T830DW", "DCP-T835DW", "MFC-T930DW"],
      [claim("148 - 355.6", "mm", 459, "MAN-INKJET-CVT830#p459#05",
             "DCP-T830DW/DCP-T835DW/MFC-T930DW/MFC-T935DW 148 - 355.6mm",
             footnote="각주1: 297mm보다 큰 문서는 한 번에 한 페이지만 급지해야 합니다.",
             section="문서 크기 사양", row="ADF 길이")]),
 fact(5, "다용도 용지함", "일반 용지 최대 적재량 (A4)", "spec_value", ["DCP-T830DW", "DCP-T835DW", "MFC-T930DW"],
      [claim(80, "매", 61, "MAN-INKJET-CVT830#p61#02", "80(A4/Letter | 이하) | 1(A4/Letter | 보다 큰 용지)",
             condition="일반·재생 용지, A4/Letter 이하", footnote="각주1: 일반 용지 사용 시 80gsm.",
             section="용지함 용량", row="다용도 용지함"),
       claim(80, "매", 459, "MAN-INKJET-CVT830#p459#14", "최대 80매, 80gsm 일반 용지",
             condition="80gsm 일반 용지 최대 용량", section="인쇄 용지 사양", row="다용도 용지함 > 최대 용지 용량"),
       claim(1, "매", 460, "MAN-INKJET-CVT830#p460#01", "한 번에 Letter/A4 크기 이상인 용지 1매만 다용도 용지함에 넣을 수 있습니다.",
             condition="Letter/A4 크기 이상 (459p 표의 각주 3)", footnote="각주 3",
             section="인쇄 용지 사양", row="각주 3")],
      status="conflicting_sources",
      note="A4가 61p에선 '이하(80매)', 460p 각주 3에선 '이상(1매)'에 걸림 → 값을 하나로 정하지 말고 두 근거를 함께 제시"),
 fact(6, "다용도 용지함", "지원 모델", "availability", ["DCP-T830DW", "DCP-T835DW", "MFC-T930DW"],
      [claim(True, None, 459, "MAN-INKJET-CVT830#p459#14", "다용도 용지함 | MFC-T930DW/ | MFC-T935DW)",
             section="인쇄 용지 사양", row="다용도 용지함")]),
 fact(7, "수동 급지 슬롯", "최대 용지 용량", "spec_value", ["DCP-T530DW", "DCP-T730DW"],
      [claim(1, "매", 460, "MAN-INKJET-CVT830#p460#04",
             "최대 1매",
             section="인쇄 용지 사양", row="수동 급지 슬롯 > 최대 용지 용량")],
      note="항목 이름(모델 목록)이 459p→460p로 넘어감. v1.7부터 459p 행 청크(#p459#15·16)도 다음 쪽의 완성된 목록으로 채워 같은 범위(DCP-T530DW·T730DW)"),
 fact(8, "메모리", "메모리 용량", "spec_value", INK,
      [claim(128, "MB", 456, "MAN-INKJET-CVT830#p456#05", "메모리 용량 | 128MB", section="일반 사양", row="메모리 용량")],
      note="표에 모델 구분 없음"),
 fact(9, "팩스", "지원 모델", "availability", ["MFC-T930DW"],
      [claim(True, None, 460, "MAN-INKJET-CVT830#p460#02", "이 기능은 MFC-T930DW/MFC-T935DW에서 사용할 수 있습니다.",
             section="팩스 사양", row="소제목 아래 안내")],
      note="DCP 4종은 팩스 사양 적용 목록에 없음"),
 fact(10, "팩스", "메모리 전송", "spec_value", ["MFC-T930DW"],
      [claim(170, "매", 460, "MAN-INKJET-CVT830#p460#20", "메모리 전송 | 최대 170매",
             footnote="각주1: '페이지'는 'ITU-T 테스트 차트 #1'(일반적인 비즈니스 레터, 표준 해상도, MMR 코드)을 말합니다.",
             section="팩스 사양", row="메모리 전송")]),
 fact(11, "유선 LAN", "지원 모델(인터페이스 LAN 행 적용 목록)", "availability", ["DCP-T830DW", "DCP-T835DW", "MFC-T930DW"],
      [claim(True, None, 462, "MAN-INKJET-CVT830#p462#10",
             "이더넷 UTP 케이블 범주 5 이상을 사용하십시오.",
             section="인터페이스 사양", row="LAN")]),
 fact(12, "잉크(교체용 소모품)", "교체용 잉크병 모델명", "spec_value", INK,
      [claim("BTD100BK / BTD100Y / BTD100C / BTD100M", None, 464, "MAN-INKJET-CVT830#p464#01",
             "<검정 잉크병> BTD100BK | <노랑 잉크병> BTD100Y | <청색 잉크병> BTD100C | <적색 잉크병> BTD100M",
             section="소모품 사양", row="교체용 소모품")],
      note="표에 모델 구분 없음 → 잉크젯 5종 공통. 검정·노랑·청색·적색 4색 개별 잉크 탱크"),
 fact(13, "잉크(교체용 소모품)", "잉크병 1병당 대략 산출량", "spec_value", INK,
      [claim(7500, "페이지", 464, "MAN-INKJET-CVT830#p464#01", "검정 - 약 7500페이지",
             condition="검정 잉크병", footnote="각주1: ISO/IEC 24712 테스트 패턴, Brother 자체 방법론 추정 (ISO/IEC 24711 기준 아님)",
             section="소모품 사양", row="사용 수명"),
       claim(5000, "페이지", 464, "MAN-INKJET-CVT830#p464#01", "노랑, 청색 및 적색 - 약 5000페이지",
             condition="노랑·청색·적색 잉크병", footnote="각주1: ISO/IEC 24712 테스트 패턴, Brother 자체 방법론 추정 (ISO/IEC 24711 기준 아님)",
             section="소모품 사양", row="사용 수명")],
      note="'약' 값이고 각주 조건을 함께 말한다. 처음 보급하는 병은 잉크 시스템 초기화로 실제 용량이 교체용보다 낮을 수 있음(같은 쪽 본문)"),
]


def validate(facts):
    targets = set(json.loads((ROOT / "config/model_catalog.json").read_text(encoding="utf-8")))
    chunk_file = ROOT / "data/processed/chunks_inkjet.jsonl"
    chunks = {c["chunk_id"]: c["content"] for c in map(json.loads, filter(str.strip,
              chunk_file.read_text(encoding="utf-8").splitlines()))} if chunk_file.exists() else None
    ids = set(chunks) if chunks is not None else None
    pdf = pymupdf.open(ROOT / f"data/raw/{DOC}.pdf")
    norm = lambda t: re.sub(r"\s+", "", t)
    problems = []
    for f in facts:
        if not set(f["applies_to"]) | set(f["not_listed"]) <= targets:
            problems.append((f["fact_id"], "대상 외 모델"))
        for c in f["claims"]:
            page = norm(pdf[c["location"]["source_pdf_page"] - 1].get_text())
            miss = [q for q in c["quote_cells"] if norm(q) not in page]
            if miss:
                problems.append((f["fact_id"], f"원문에 없음: {miss}"))
            if ids is not None and c["source_chunk_id"] not in ids:
                problems.append((f["fact_id"], f"청크 없음: {c['source_chunk_id']} (chunking.py 다시 실행 또는 매핑 수정)"))
            elif ids is not None:
                # v1.7: ID만 있고 내용이 다른 청크를 가리키는 경우(청크 번호가 밀림)도 잡는다
                body = norm(re.sub(r"\[각주\d\]", "", chunks[c["source_chunk_id"]]))
                keys = c["quote_cells"] + [c["location"]["table_or_row"] or ""]
                if not any(k and norm(k) in body for k in keys):
                    problems.append((f["fact_id"], f"청크 내용 불일치: {c['source_chunk_id']} (청크 번호가 바뀌었는지 확인)"))
    assert len({f["fact_id"] for f in facts}) == len(facts), "중복 fact_id"
    return problems, ids is not None


def main(out=ROOT / "data/processed/facts_inkjet.jsonl"):
    problems, checked_chunks = validate(F)
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in F), encoding="utf-8")
    print(f"{len(F)} facts → {out}  (청크 ID 검사: {'O' if checked_chunks else '생략 — chunks_inkjet.jsonl 없음'})")
    for p in problems:
        print("⚠️", *p)
    if not problems:
        print("OK 원문 검증 통과")


if __name__ == "__main__":
    main()
