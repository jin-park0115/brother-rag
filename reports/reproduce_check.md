# reproduce_check — 다른 팀원 재실행 기록

같은 커밋을 **작성자가 아닌 팀원이 자기 노트북에서** 다시 띄우고 같은 문항으로 돌린 기록. 원본 결과 파일은 문항 원문이 섞여 있어 git 밖(`reports/day6/`)에 둔다.

| 날짜 | 재실행한 사람 | 대상 (작성자) | 커밋 | 환경 | 실행 | 결과 |
|---|---|---|---|---|---|---|
| 11/30 09:20 | C 박진 | B 정다라 `final-accuracy-expanded` | `25ae371` | 박진 노트북, 9차 청크 2,504개·`chroma_9th_v6`, `ANSWER_CACHE=0`, `.venv`(requirements.txt) | `/health` → 모의 150문항 × 2회(`compare_runs.py`) → 9차 공식 30문항 × 2회 | `/health` ok · 오류·시간 초과 0 · Answer 81.3 / Evidence 86.0 / base 82.7 · 함정 14/14 · P95 12.2초 · 공식 30문항 거절 4(27~30) |
| 11/30 09:30 | C 박진 | B 정다라 `final-accuracy-expanded` 테스트 | `25ae371` | 위와 같음 | `python tests/test_*.py`, `python -m unittest tests.test_expanded_accuracy tests.test_final_accuracy` | 기존 9개 통과, 새 테스트 8개 통과. `test_model_extraction`·`test_retrieval`·`test_sibling_pool`·`test_table_row_slots` 4개는 `db74a3f` 이전부터 실패(경로·픽스처 문제) |
| 11/30 11:01 | C 박진 | B 정다라 `final-accuracy-optimization` | `83f3e0c` | 박진 노트북, 같은 청크·색인, `ANSWER_CACHE=0` | 모의 150문항 × 2회 → 9차 공식 30문항 × 2회 → FINAL 서버로 사용 | 오류·시간 초과 0 · Answer 87.0 / Evidence 86.0 / base 86.7 · 함정 14/14 · 최대 38.4초 |
| 11/30 오전 | B 정다라 | C 박진 `main`(리랭크 없음 8+1) | `db74a3f` | 정다라 노트북 | 서버 실행·비교 | (정다라 기록 추가) |
| 11/30 오전 | A 김예주 | B 정다라 `final-accuracy-optimization` | `6518901` | 김예주 노트북 | `/health` → 점검 질문 → 비교 | (김예주 기록 추가) |

## 작성자 본인 재현 (참고)
| 날짜 | 커밋 | 실행 | 결과 |
|---|---|---|---|
| 11/29 | `db74a3f` (C) | 환경 변수 없이 코드 기본값으로 서버 → 9차 공식 30문항 × 2회 | 오류 0, 거절 7 → 4, Q8·Q10·Q17 답변, P95 10.7초, 문항당 4,950 토큰 |
| 11/29 | `db74a3f` (C) | `selection_eval.py` 기본값 vs 환경 변수 지정 | 136문항 중 134문항 같은 근거 (2문항은 임베딩 API 미세 차이) |

## 재현 절차 (요약)
1. `git checkout <커밋>` → `pip install -r requirements.txt`
2. `data/processed/chunks.jsonl`(2,504개)·`links_8004.jsonl`·브로슈어 행 파일, `data/indexes/chroma_9th_v6` 준비 (README "처음부터 다시 만들기")
3. `CHROMA_INDEX_DIR=data/indexes/chroma_9th_v6 CHROMA_COLLECTION=brother_9th_v6 ANSWER_CACHE=0 uvicorn server:app --port 8001`
4. `/health` → `python tests/test_api_contract.py` → `evaluation/compare_runs.py`(같은 문항·2회)
5. `logs/agent_runs.jsonl`의 `commit`이 재현 대상 커밋과 같은지 확인
