# 인터페이스 계약 (Day 1에 A/B/C 확정)

바꾸면 반드시 셋 다에게 공유하고 `data_version` / 인덱스 버전을 올린다.

## A → B : 청크 (`data/processed/chunks.jsonl`)
```json
{
  "document_id": "brother_inkjet",
  "chunk_id": "ink_p459_table_paper_001",
  "document_type": "manual",
  "title": "인쇄 용지 사양",
  "section": "부록 > 사양",
  "content": "원문에서 검증한 검색용 텍스트",
  "applicable_models": ["DCP-T830DW"],
  "source_pdf_page": 459,
  "printed_page": 453,
  "related_pdf_pages": [460],
  "source_url": "확인된 공식 PDF URL",
  "version": "확인된 문서 판본",
  "collected_at": "YYYY-MM-DDTHH:mm:ss+09:00",
  "data_version": "v1"
}
```
- `applicable_models` = 그 정보가 **적용되는** 모델 집합. 텍스트에 **언급된** 모델 목록이 아님.
- `source_pdf_page`(PDF 뷰어 기준) ≠ `printed_page`(설명서 인쇄 쪽수).

### 모델별 사양 레코드 (선택, 구조화 보강)
```json
{
  "product_code": "DCP-T830DW",
  "feature": "다용도 용지함",
  "attribute": "최대 용지 용량",
  "value": 80, "unit": "매",
  "condition": "80gsm 일반 용지",
  "exception": "Letter/A4 크기 이상은 한 번에 1매만 적재",
  "footnote_pdf_page": 460,
  "source_chunk_ids": ["ink_p459_table_paper_001"]
}
```
표에 없다고 `supported: false`를 자동 생성하지 않는다.

## B → C : 검색
```python
retrieve(query, target_models, mode, top_k)   # mode: "vector" | "hybrid" | "hybrid_rerank"
```
반환: `query, target_models, retrieval_mode, status, candidates[]`
candidate: `chunk_id, content, applicable_models, source_pdf_page, rank, score, retrieval_stage`

Re-ranking 점수는 사실 판정 점수가 아니다.

## 상태(status)
| status | 의미 | 처리 |
|---|---|---|
| `answered` | 근거 기반 정상 답변 | 답변 + 페이지 인용 |
| `abstained` | 근거를 확인해도 답 불가 | 확인할 수 없는 범위 설명 |
| `retrieval_error` | 검색 시스템 문제 | 거부로 위장 금지, 오류 기록 |
| `generation_error` | LLM 호출/생성 문제 | 원인·재시도 기록 |
| `timeout` | 전체 60초 초과 | 실패로 분모에 포함 |
| `unsupported_model` | 지정 10개 모델 아님 | 범위 밖 안내, 다른 모델로 답변 금지 |

## C : 질문별 실험 로그 (JSONL)
```json
{
  "run_id": "run_001", "question_id": "Q001",
  "target_models": ["DCP-T830DW"], "retrieval_mode": "hybrid_rerank",
  "retrieved_chunk_ids": [], "reranked_chunk_ids": [],
  "cited_sources": [{"document_id": "brother_inkjet", "page": 459}],
  "answer": "", "status": "answered",
  "latency_ms": 0, "input_tokens": 0, "output_tokens": 0, "total_tokens": 0, "cost": 0,
  "model_name": "", "prompt_version": "v1", "config_version": "v1", "data_version": "v1",
  "retry_count": 0, "error_type": null
}
```
실패·재시도도 모두 기록. 실측인지 추정인지 명시.

## 평가 문항 (`evaluation/*.jsonl`)
`question_id, question, category, target_models, gold_answer, required_facts, source_document, source_pdf_pages, answerable, split(dev/holdout), reviewed_by`
