# Brother RAG — Day 2 B 검색 구현 및 검증 보고서

- **작성 기준일:** 2026-11-23
- **담당:** B (Vector / BM25 / Hybrid 검색)
- **작업 브랜치:** `feature/dara-day2` (터미널에서 확인; 현재 커밋·푸시는 미실행)
- **사용 데이터:** A+C 통합 `data/processed/chunks.jsonl`의 1,671개 청크
- **Chroma 컬렉션:** `brother_vector_ac_v1` (`data/indexes/chroma_v1`)
- **보고서 근거:** VS Code PowerShell에서 실행한 명령 및 사용자가 공유한 터미널 출력. 저장된 코드·로그 파일을 직접 열어 독립 감리한 결과는 아님.

## 1. 작업 목적과 담당 범위

A+C가 PDF를 청크로 나누어 준비한 뒤, B는 사용자 질문에 적합한 **근거 청크를 검색**한다. 이번 작업은 청킹 자체를 변경하는 것이 아니라, 기존 Chroma 인덱스를 활용한 Vector 검색에 BM25를 추가하고 RRF 기반 Hybrid 검색을 구현·검증하는 것이다.

- **Vector:** 임베딩 기반 의미 검색.
- **BM25:** Kiwi로 한국어를 토큰화한 뒤 단어 일치도를 기준으로 검색.
- **Hybrid:** Vector/BM25의 검색 순위를 Reciprocal Rank Fusion(RRF)으로 결합. 동일한 `chunk_id`는 중복 제거.

## 2. 구현·환경

| 구분 | 내용 및 상태 |
|---|---|
| 통합 청크 | 1,671개, 로컬 Chroma 저장 확인 |
| 임베딩 | `text-embedding-3-small` 기반 기존 색인 사용. 이번 수정 단계에서 1,671개를 재임베딩하지 않음 |
| 패키지 | `rank-bm25==0.2.2`, `kiwipiepy==0.25.1` 로컬 가상환경에 설치 확인 |
| `src/bm25_search.py` | Chroma 문서 로딩, Kiwi 토큰화, BM25 점수 계산, 모델 필터 적용, 청크 ID 기반 후보 출력 |
| `src/hybrid_search.py` | Vector + BM25 각각 최대 20개 후보, 기본 `rrf_k=60`, ID 중복 제거 및 최종 Top 5 |
| `src/retriever.py` | `mode="vector"` 및 `mode="hybrid"` 선택 가능. 결과 필드명은 `retrieval_mode` |
| `src/query_classifier.py` | 사양/수치, 절차, 모델 비교, 복합 조건 규칙 분류. **검색 모드 자동 전환은 미적용** |
| `src/build_index.py` | `row_models`, `chunk_type` 메타데이터 저장 및 모델별 플래그 생성 로직 수정 |
| `src/vector_search.py` | `v3_row_model_flags` 스키마 허용 변경 |
| Chroma 메타데이터 | 1,671개 수정 완료, `meta_schema=v3_row_model_flags` 확인 |

**의존성 반영 확인:** `requirements.txt`에 `rank-bm25==0.2.2`, `kiwipiepy==0.25.1`을 추가했고, `pip check`에서 `No broken requirements found.`를 확인했다. 다만 새 환경에서의 설치 검증은 별도 필요하다.

## 3. 발견한 모델 필터 오류와 수정

원본 `chunks.jsonl`에는 `row_models`와 `chunk_type`이 있었으나 Chroma 메타데이터에는 없었다. 이전에는 `applicable_models`로만 모델을 거르기 때문에 **사양표 행에 실제로 적용되지 않는 모델의 값이 검색될 수 있었다.**

| 청크 ID | 원본 `row_models` 적용 대상 | MFC-L2805DW 검색 허용 |
|---|---|---|
| `MAN-LASER-CVL2508#p623#f17` | MFC-L2805DW 포함 | `True` |
| `MAN-LASER-CVL2508#p623#f18` | MFC-L2885DW만 | `False` |
| `MAN-LASER-CVL2508#p622#f08` | MFC-L2805DW 포함 | `True` |

