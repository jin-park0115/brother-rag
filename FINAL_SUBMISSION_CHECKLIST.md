# FINAL_SUBMISSION_CHECKLIST

공식 제출은 이 작업에서 하지 않았습니다. 아래는 팀이 실제 제출 PC(`C:\dev\brother-rag`)에서 확인할 항목입니다.
✅ = 이 세션의 복제본에서 실제로 확인함 / ⬜ = 제출 PC에서 확인 필요

## 1. 코드·데이터
- ⬜ 제출 PC에서 `git fetch` 후 이 브랜치 커밋을 반영했는지(main 병합 여부는 팀 결정). 제출 SHA = 실행 중인 서버의 `git rev-parse HEAD`
- ⬜ `data/processed/chunks.jsonl` = 9차 청크(2,504개). 이 세션은 `Downloads/chunks_9th_v6.jsonl`(sha256 `cf86476e…b066`)을 사용
- ⬜ `data/processed/links_8004.jsonl` 존재. 없으면 근거 링크 확장이 조용히 꺼짐(`pipeline.py` 19행)
- ⬜ `data/processed/brochure_rows_c.jsonl`, `brochure_records_c.jsonl` 존재(spec lookup)
- ⬜ Chroma 인덱스가 위 청크로 만들어졌는지(`python src/build_index.py`가 "이미 같은 청크로 만든 인덱스" 출력)
- ✅ `.env`는 `.gitignore` 1행에 있음. `git check-ignore .env` 확인
- ✅ `ANSWER_CACHE` 기본값 = 끔(FINAL 규정: 2회차 답변 재사용 금지). 제출 서버에 `ANSWER_CACHE=1`을 넣지 말 것
- ⬜ `ANSWER_GAP_FILL`은 기본 켜짐. 끄려면 `ANSWER_GAP_FILL=0`

## 2. 서버
- ⬜ 실행: `uvicorn server:app --host 0.0.0.0 --port 8001`
- ✅ `GET /health` → 200 `{"status":"ok"}`, LLM 호출 없음 (로컬 127.0.0.1:8101/8102에서 확인)
- ⬜ 외부 주소(교실 IP 또는 https 터널) 접속, 방화벽 8001 인바운드

## 3. API v2 규격 (server.py `sanitize`)
- ✅ HTTP 200 + JSON. 타임아웃·예외 시에도 200 + 거절 JSON(`TIME_BUDGET_S=50`)
- ✅ `answer` 빈 값 금지(FALLBACK), `evidence` 배열·최대 5개, `document_id`는 공식 6개 ID만, `pdf_page` 정수 ≥1 또는 null(PDF 기준, 인쇄 쪽 아님)
- ✅ `usage`: model / input_tokens / output_tokens / total_tokens(= input+output) / embedding_model / cache_hit. 보완 검색의 LLM 호출 2회분 토큰도 합산
- ✅ 응답 64KB 이하 절단(60,000바이트)
- ✅ `tests/test_api_contract.py` OK

## 4. 시간
- ✅ 질문당 60초. 보완 검색은 경과 22초가 넘으면 건너뜀. 모의고사 지연시간은 MOCK_EXAM_RESULTS.md 참고
- ⬜ 제출 PC·네트워크(터널)에서 Preflight로 실제 지연 확인

## 5. 제출 직전
- ⬜ Portal [사전 테스트] 전 항목 PASS(공식 모델 gpt-6-luna / text-embedding-3-small, usage)
- ⬜ 서버 로그 `logs/agent_runs.jsonl`의 `commit`이 제출 SHA와 같은지
- ⬜ 평가 시간 동안 서버·PC 켜 두기, 절전 해제
- ⬜ 채팅에 노출된 API 키는 폐기했는지(Revoke). 제출 서버 `.env`에는 새 키만 사용
