# FINAL 변경 내역

측정 커밋은 `da7e645499a576fb5ffdcc94a1401395e10c2af4`이며 브랜치는 `final-accuracy-optimization`이다.

| 파일 | 변경 |
|---|---|
| `src/pipeline.py` | 완성 답변 캐시 호출 제거. 사양표 직접 응답, 비교 모델의 누락 행 보강, 불확실한 응답에서 시간 조건이 있는 질의 재작성·BM25 재검색, 최종 usage 합산 |
| `src/generate.py` | 미인용 답변에 검색 1위를 자동 부여하는 경로 제거. 인용 누락 또는 형식 오류의 제한된 재생성, 사양 행 모델과 조건부 메뉴의 적용 규칙 추가 |
| `src/table_row_slots.py` | 같은 문서와 사양 절의 다른 모델 행을 최대 4개 보강. 기존 벡터와 질의 임베딩 재사용 |
| `src/vector_search.py`, `src/bm25_search.py`, `src/hybrid_search.py` | 사양 행 메타데이터 전달, 인메모리 질의 임베딩 재사용, 벡터 실패 시 BM25 대체 |
| `src/day9_lookup.py`, `src/brochure_rows.py` | 출처·모델·항목·조건이 정확히 맞는 브로슈어 레코드로 직접 답변. 각주 적용 및 연결 페이지 보존 |
| `src/query_rewrite.py` | 질의 분해 결과에서 원문에 없는 모델이나 숫자가 들어간 검색어 제외 |
| `server.py` | 문서별 물리 페이지 상한과 중복 검사, 인용 5개·결과 ID 20개 제한과 usage 처리 보강 |
| `evaluation/final_replay.py`, `evaluation/final_grade.py`, `evaluation/final_mock.jsonl` | 실제 API 2회 요청, 사실 채점과 근거 채점 분리, PDF 대조 신규 16문항 |
| `tests/test_generate.py`, `tests/test_api_contract.py`, `tests/test_menu_selection.py`, `tests/test_final_accuracy.py` | 무인용 답변, 독립 생성, 페이지 경계, 비교 행 적용 범위, API v2 회귀 검증 |

팀 회귀의 로컬 점수는 Answer 86.73% → 91.32%, Evidence 82.47% → 88.21%였다. 답변 가능 문항의 거절은 17회 → 1회였다. 두 회차 핵심 답과 전체 인용 집합이 함께 일치한 팀 문항은 132 → 128로 줄었다. 지연시간 P95는 팀 회귀에서 5.00초 → 8.28초로 늘었다. Answer 채점 가능 응답 수는 두 후보에서 388개와 386개로 달라 직접 변화량 해석에 주의가 필요하다.

PDF와 색인은 로컬 작업 사본에 있다. Git 이력에는 소스·테스트·신규 모의 문항을 남겼다. 팀 내부 문항, 과거 응답, 원문 PDF, 임베딩, `.env`는 Git 제외 경로에 둔다. `RETRIEVAL_REWRITE=1`은 전체 질의 분해, `ANSWER_VERIFY=1`은 일반 응답의 추가 검토를 켜는 실험 설정이다. 최종 기본값은 필요할 때 재검색 및 인용 보정을 수행한다.