기존 1,671개 벡터의 **메타데이터만 업데이트**한 결과:

```text
METADATA_UPDATED: 1671
CHROMA_CHUNKS: 1671
BUILD_INDEX_UPDATED: True
VECTOR_SEARCH_UPDATED: True
CHROMA_SCHEMA: v3_row_model_flags
```

BM25 재검색에서 `#p623#f18`은 제외되었고 `#p622#f08`은 유지되었다. 이는 **이번 사례에 대한 필터 검증**이며, 모든 모델·행의 정확성을 증명하지는 않는다.

## 4. 검색 품질 검증 — 정답이 알려진 1개 질문

**질문:** `MFC-L2805DW의 최대 소비 전력은 몇 W인가요?`
**정답 근거:** `MAN-LASER-CVL2508#p622#f08` / PDF 622쪽 / `피크 약 920 W`.

| 검색 방식 | 정답 근거 순위 | Hit@5 | 비고 |
|---|---:|---:|---|
| Vector 단독 | 5위 밖 | 0 | 모델 필터 수정 후 재측정에서도 실패 |
| BM25 단독 | 2위 | 1 | 모델 필터 수정 후 결과 |
| Hybrid(RRF) | 4위 | 1 | `candidate_k=20`, `rrf_k=60` |

Hybrid 정답 청크의 원본 순위는 `vector=6`, `bm25=2`였다. **한 질문에서는 Hybrid가 Vector 단독 대비 Hit@5를 개선**했지만, 전체 질문 세트의 정확도 향상이나 통계적 유의성을 입증한 것은 아니다.

## 5. 질문 유형 분류 검증

네 가지 샘플에서 예상한 규칙 분류가 출력되었다.

| 샘플 | 분류 | 제안 모드 | 비교/복합 여부 |
|---|---|---|---|
| 최대 소비 전력 | `spec_numeric` | `hybrid` | 둘 다 False |
| Wi-Fi 설정 방법 | `procedure` | `vector` | 둘 다 False |
| 두 모델의 차이 | `model_comparison` | `hybrid` | 비교 True |
| Wi-Fi 연결하면서 양면 인쇄 설정 | `procedure` | `hybrid` | 복합 True |

`QUERY_CLASSIFIER_OK` 출력 확인. 제안 모드는 정보 제공용이며 `retriever.py`의 기존 검색 경로를 자동으로 바꾸지 않는다.

## 6. Hybrid 스모크 테스트 — 3개 질문

| 테스트 | 분류 | 상태 | 후보 | 실행 시간 | Hit@5 |
|---|---|---|---:|---:|---|
| 사양: 최대 소비 전력 | `spec_numeric` | `retrieved` | 5 | 4,869.79 ms | **1** |
| 절차: Wi-Fi 설정 방법 | `procedure` | `retrieved` | 5 | 204.98 ms | **NOT_ASSESSED** |
| 비교: MFC-L2805DW와 MFC-L2885DW | `model_comparison` | `retrieved` | 10 | 1,262.38 ms | **NOT_ASSESSED** |

- 사양 질의에 대해 정확한 청크가 최종 Top 5 안에 있었음.
- 절차/비교 질의는 검색 응답이 있다는 것만 확인. **정답 청크 미지정이므로 검색 정확도는 미평가.**
- 비교 질의는 **모델별 5개를 각각 검색하여 합친 총 10개 후보**로, 전체적으로 다시 매겨진 하나의 Top 5 순위는 아니다.

## 7. 검색 로그와 시간·메모리 측정

로컬에 저장된 보고 대상 로그 파일:

| 파일 | 내용 |
|---|---|
| `reports/retrieval_comparison.jsonl` | Hybrid 최종 후보/시간/메모리 측정 및 Vector 비교 기록 |
| `reports/retrieval_trace.jsonl` | Vector 최대 20개, BM25 최대 20개의 **원본 후보·점수·순위**, `rrf_k=60`, 최종 RRF Top 5 |
| `reports/day2_smoke_test.jsonl` | 사양·절차·모델 비교 질문의 분류·검색 결과·소요 시간 |

