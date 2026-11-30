# brother-rag

**팀: 배조 / 주진다 조 (Portal 팀 SHIPEAR)** · RAG League — Brother 프린터 10개 모델 기술지원 질문에 공식 한국어 PDF 근거를 인용해 답하는 RAG Agent

PDF 파싱 → 구조형 청킹 → Vector / BM25 / Hybrid(RRF) 검색 → (선택) Re-ranking → gpt-6-luna 답변·인용 → API v2 → 평가.

## 역할
| 담당 | 범위 |
|---|---|
| A (김예주 @kyeju) | 잉크젯 파싱·청킹 `src/chunking.py`, 빠른 설정 가이드 `src/qsg_chunking.py`, `config/model_catalog.json`, `docs/source_manifest.json`, 평가 문항(A+C) |
| B (정다라 @darajeong) | 색인 `src/build_index.py`, `vector_search.py`, `bm25_search.py`, `hybrid_search.py`, `retriever.py`, `reranker.py`, `docs/experiment_log.md` |
| C (박진 @jin-park0115) | 레이저 청킹 `src/laser_chunking.py`, 브로슈어 `src/brochure_rows.py`, 답변 `src/generate.py`, 조립 `src/pipeline.py`, API `server.py`, UI `app.py`, 평가 `evaluation/` |
| 전원 | `docs/interfaces.md`, `tests/`, `reports/error_analysis.csv`, `reports/reproduce_check.md` |

## 자료 (BROTHER10-PUBLIC-v3, 6종 1,122쪽)
| document_id | 쪽 | 내용 |
|---|---|---|
| MAN-INKJET-CVT830 | 466 | 잉크젯 사용자 설명서 (DCP-T530DW/T730DW/T830DW/T835DW, MFC-T930DW) |
| MAN-LASER-CVL2508 | 633 | 흑백 레이저 사용자 설명서 (HL-L2464DW, DCP-L2605DW/L2640DW, MFC-L2805DW/L2885DW) |
| QSG-INKJET-CVT830 · QSG-LASER-CVL2480 | 7 · 2 | 빠른 설정 가이드 |
| BRO-INKJET-T830 · BRO-LASER-L2805 | 8 · 6 | 제품 브로슈어 |

원본 PDF·정제 결과·색인은 재배포하지 않는다(`data/`는 git 제외). 공식 URL·SHA-256·쪽수·수집 일시는 [`docs/source_manifest.json`](docs/source_manifest.json), 재현 절차는 아래 "처음부터 다시 만들기".

## 설치
```bash
git clone https://github.com/jin-park0115/brother-rag.git
cd brother-rag
python -m venv .venv && .venv\Scripts\activate      # mac/linux: source .venv/bin/activate
pip install -r requirements.txt                       # 버전 고정. torch는 CPU 빌드 (requirements.txt 주석)
copy .env.example .env                                # OPENAI_API_KEY 입력 (mac/linux: cp)
```

## 처음부터 다시 만들기 (원본 PDF → 청크 → 색인)
1. `data/raw/`에 PDF 6종을 받아 `docs/source_manifest.json`의 SHA-256과 대조
2. 청크 생성: `python src/laser_chunking.py`(레이저 사양 행) → `python src/brochure_rows.py`(브로슈어, 원문 대조 자동) → `python src/chunking.py`(잉크젯 + QSG + 병합 → `data/processed/chunks.jsonl`, 9차 기준 2,504개)
3. 색인: `CHROMA_INDEX_DIR=data/indexes/chroma_9th_v6 CHROMA_COLLECTION=brother_9th_v6 python -m src.build_index` (text-embedding-3-small, 청크 목록이 바뀌면 컬렉션 재생성)
4. 근거 링크 `data/processed/links_8004.jsonl`이 없으면 근거 링크 확장만 꺼지고 나머지는 동작한다

