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
| 6 | 11/23(월) 16:24 | 교실 Wi-Fi · `http://10.2.160.103:8001` | **main 9a64ae6** (#33 머지 = #5와 같은 코드), 색인 `brother_v16` | v2 | ✅ **9/9 PASS** | 첫 시도는 `PREFLIGHT_SERVICE_UNAVAILABLE` (Portal 쪽 장애, 우리 서버엔 요청 안 옴) → 재시도 PASS · /health 78ms · invoke 954ms |
| 7 | 11/23(월) 18:2x | 교실 Wi-Fi · `http://10.2.160.103:8001` | **main f577cf6** (#39 3+2 사양표 자리 · #35 서버 시작 시 미리 준비), 색인 `brother_v17` (v1.7, 1,731청크), `RETRIEVAL_TABLE_SLOTS=2` | v2 | ✅ PASS (진님 브라우저에서 실행 후 제출) | 서버 시작 로그 `table_row_prewarm=ok` · `warm-up done` · 로컬 DEV 10 서버 실행 10/10, 근거 8/8, 0.5~4.4초 |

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
# 3+2 사양표 자리 보장을 켤 때만: RETRIEVAL_TABLE_SLOTS=2 (기본 0 = 끔)
```
서버 로그에서 확인: `warm-up done` (#35), 3+2를 켰으면 `table_row_prewarm=ok` (#39), 첫 요청 로그의 `commit`이 main 최신 SHA와 같은지.
→ Portal [사전 테스트] → 공식 제출 (Commit SHA = 지금 실행 중인 main 커밋, `logs/agent_runs.jsonl`의 `commit`으로 확인)

### 다시 실행해야 하는 때
- **11/24(화) 09:00 이후** — 그 전 PASS는 만료 (usage 필수 검증 시작)
- Endpoint 주소를 바꿨을 때 (집↔교실, 터널 재시작)
- 서버 코드를 바꿔서 재시작했을 때

## 공식 제출

| # | 일시 (KST) | Commit SHA | Endpoint | 메모 | 결과 |
|---|---|---|---|---|---|
| 1 (Portal **#7**) | 11/23(월) 16:26 | `9a64ae6` (태그 `submit1-92.42`) | `http://10.2.160.103:8001` | main = #33 머지: Hybrid(BM25+Vector) · A v1.6 잉크젯 + C 레이저 v3 · 프롬프트 v1.3 + 규칙 5 · 색인 `brother_v16` | ✅ **92.42 · 11/23 일일 1위 (공식 반영)** · Answer 89.2% · Evidence 100% · Hit@5 100% · Abstention 96.7% · False Answer 25.0% · P95 5,781ms · 77,469 tokens · 평가 요청 30건 모두 HTTP 200 |
| 2 (Portal **#9**) | 11/23(월) 16:37 | `9a64ae6` (같은 커밋) | 〃 | ⚠️ **팀원 누구도 누르지 않은 제출.** 제 동작 로그상 16:35~16:41 브라우저 조작 없음. 운영진이 1회 복구 약속 | 92.42 (피드백, 미반영) · 같은 문항이 캐시 적중 → 2,229 tokens · P95 782ms. 리더보드 '최근 제출'이 이걸로 바뀜 |
| 3 (Portal #__) | 11/23(월) 18:28 | `f577cf6` | 〃 | main = #39(3+2 사양표 자리) + #35(미리 준비) · **A v1.7** 청크 · 색인 `brother_v17` · `RETRIEVAL_TABLE_SLOTS=2` | 89.50 (피드백, 미반영) · Answer **85.0%** (−4.2) · Evidence 100% · Hit@5 100% · Abstention **90.0%** (−6.7) · False Answer **75.0%** (+50) · P95 4,718ms · 61,021 tokens · 평가 요청 30건 모두 HTTP 200 (답변 29 · 거부 1, 1차는 답변 27 · 거부 3) |

규칙 요약 (공지 621·698·712): 하루 2회(09:00~22:00), **11/23은 첫 제출만 점수 반영**, 11/24~29는 그날 최고점(리더보드 '일별 최고 (확정)'), 미제출일 0점. 제출 버전 = **main 최신 커밋**으로 고정 (제출 화면 'main 다시 확인'). 결과 나올 때까지 서버·PC 켜두기.
**11/24부터 추가 (공지 11/23 18:00):** 1차·2차에 서로 다른 Hidden 문항 세트(A/B) · **같은 날 같은 커밋 재제출 불가** · 09:00 이후 사전 테스트 다시 · 평가 범위에 빠른 설정 가이드 2종(`QSG-INKJET-CVT830`, `QSG-LASER-CVL2480`) 추가 · 공식 평가 피드백은 Q&A로 하루 1회 신청 (11/23 18:45 공지).

### 11/23 제출에서 배운 것
1. **검색은 공식 문항에서도 완성 단계:** 1·2차 모두 Evidence·Hit@5 100%. 점수 올릴 곳은 답변 쪽.
2. **2차 하락 = 답이 없는 질문에 답해 버림** (False Answer 25 → 75%, 서버 로그 집계로 거부 3 → 1). 유력한 원인: 3+2가 **모든 질문에 사양표 2줄을 넣어서** 가격·운영시간 같은 질문에도 LLM이 사양 근거를 끌어다 답함 (프롬프트 규칙 7 "관련 근거 있으면 답하라"와 맞물림). 단, 2차는 v1.7 청크와 3+2를 **동시에** 바꿔서 원인 확정은 아님. 로컬 평가에선 v1.7만 바꿨을 때 나빠진 문항 없음.
3. **한 단계의 개선이 다른 단계에 부작용:** 3+2는 검색 지표(Hit@5 89.1 → 95.7%)로는 분명한 개선이었지만 답변의 거부 판단을 망가뜨림 → 바꿀 때마다 **답변까지 전체 확인** 후 머지.
4. **우리 평가 세트의 빈틈:** 답 없는 질문이 3~4개뿐이라 공식 채점(Abstention·False Answer)과 닮지 않았음 → 답 없는 질문 10~15개 추가 예정.
5. **제출 하나에 바꾸는 것 하나:** 하루 2회뿐이라 원인을 가를 수 있게.
6. **운영:** 원인 모를 제출(#9) 이후 팀 규칙 — [공식 제출]은 진님만, 누르기 전 채널 공지, 다른 브라우저의 팀 계정 로그아웃. 제출 후 서버 로그로 평가 요청 묶음이 한 번만 왔는지 확인.

### 11/24 계획
- **1차 (안전):** v1.7 + 빠른 설정 가이드 2종 추가, **3+2 끔** (1위 때와 같은 검색) → v1.7 영향만 따로 확인
- **2차 (개선):** 3+2에 조건(질문과 충분히 비슷한 사양표만) + 거부 판단 보강 → 답 없는 질문 세트에서 나빠지지 않을 때만
- 제출 전 필수: `server.py` `DOC_IDS`에 새 문서 2개 추가 (안 하면 새 가이드 근거가 응답에서 지워짐), 프롬프트 규칙 6에 `QSG-` 문서도 잉크젯/레이저로 인식

## 로컬 평가 요약 (`evaluation/run_eval.py`, 11문항)

자세한 문항별 결과는 [`experiment_log.md`](experiment_log.md).

| 일시 | 버전 (tag) | 청크 | 검색 | ✅ | 🟡 | ❌ | 근거 페이지 일치 | 평균 응답 | 비고 |
|---|---|---|---|---|---|---|---|---|---|
| 11/23 오전 1차 | baseline_page_v1 | 1쪽 단위 1,083개 | vector top5 | 6 | 2 | 3 | — | 2~8초 | 수동 실행 |
| 11/23 오전 2차 | baseline_page_v1 | 1쪽 단위 1,083개 | vector top5 | 5 | 2 | 4 | 2/8 | 3.7초 | Q03이 1차 ✅ → 2차 ❌ (답 흔들림) |
| 11/23 오전 | sample_v1 | B 수동 샘플 10개 | vector top5 | 5 | 0 | 6 | 3/8 | 2.9초 | ❌ 중 5개는 청크 없어서 거부 |

### 11/23 오후~저녁 — 21문항 + 공식 DEV 10 (`dev` 11 + `laser` 10 + `public` 10), 2회씩, 캐시 끔
| 비교 | 결과 | 결정 |
|---|---|---|
| #34 Hybrid vs Vector (A v1.6 + C v3, `brother_v16`) | DEV 10: Vector 9/10 → **Hybrid 10/10** (DEV-02), 근거 6/8 → 7/8. ADF Q09·L02 Hybrid ✅ | Hybrid 채택 → 1차 제출 |
| 근거 머리 줄에 사양표 행 적용 모델 표시 (C 실험 2종) | 30ppm 질문 오답 0/10 → 3/10 등 좋아진 문항·나빠진 문항 섞임 | **버림** |
| #35 서버 시작 시 검색 미리 준비 | 첫 요청 9.5~11.3초 → 2.3초, 답변 영향 없음 | 머지 |
| v1.6 → **v1.7** 청크 (Hybrid 5, `brother_v17`) | DEV 근거 7/8 → **8/8**, Q04 유선 LAN 🟡 → **✅**, 나빠진 답 없음. ADF는 근거 쪽이 624 → 52쪽 | 채택 |
| v1.7 + **#39 3+2** (`RETRIEVAL_TABLE_SLOTS=2`) | 근거 일치 dev 7·5/8 → 8·8/8, 레이저 8·8/10 → **10·10/10**, **L10 HL 유선 LAN 🟡 → ✅**, ADF 근거 624쪽 복귀, 평균 +0.2초 | 2차 제출 → 공식에서 False Answer 상승, 11/24엔 조건 달아서 재시도 |
| 근거 고정 프롬프트 A/B (`evaluation/ab_prompt.py`) | 정답 청크를 직접 넣으면 1위 프롬프트도 ADF·HL LAN·양면 스캔 모두 정답 → 오답 원인은 대부분 검색 | 규칙 10·11 초안은 `feature/c-prompt-rules`에 보류 |

- 정답(✅🟡❌)은 사람이 판정, 근거 페이지 일치는 스크립트 자동 판정
- gpt-6-luna 답이 매번 달라서 프롬프트 변경은 **핵심 질문 5회 이상 반복**으로 판단 (2회로는 흔들림과 구분 안 됨)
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
| 공개 DEV 10문항 평가 파일 | ✅ 공지 원문 그대로 | `evaluation/public_questions.jsonl` |
| 공동 검수: 실제 1문항 시연 (다용도 용지함 A4) | ✅ 상충 근거 3곳 모두 제시 (3/3) | Streamlit |
| 공동 검수: 다른 팀원이 GitHub에서 실행 | ⏳ PR #29 머지 후 | |