확인된 개별 측정:

| 측정 | 결과 |
|---|---:|
| Vector 단독 (비교 실행) | 629.81 ms |
| Hybrid (별도 실행) | 6,117.73 ms |
| Hybrid Python 추적 피크 메모리 | 30.62 MB |
| Vector 원본 후보 20개 조회 | 625.68 ms |
| BM25 원본 후보 20개 조회 | 4,191.44 ms |
| 스모크 테스트 사양 / 절차 / 비교 | 4,869.79 / 204.98 / 1,262.38 ms |

**해석 주의:** 서로 다른 프로세스 실행·초기화·API 네트워크 상태 등이 섞인 1회성 측정이다. 위 시간만으로 Vector와 Hybrid의 공정한 성능 비율을 단정할 수 없다. `tracemalloc` 수치 30.62MB는 Python 추적 메모리이지 Kiwi/Chroma를 포함한 전체 프로세스 메모리가 아니다. 반복 실행, 워밍업 구분, 동일 조건 측정, 실제 프로세스 RSS 확인이 필요하다.

## 8. 체크리스트 진행 상황

| Day 2 B 요구사항 | 현 상태 |
|---|---|
| 전체 청크 임베딩 색인 생성·디스크 저장·재로드 | 1,671개 저장 및 Chroma 재접근 확인. **독립적인 동일성·복원 테스트는 추가 필요** |
| BM25 한국어·영문 모델명·숫자/단위 토큰화 도입 | Kiwi+BM25 구현, 사례 검색 성공. 다국어·단위별 테스트는 추가 필요 |
| BM25 결과를 청크 ID로 연결 | 구현 및 출력 확인 |
| Vector+BM25 RRF 결합, 중복 제거 | 구현 및 특정 질문 테스트 성공 |
| 정확한 모델 필터 및 복수 모델 독립 검색 | 행별 플래그 수정, 1개 모델의 오류 사례와 2개 모델 비교 응답 확인. 전체 모델 검증 미완 |
| `vector`/`hybrid` 모드 전환 | `retrieve()` 실행 확인 |
| 원본 후보·점수·순위·결합 설정 JSONL | `retrieval_trace.jsonl` 저장 확인. 자동 일상 로그 통합 여부는 미확인 |
| 질문 유형 판정·별도 경로 분기 규칙 | `query_classifier.py` 판정 구현. **실제 경로 분기 및 정확도 효과 검증 미완** |
| 임베딩·검색 시간·메모리 점검 | 검색 시간 및 Python 추적 메모리 1회 측정. **색인 구축 시간·실제 RSS·반복 벤치마크 미완** |

## 9. 후속 작업 및 PR 전 점검

1. **의존성 선언:** `requirements.txt`에 두 패키지 버전을 추가하여 Git 스테이징까지 확인. **새 가상환경 설치 검증은 아직 미실시**.
2. **회귀 테스트:** 모델별 `row_models` 필터, 빈 질문, 미지원 모델, 복수 모델, `vector`/`hybrid` 모드 및 `retrieve()` 반환 계약을 자동 테스트로 고정.
3. **추가 검색 정확도:** 정답 청크가 명확한 절차·비교·수치 질문 평가셋을 만들고, 동일한 데이터/인덱스에서 Vector·BM25·Hybrid의 Hit@5를 비교. 현재 검증된 정답 라벨은 1개뿐임.
4. **속도·메모리 측정:** 동일 프로세스 warm/cold 반복 측정, BM25 로드·토큰화 시간과 질의 시간 분리, 실제 프로세스 메모리 측정. BM25 캐시가 컬렉션 재색인 시 갱신되는지도 확인.
5. **모델 코드·수치 토큰화:** Kiwi가 `MFC-L2805DW`, `920 W`, `4.1 W`, `dpi` 등을 어떻게 분리하는지 확인. 현재 BM25는 `remove_model_codes`로 질문에서 모델 코드를 제거하고 모델 필터로 별도 처리함.
6. **검색 로그 자동화:** 지금은 실험용 실행 스크립트로 JSONL을 기록. 필요하면 모듈화하고 원본 후보 로그의 민감 데이터/파일 크기를 관리.
7. **질문 분류 활용 여부:** 규칙 오탐·누락을 평가한 뒤 모드 자동 분기를 별도 실험으로 검증하고 기준선을 보존.
8. **PR 전 확인:** `git status --short`, `git diff --check`, `python -m compileall -q src`, 테스트 실행, 로그 파일 커밋 여부, Chroma 데이터와 `.env`의 Git 제외 여부 확인.

