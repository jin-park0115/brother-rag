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
설명서 내부에서 수치가 **상충**하면 하나로 합치지 말고 `claims`에 모두 남긴다.
```json
{
  "product_code": "DCP-T830DW",
  "feature": "다용도 용지함",
  "attribute": "일반 용지 적재량 — 문서 내부 상충",
  "verification_status": "conflicting_sources",
  "claims": [
    {"value": 80, "unit": "매", "condition": "일반·재생 용지, A4/Letter 이하", "source_pdf_page": 61, "printed_page": 55},
    {"value": 1,  "unit": "매", "condition": "일반·재생 용지, A4/Letter보다 큰 용지", "source_pdf_page": 61, "printed_page": 55},
    {"value": 80, "unit": "매", "condition": "80gsm 일반 용지 최대 용량", "source_pdf_page": 459, "printed_page": 453},
    {"value": 1,  "unit": "매", "condition": "Letter/A4 크기 이상, 각주 3", "source_pdf_page": 460, "printed_page": 454}
  ],
  "source_chunk_ids": ["PDF 61p 표 청크", "PDF 459p 표 청크", "PDF 460p 각주 청크"]
}
```
표에 없다고 `supported: false`를 자동 생성하지 않는다.

## B → C : 검색
```python
retrieve(query, target_models, mode, top_k)   # mode: "vector" | "hybrid" | "hybrid_rerank"  (①/②/③)
```
반환: `query, target_models, retrieval_mode, status, candidates[]`
candidate: `document_id, chunk_id, content, applicable_models, source_pdf_page, printed_page, related_pdf_pages, rank, score, score_type, retrieval_stage`

- `score_type`: `vector_distance` | `bm25_score` | `rrf_score` | `reranker_score` — **다른 유형 점수끼리 직접 비교 금지**
- Re-ranking 점수는 사실 판정 점수가 아니다.
- 원문·출처·PDF 페이지·인쇄 쪽수·연결 각주 페이지가 C 단계까지 유실되면 안 된다.

### 모델 라우팅 규칙
| 질문 | 처리 |
|---|---|
| 모델 1개 명시 | 그 모델 + 그 모델에 적용되는 공통 청크 검색 |
| 모델 2개 명시 | 각 모델 독립 검색 후 비교 |
| 모델명 없음 | 모든 대상에 공통 적용 근거가 있을 때만 범위를 밝혀 답변, 아니면 모델 확인 요청 |
| 대상 외 모델 | `unsupported_model` |
| 모델 코드 모호 | 추측 없이 확인 요청 |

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
  "cited_sources": [{"document_id": "brother_inkjet", "source_pdf_page": 459, "printed_page": 453, "related_pdf_pages": [460]}],
  "answer": "", "status": "answered",
  "latency_ms": 0, "input_tokens": 0, "output_tokens": 0, "total_tokens": 0, "cost": 0,
  "model_name": "", "prompt_version": "v1", "config_version": "v1", "data_version": "v1",
  "retry_count": 0, "error_type": null
}
```
실패·재시도도 모두 기록. 실측인지 추정인지 명시.
`page`라는 모호한 단일 필드는 쓰지 않는다 (`source_pdf_page` / `printed_page` / `related_pdf_pages`).

### 캐시 키 (캐싱 선택 시)
정규화 질문 + `target_models` + 검색 모드 + 데이터 버전 + 인덱스 버전 + 검색 설정 버전 + 생성 모델 ID + 프롬프트 버전

## 평가 문항 (`evaluation/*.jsonl`)
`question_id, question, category, target_models, gold_answer, required_facts, source_document, source_pdf_pages, gold_evidence_locations, gold_chunk_ids, footnote_required, answerable, verification_status, duplicate_of, split(dev/holdout), reviewed_by`

정답 근거는 청킹이 바뀌어도 안정적인 **원문 위치**(`gold_evidence_locations`)로 유지하고, 청킹 버전별 정답 청크는 `gold_chunk_ids`에 따로 매핑한다.
```json
{
  "gold_evidence_locations": [
    {"document_id": "brother_inkjet", "source_pdf_page": 61,  "printed_page": 55,  "section": "용지함 용량",   "table_or_row": "다용도 용지함"},
    {"document_id": "brother_inkjet", "source_pdf_page": 459, "printed_page": 453, "section": "인쇄 용지 사양", "table_or_row": "다용도 용지함"},
    {"document_id": "brother_inkjet", "source_pdf_page": 460, "printed_page": 454, "section": "인쇄 용지 사양", "footnote": "3"}
  ],
  "gold_chunk_ids": {
    "structural_v1": ["ink_p459_table_paper_001", "ink_p460_footnote_003"],
    "fixed_v1": ["..."],
    "semantic_v1": ["..."]
  },
  "footnote_required": true
}
```
후보 문항(Q13~Q50)은 A가 PDF로 정답·근거를 확인한 뒤 `verification_status=verified`로 승격해야 사용.

## 공식 제출 API (대회 서버)
- `GET /health` → `200` + `{"status":"ok"}`
- `POST /agent/invoke` → 대회가 정한 JSON 형식 (**정확한 요청/응답 스키마는 대회 안내문 기준으로 여기에 채울 것**)
- 근거 없는 질문: `evidence: []`, `abstained: true` 로 오류 없이 응답
- 인증 없이 외부망에서 접속 가능해야 함 (터널 등)
