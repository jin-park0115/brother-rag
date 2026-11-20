# brother-rag

**팀: 배조 / 주진다 조**

PDF 기반 RAG 파이프라인 (파싱 → 청킹 → Vector/BM25/Hybrid 검색 → Re-ranking → LLM 답변·인용 → 평가).

## 역할
| 담당 | 범위 |
|---|---|
| A (김예주 @kyeju) | `src/parse_pdf.py`, `src/chunking.py`, `config/model_catalog.json`, 평가 문항(A+C) |
| B (정다라 @darajeong) | `src/build_index.py`, `vector_search.py`, `bm25_search.py`, `retriever.py`, `reranker.py`, `config/search.yaml`, `reports/retrieval_comparison.csv` |
| C (박진 @jin-park0115) | `app.py`, `src/generate.py`, `src/pipeline.py`, `config/generation.yaml`, `evaluation/run_eval.py`, `reports/llm_comparison.csv`, README |
| 전원 | `reports/error_analysis.csv`, `reports/reproduce_check.md` |

## 시작하기
```bash
git clone https://github.com/jin-park0115/brother-rag.git
cd brother-rag
python -m venv .venv && .venv\Scripts\activate   # mac/linux: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env                            # mac/linux: cp
```

## 협업 규칙
- `main` 직접 push 금지 → 브랜치(`a/chunking`, `b/hybrid` 등) 만들고 PR, 다른 팀원 1명 리뷰 후 머지
- `.env`, `data/raw|processed|indexes` 안의 파일은 커밋 금지 (원본 PDF 공개 제외 / 재배포 조건 확인)
- 의존성 추가 시 `requirements.txt`에 버전 고정
- `holdout_questions.jsonl`은 최종 검증용 — 튜닝에 사용 금지