## 10. 종합 결론

**B 담당 핵심 기능인 BM25, Hybrid(RRF), 모델별 검색 필터, 검색 모드 선택, 실험용 JSONL 저장, 질문 유형 분류의 기본 구현이 동작하는 것을 확인했다.** 한 개의 정답 라벨이 있는 소비 전력 질문에서 Vector Hit@5=0, BM25=1, Hybrid=1로 관측되었다. 그러나 절차·비교 질문의 정확도 평가, 일반화된 검색 품질 비교, 반복 성능 측정, 새 환경 설치 검증 및 PR 회귀 테스트는 남아 있다.

## 11. Git PR 준비 상태 (추가 확인)

- 브랜치: `feature/dara-day2`.
- Git에 스테이징된 코드/환경 파일 7개: `requirements.txt`, `src/bm25_search.py`, `src/build_index.py`, `src/hybrid_search.py`, `src/query_classifier.py`, `src/retriever.py`, `src/vector_search.py`.
- 스테이징 변경량: **346줄 추가, 7줄 삭제** (`git diff --cached --stat` 결과).
- 실험 로그 3개: `reports/day2_smoke_test.jsonl` (27.2KB), `reports/retrieval_comparison.jsonl` (7.8KB), `reports/retrieval_trace.jsonl` (33.6KB). **추적되지 않는 상태**이며 검색 결과 본문이 포함돼 있으므로 PR 포함 여부 검토 필요.
- `data/processed/chunks.jsonl`은 `git ls-files` 결과 추적되지 않음; 팀원 재현 시 청크 생성 절차가 필요함.
- 기본 검사: `git diff --check`(줄바꿈 변환 안내 외 오류 없음), `python -m compileall -q src` 통과, `pip check` 통과. Git LF→CRLF 알림은 오류가 아님.
- **아직 미완료:** 보고서를 로컬 프로젝트에 복사하여 스테이징, 스테이징된 diff 최종 검토, 커밋, 원격 PR 작성.

## 추가 검증 결과 (2026-11-23)

### 질문별 자동 검색 경로

- `src/query_router.py` 구현
- 사양/수치: hybrid
- 설정/절차: vector
- 모델 비교: hybrid
- 복합 조건: hybrid
- 4개 분기 단위 테스트 통과
- 사양 질문 실제 검색 통과 (Hit@5=1)
- 기존 `retrieve()` 기준선은 유지하며 라우터는 선택적으로 사용

### 성능 측정

- Chroma 디스크 재로드: 1,671개
- 1차 단일 질문 임베딩: 816.02ms
- 2차 단일 질문 임베딩: 612.09ms
- 1차 Vector 검색: 291.64ms / 143.90ms
- 2차 Vector 검색: 336.84ms / 580.64ms
- 1차 Hybrid 검색: 206.84ms / 195.41ms
- 2차 Hybrid 검색: 289.60ms / 217.34ms
- Python 추적 최대 메모리: 30.63MB
- 프로세스 사용 메모리: 약 760MB

주의: 전체 청크 임베딩 생성 시간은 측정하지 않았으며,
검색 시간은 소수의 반복 측정 결과이다.
최신 A+C 소스 코드로 청크를 재생성한 후의
통합 회귀 테스트는 아직 진행하지 않았다.
