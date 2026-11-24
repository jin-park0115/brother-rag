# 사양 사실(facts) 스키마 `facts_v1` — 잉크젯·레이저 공통 (초안)

- 담당: A(잉크젯 `facts_inkjet.jsonl`) · C(레이저 `facts_laser.jsonl`) — **같은 스키마**
- 위치: `data/processed/facts_inkjet.jsonl`, `data/processed/facts_laser.jsonl` (Git 제외, 생성 스크립트·스키마만 커밋)
- 목적: 사양표에서 **원문으로 확인한** 모델·기능·수치·단위·조건·각주·페이지를 구조화 → 검색 보강·답변 검증·평가 정답 확인에 사용
- 원칙: **미확인·상충 값은 확정하지 않는다** (`verification_status`로 표시, 값은 `claims`에 모두 남김). `docs/interfaces.md`의 "모델별 사양 레코드"를 확장한 형식

## 레코드 1개 = (기능, 항목, 적용 모델 묶음) 하나

| 필드 | 타입 | 설명 |
|---|---|---|
| `schema_version` | str | `facts_v1` |
| `fact_id` | str | `문서ID#fact#NNN` (유일) |
| `document_id` | str | `MAN-INKJET-CVT830` / `MAN-LASER-CVL2508` |
| `feature` | str | 기능·부품 (예: `자동 문서 공급장치(ADF)`, `다용도 용지함`, `팩스`) |
| `attribute` | str | 항목 (예: `ADF 길이`, `최대 용지 용량`, `지원 모델`) |
| `fact_type` | str | `spec_value`(수치·값) / `availability`(적용 모델 목록에 있는지) |
| `applies_to` | list | 이 사실이 적용되는 **대상 10개 중** 모델 |
| `not_listed` | list | `availability`일 때 같은 문서 대상 모델 중 **적용 목록에 없는** 모델 (공식 DEV-06 기준: 적용 목록에 없음 = 지원하지 않음. 근거를 인용해 답하는 경우이며 거절이 아님) |
| `claims` | list | 근거별 주장 (아래). 상충이면 2개 이상 |
| `verification_status` | str | `verified` / `conflicting_sources` / `unverified` |
| `note` | str\|null | 답변 시 주의점 (예: "두 근거를 함께 제시") |
| `chunk_data_version` | str | `source_chunk_id`를 만든 청크 버전 (예: `a_chunk800_v1.6`) |
| `checked_by`, `checked_at` | str | 원문 확인한 사람·날짜 |

### `claims[]`

| 필드 | 설명 |
|---|---|
| `value` | 원문 값 (숫자면 숫자, 범위는 문자열 `"148 - 355.6"`, `availability`는 `true`) |
| `unit` | `mm`, `매`, `MB`, `W` 등 (없으면 null) |
| `condition` | 값이 성립하는 조건 (용지 종류·크기, 단면/양면 등) |
| `footnote` | 연결된 각주 원문 (다른 쪽이면 내용에 쪽 표시) |
| `location` | **안정적인 원문 위치**: `document_id`, `source_pdf_page`, `printed_page`, `section`, `table_or_row` |
| `source_chunk_id` | 이 값을 담은 청크 ID (청킹 버전이 바뀌면 `location` 기준으로 다시 매핑) |
| `quote_cells` | 원문 칸 단위 인용 (표는 칸이 떨어져 있어 칸마다 그대로) — 검증 스크립트가 PDF 해당 쪽에 실제로 있는지 확인 |

## chunk_id 연결 방법

1. 사실은 **원문 위치(`location`)가 기준**이고 `source_chunk_id`는 보조 링크 — 청킹이 바뀌어 ID가 달라져도 위치로 다시 찾는다 (평가 문항의 `gold_evidence_locations`와 같은 방식).
2. `chunk_data_version`이 현재 `chunks.meta.json`의 버전과 다르면 `source_chunk_id`를 다시 매핑한다.
3. 검증(자동): ① `source_chunk_id`가 현재 청크 파일에 있는지 ② `quote_cells`가 `source_pdf_page` 원문에 있는지 ③ `applies_to ∪ not_listed` ⊆ 대상 모델.

## 상충 예시 (`conflicting_sources`)

DCP-T830DW 다용도 용지함 일반 용지 A4: 61p "80(A4/Letter 이하)" · 459p "최대 80매" vs 460p 각주 3 "Letter/A4 크기 이상 1매" → `claims` 3개, 값 확정 안 함.

## 샘플 `facts_inkjet.jsonl` (11개, 원문 검증 통과)

ADF 지원 목록·너비·길이(T730 / T830 계열), 다용도 용지함 A4 상충·지원 모델, 수동 급지 슬롯 1매(T530·T730), 메모리 128MB, 팩스 지원 목록(MFC-T930DW)·메모리 전송 170매, 유선 LAN 지원 목록.

## 정할 것 (C와)

- `fact_type` 종류를 더 늘릴지 (예: `procedure_step`) — 지금은 사양표만
- 사용처: (a) 검색 후보에 사실 청크로 추가 (b) 생성 후 답변 수치 검증 (c) 평가 정답 확인 — Day 3~4에 하나씩 시험
