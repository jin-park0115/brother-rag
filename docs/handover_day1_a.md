# Day 1 · A 인계 자료 (2026-11-23)

- 샘플 청크: `data/processed/sample_chunks.jsonl` (10개, Git 제외 폴더 → Slack으로 공유)
- 샘플 질문: `evaluation/a_sample_questions.jsonl` (4개: 답 있음 3 + 근거 없음 1)
- 모델 기준: `config/model_catalog.json`(대상 10개 코드 리스트, 라우터가 읽음) + `config/model_scope.json`(PDF 소속·범위 밖 모델·쪽수 보정) · PDF 점검: `docs/pdf_extraction_check.md`

## 1. 청크 필드 설명 (`docs/interfaces.md` 기준 + 제안 필드)

| 필드 | 설명 |
|---|---|
| `document_id` | 공식 문서 ID. `MAN-INKJET-CVT830` / `MAN-LASER-CVL2508` |
| `chunk_id` | `문서ID#p{PDF쪽}#{순번2자리}` (예: `MAN-LASER-CVL2508#p625#01`). 유일 |
| `title` / `section` | 표·절 제목 / `Home >` 경로에서 가져온 절 위치 |
| `content` | **PDF 원문**. 표 행은 `[표 제목] 상위 칸 > 행 이름 (원문 모델 목록): 값`, 각주 표시는 `[각주N]`, 각주 원문은 같은 청크 아래 `각주N(PDF 쪽): …`로 붙임 |
| `applicable_models` | 그 정보가 **적용되는** 대상 10개 모델만 (원문 목록에서 범위 밖 모델 제거). 원문에 언급만 된 모델은 넣지 않음 |
| `source_pdf_page` / `printed_page` | PDF 뷰어 쪽수 / 인쇄 쪽수 (잉크젯 −6, 레이저 −7). 제출 `pdf_page`에는 **source_pdf_page** 사용 |
| `related_pdf_pages` | 각주 정의나 표 제목이 이어지는 페이지 (예: 459 → 460) |
| `conflict_pdf_pages` | **(제안)** 설명서 안에서 상충하는 다른 근거 페이지 (예: 61 ↔ 459·460) |
| `chunk_type` | **(제안)** `table_row` / `footnote` / `procedure` |
| `verification_status` | `verified` / `conflicting_sources` |
| `preservation_example` | 보존 방식 예시 표시 (`table_row`=`#p459#02`, `footnote`=`#p460#01`, `procedure`=`#p379#01`) |
| `ref_b_sample` | 다라님 B 샘플(`b-sample-NN`)과 같은 구간 표시 (재색인 비교용) |
| `row_models` | (선택) 한 청크에 여러 행이 있고 행마다 적용 모델이 다를 때 행별 모델 |

## 2. B 인계 — 정답 근거 청크 3개

| 질문 | 정답 근거 chunk_id |
|---|---|
| A-S01 DCP-T730DW vs DCP-T830DW ADF 문서 길이 | `MAN-INKJET-CVT830#p459#01` |
| A-S02 DCP-T830DW 다용도 용지함 A4 80매? | `MAN-INKJET-CVT830#p61#01`, `#p459#02`, `#p460#01` (3개 모두 Top 5에 들어와야 함) |
| A-S03 MFC-L2805DW ADF 자동 양면 팩스 송신 | `MAN-LASER-CVL2508#p625#01` |

확인 부탁: 이 형식(긴 원문, `\n` 줄바꿈 포함)으로 색인·검색이 되는지, chunk_id가 유일한지.

## 3. C 인계 — 질문·모델·정답·PDF 페이지

| ID | 질문 | 모델 | 기대 답 (요지) | PDF 쪽 (인쇄) |
|---|---|---|---|---|
| A-S01 | DCP-T730DW와 DCP-T830DW의 ADF 문서 길이 차이는? | DCP-T730DW, DCP-T830DW | T730DW 210~355.6mm / T830DW 148~355.6mm, 297mm 초과는 1장씩 | 459 (453) |
| A-S02 | DCP-T830DW 다용도 용지함에 A4 일반 용지 80매 넣어도 되나요? | DCP-T830DW | **상충 — 둘 다 제시**: 61p "A4/Letter 이하 80매" vs 460p 각주 3 "Letter/A4 이상 1매" | 61 (55), 459 (453), 460 (454) |
| A-S03 | MFC-L2805DW는 ADF 자동 양면 팩스 송신이 되나요? | MFC-L2805DW | 자동 양면 송신 목록에 **없음** (미지원 단정 X), 양면 인쇄 수신은 있음 | 625 (618) |
| A-S04 | MFC-L2805DW 국내 평균 수리비는? | MFC-L2805DW | 거부 (`abstained=true`) | — |

확인 부탁: 답변의 `evidence[].pdf_page`가 위 PDF 쪽과 일치하는지.
