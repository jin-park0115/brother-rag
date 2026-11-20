# brother-rag

**팀: 배조 / 주진다 조**

PDF 기반 RAG 파이프라인 (파싱 → 청킹 → Vector/BM25/Hybrid 검색 → Re-ranking → LLM 답변·인용 → 평가).

## 역할
| 담당 | 범위 |
|---|---|
| A (김예주 @kyeju) | `src/parse_pdf.py`, `src/chunking.py`, `config/model_catalog.json`, `docs/source_manifest.json`, `reports/chunking_comparison.csv`(A+B), 평가 문항(A+C) |
| B (정다라 @darajeong) | `src/build_index.py`, `vector_search.py`, `bm25_search.py`, `retriever.py`, `reranker.py`, `config/search.yaml`, `reports/retrieval·embedding·vector_store_comparison.csv`, `docs/experiment_log.md` |
| C (박진 @jin-park0115) | `app.py`, 제출용 API 서버, `src/generate.py`, `src/pipeline.py`, `config/generation.yaml`, `evaluation/run_eval.py`, `reports/llm_comparison.csv`, README |
| 전원 | `docs/interfaces.md`, `tests/`, `reports/error_analysis.csv`, `reports/reproduce_check.md` |

## 시작하기
```bash
git clone https://github.com/jin-park0115/brother-rag.git
cd brother-rag
python -m venv .venv && .venv\Scripts\activate   # mac/linux: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env                            # mac/linux: cp
```

## 협업 규칙
- 인터페이스(청크·검색 반환·status·로그 스키마)는 [`docs/interfaces.md`](docs/interfaces.md) 기준. 바꾸면 셋 다 공유
- 브랜치: `feature/data-parsing`(A), `feature/hybrid-search`(B), `feature/answer-ui`(C) 등 → PR로만 `main` 반영
- 교차 리뷰: **A 코드 → B 검수 / B 코드 → C 검수 / C 코드 → A 검수**
- PR에 적을 것: 바꾼 내용, 테스트한 질문, 이전 대비 검색/답변 결과, 필요한 재색인·설정 변경
- 실험은 한 번에 한 요소만 바꾸고 [`docs/experiment_log.md`](docs/experiment_log.md)에 기록
- `.env`, `data/raw|processed|indexes` 안의 파일은 커밋 금지 (원본 PDF 공개 제외 / 재배포 조건 확인)
- 의존성 추가 시 `requirements.txt`에 버전 고정
- `holdout_questions.jsonl`은 최종 검증용 — 튜닝에 사용 금지
- 상세 가이드: [노션](https://app.notion.com/p/Brother-RAG-Agent-3-41d9e39c10538033b155e51473feeec9)
