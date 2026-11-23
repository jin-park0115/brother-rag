# 제출·사전 테스트 기록

Portal 사전 테스트(Preflight)와 공식 제출 기록. **제출할 때마다 한 줄씩 추가.**
사전 테스트는 제출 횟수를 차감하지 않음. 형식·연결 확인용이라 점수(정확도)와는 별개.

## 사전 테스트 (Preflight)

| # | 일시 (KST) | 장소·Endpoint | 코드 | API 규격 | 결과 | 주요 수치 |
|---|---|---|---|---|---|---|
| 1 | 11/21(토) 15:29 | 집 · cloudflared 임시 터널 `https://…trycloudflare.com` | `feature/api-server` (항상 거부하는 껍데기) | v1 | ✅ 7/7 PASS | /health 47ms · invoke 63ms |
| 2 | 11/23(월) 09:02 | 교실 KANT_16F Wi-Fi · `http://10.2.160.103:8001` | 같은 껍데기 | v2 | ✅ PASS + ⚠️ 경고 2 | /health 62ms · invoke 47ms · ⚠️ `MODEL_NOT_REPORTED` · ⚠️ `USAGE_REQUIRED` |
| 3 | 11/23(월) 09:10 | 교실 · `http://10.2.160.103:8001` | PR #29 `integrate/day1-baseline` (청크+검색+gpt-6-luna) | v2 | ✅ **9/9 PASS** | /health 266ms · invoke 5,203ms · 생성 gpt-6-luna ✓ · 임베딩 text-embedding-3-small ✓ · usage 1,619+400=2,019 ✓ |
| 4 | 11/23(월) 오후 | 교실 Wi-Fi · `http://10.2.160.103:8001` | `integrate/day2` 344bc77 (A v1.5 잉크젯 + C 레이저 v3 + 프롬프트 v1.3), 색인 `chroma_v15b` 1,671청크 | v2 | ✅ **9/9 PASS** | /health 62ms · invoke 3,578ms · usage 1,533+133=1,666 ✓ · cache_hit 포함 |
| 5 | 11/23(월) 16:1x | 교실 Wi-Fi · `http://10.2.160.103:8001` | `integrate/day2` 1778d9b (#34 Hybrid BM25+Vector 기본 · A v1.6 잉크젯 + C 레이저 v3), 색인 `brother_v16` 1,671청크 | v2 | ✅ **9/9 PASS** | /health 141ms · invoke 609ms (DEV-01 캐시 적중 → usage 0) · 로컬 DEV 10 서버 실행 10/10, 근거 7/8 |

사전 테스트 9개 항목 (11/23 기준): Endpoint 확인 · GET /health · POST /agent/invoke · 응답 크기 64KiB · JSON 형식 · API 계약 v2 · 공식 모델(생성·Embedding) · Token usage · 시간 제한 60초

### 사전 테스트에서 겪은 문제와 해결
| 문제 | 원인 | 해결 |
|---|---|---|
| 집에서 Portal이 서버에 접속 못 함 | 집 Wi-Fi(192.168.x)는 외부에서 안 보임 | cloudflared 임시 터널 (주소가 실행마다 바뀜 → Portal 재등록) |
| IP가 바뀜 (11/20 `.173` → 11/21 `.241`) | 네트워크 바뀌면 IP 재할당 (공지 695 사례) | 장소 바뀔 때마다 [Agent 설정] 주소 확인 후 사전 테스트 재실행 |
| 교실 IP로 Portal 접속 안 될 수 있음 | Windows 방화벽에 8001 인바운드 규칙 없음 | 관리자 PowerShell로 `brother-rag 8001` 인바운드 허용 규칙 추가 (대회 끝나면 삭제) |
| 모델·usage 경고 (2번) | v2 규격: 응답에 `usage` 필요, 11/24 09:00부터 **없으면 FAIL** | PR #29에서 `usage` 추가 → 3번에서 PASS |
| Windows `curl`로 한글 질문 보내면 서버가 빈 질문으로 받음 | 터미널 인코딩(cp949)이 UTF-8 JSON을 깨뜨림 (서버 문제 아님) | 로컬 테스트는 Python `httpx`로 보내기 |

### 서버 교체 순서 (청크·코드가 바뀔 때)
```bash
git checkout main && git pull
python src/laser_chunking.py      # C 레이저 → data/processed/chunks_laser.jsonl
python src/chunking.py            # A 잉크젯 + 레이저 합치기 → data/processed/chunks.jsonl
# build_index는 data_version을 첫 청크(잉크젯)만 봐서 레이저만 바뀌면 건너뜀 → 컬렉션 이름을 새로
CHROMA_INDEX_DIR=data/indexes/chroma_<이름> CHROMA_COLLECTION=brother_<이름> python src/build_index.py
CHROMA_INDEX_DIR=data/indexes/chroma_<이름> CHROMA_COLLECTION=brother_<이름> uvicorn server:app --host 0.0.0.0 --port 8001
```
→ Portal [사전 테스트] → 공식 제출 (Commit SHA = 지금 실행 중인 main 커밋, `logs/agent_runs.jsonl`의 `commit`으로 확인)

### 다시 실행해야 하는 때
- **11/24(화) 09:00 이후** — 그 전 PASS는 만료 (usage 필수 검증 시작)
- Endpoint 주소를 바꿨을 때 (집↔교실, 터널 재시작)
- 서버 코드를 바꿔서 재시작했을 때

## 공식 제출

| # | 일시 (KST) | Commit SHA | Endpoint | 메모 | 결과 |
|---|---|---|---|---|---|
| 1 (Portal #7) | 11/23(월) 16:26 | `9a64ae6` (main, #33·#34 머지 — Hybrid BM25+Vector · A v1.6 잉크젯 + C 레이저 v3, 색인 `brother_v16`) | `http://10.2.160.103:8001` | 로컬 공식 DEV 10: 10/10, 근거 7/8 | ✅ **확정 92.42 (일일 1위)** · Answer 89.2% · Evidence 100% · Hit@5 100% · Abstention 96.7% · False Answer 25.0% · P95 5,781ms · 요청 37건 모두 HTTP 200 (답변 34 · 거부 3), 최대 10.2초 · 77,469 tokens |

규칙 요약 (공지 621·698): 하루 2회(09:00~22:00), **11/23은 첫 제출만 점수 반영**, 11/24~29는 그날 최고점, 미제출일 0점. 제출 시 main의 40자리 SHA = 실행 중 서버 코드. 결과 나올 때까지 서버·PC 켜두기.

## 로컬 평가 요약 (`evaluation/run_eval.py`, 11문항)

자세한 문항별 결과는 [`experiment_log.md`](experiment_log.md).

| 일시 | 버전 (tag) | 청크 | 검색 | ✅ | 🟡 | ❌ | 근거 페이지 일치 | 평균 응답 | 비고 |
|---|---|---|---|---|---|---|---|---|---|
| 11/23 오전 1차 | baseline_page_v1 | 1쪽 단위 1,083개 | vector top5 | 6 | 2 | 3 | — | 2~8초 | 수동 실행 |
| 11/23 오전 2차 | baseline_page_v1 | 1쪽 단위 1,083개 | vector top5 | 5 | 2 | 4 | 2/8 | 3.7초 | Q03이 1차 ✅ → 2차 ❌ (답 흔들림) |
| 11/23 오전 | sample_v1 | B 수동 샘플 10개 | vector top5 | 5 | 0 | 6 | 3/8 | 2.9초 | ❌ 중 5개는 청크 없어서 거부 |

- 정답(✅🟡❌)은 사람이 판정, 근거 페이지 일치는 스크립트 자동 판정
- gpt-6-luna는 temperature=0 미지원 → **같은 버전도 2회 이상 돌려서 비교**

## Day 1 체크 (노션 C 항목, 11/23)

| 항목 | 상태 | 위치 |
|---|---|---|
| 생성 LLM 접근성 | ✅ 공식 `gpt-6-luna` (Ollama qwen3는 로컬 실험만, 공식 평가 금지) | `config/generation.yaml` |
| `.env` / `.env.example` | ✅ 공식 모델 이름 포함 | `.env.example` |
| 근거만 쓰는 기본 프롬프트 | ✅ v1.1 (상충·각주 규칙) | `src/generate.py` |
| Streamlit 질문·근거·답변·페이지·오류 | ✅ | `app.py` (`streamlit run app.py`) |
| query → retrieve → generate → display | ✅ | `src/pipeline.py`, `app.py` |
| 실행 로그 JSONL (run_id·status·지연) | ✅ 서버가 `logs/agent_runs.jsonl`에 기록 (Runner가 문항 번호를 안 보내서 `request_id`, 실행 커밋 SHA 함께 기록) | `server.py` |
| 공개 DEV 10문항 평가 파일 | ⏳ **파일 없음** — 학생 패키지에서 받아야 함. 임시로 노션·공지 11문항 사용 | `evaluation/dev_questions.jsonl` |
| 공동 검수: 실제 1문항 시연 (다용도 용지함 A4) | ✅ 상충 근거 3곳 모두 제시 (3/3) | Streamlit |
| 공동 검수: 다른 팀원이 GitHub에서 실행 | ⏳ PR #29 머지 후 | |