## 실행
**API 서버 (공식 제출용, API v2 `POST /agent/invoke`, `GET /health`)**
```powershell
$env:CHROMA_INDEX_DIR='data/indexes/chroma_9th_v6'; $env:CHROMA_COLLECTION='brother_9th_v6'; $env:ANSWER_CACHE='0'
.\.venv\Scripts\python.exe -m uvicorn server:app --host 0.0.0.0 --port 8001
python tests/test_api_contract.py     # 응답 규격 검사
```
- FINAL 설정은 **코드 기본값**이다. `RETRIEVAL_*` 환경 변수는 비워 둔다.
- 다른 구성: `RETRIEVAL_RERANK_BACKEND=api`(gpt-6-luna 리랭크), `=local` + `RETRIEVAL_GENERAL_SLOTS=4`(9차 BGE 로컬 리랭크).
- 요청·응답·후보·점수·재정렬 전후는 `logs/agent_runs.jsonl`(git 제외, `commit` 필드로 제출 SHA 확인).

**질문·근거·답변 화면 (Streamlit)**
```powershell
.\.venv\Scripts\streamlit.exe run app.py
```

## 평가
| 도구 | 용도 |
|---|---|
| `evaluation/run_eval.py --mode hybrid` | 개발셋 단일 실행 |
| `evaluation/compare_runs.py` | 두 서버 × 2회 실행, LLM 채점 3표 다수결, 낮은 쪽 점수·재현성·토큰·P95 비교 |
| `evaluation/error_notebook.py` | 오답노트: 검색/선택/답변/거절 단계 자동 분류 |
| `evaluation/selection_eval.py` | 답변 없이 최종 근거 재현율·리랭크 토큰 |
| `evaluation/retrieval_trace.py` | 공개 개발셋 후보·점수·순위·청크 ID, 재정렬 전후 기록 |

## 기록 문서
- [`reports/final_comparison.md`](reports/final_comparison.md) — FINAL 후보 비교 (정확도·검색 품질·토큰·응답 시간·대표 실패 전후·공식 1~10차 흐름)
- [`reports/retrieval_trace_public.md`](reports/retrieval_trace_public.md) — 공개 개발셋 검색 기록 예시
- [`reports/reproduce_check.md`](reports/reproduce_check.md) — 다른 팀원 재실행 기록
- [`docs/submission_log.md`](docs/submission_log.md) — 공식 제출 기록 · [`docs/experiment_log.md`](docs/experiment_log.md) — 실험별 상세
- 1~2일차 비교표: `reports/chunking_comparison.csv`, `retrieval_comparison.csv`, `embedding_comparison.csv`, `vector_store_comparison.csv`, `llm_comparison.csv`, `error_analysis.csv`
- 팀 실행 가이드·차수별 실험 기록: [노션](https://app.notion.com/p/Brother-RAG-Agent-3-41d9e39c10538033b155e51473feeec9)

## 대회 일정·규칙 (Portal 공지, 최신 공지 우선)
- 일자별 평가 11/23~11/27 (56점), **FINAL 11/30(월) 10:00~13:00 1회 제출** (24점, 토큰 보정 없음), 발표 14:30 (20점)
- 공식 모델: 생성 `gpt-6-luna`, 임베딩 `text-embedding-3-small`. 질문당 60초, 같은 질문 2회 독립 평가(낮은 점수 + 재현성), 전체 응답 캐시 금지
- 공식 문항·답변은 외부 공유·발표 자료 게재 금지

## 협업 규칙
- 인터페이스는 [`docs/interfaces.md`](docs/interfaces.md) 기준, 바꾸면 셋 다 공유
- 기능 브랜치 → PR → `main`. 새 기능은 기본값 꺼짐으로 합치고 비교 후 켠다
- `.env`, `data/raw|processed|indexes`, `logs/`, 공식 문항이 든 결과 파일은 커밋 금지
- 의존성 추가 시 `requirements.txt`에 버전 고정
