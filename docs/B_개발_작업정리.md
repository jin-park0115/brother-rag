# Brother 프린터 매뉴얼 RAG Agent — B 담당 개발 작업 정리

- **작성 기준일:** 2026-11-22
- **담당:** B — 모델 라우팅, 임베딩, Vector 검색, 검색 품질 평가
- **팀 저장소:** https://github.com/jin-park0115/brother-rag
- **개발 브랜치:** `dara`
- **Pull Request:** https://github.com/jin-park0115/brother-rag/pull/28
- **마지막 확인된 푸시 커밋:** `95e1213` (`docs: record baseline retrieval experiments`)
- **주의:** 이 문서는 실제 맥북 터미널 출력과 대화에서 확인된 작업에 기반한다. PR의 병합 여부와 A·C의 후속 구현 완료 여부는 별도로 확인해야 한다.

## 1. 프로젝트와 역할

Brother 프린터 설명서에서 근거를 검색해 정확한 한국어 답변과 인용 페이지를 반환하는 RAG Agent를 만든다. 3인 팀 역할은 다음과 같다.

| 담당 | 주 역할 | 2026-11-22 기준 확인 상태 |
| --- | --- | --- |
| A | PDF 파싱, 표·각주 해석, 구조 기반 전체 청킹 | 전체 데이터 작업 진행 필요. B가 샘플 구조형 청크 10개를 먼저 제작하여 전달함 |
| B | 모델 식별, 임베딩, 벡터 검색, 검색 평가 | 기준선(Vector) 구현, 테스트 12개 통과, PR #28 생성 및 실험 기록 푸시 완료 |
| C | 답변 생성, FastAPI 서버, Runner 응답 규격 | `server.py`의 `/health`, `/agent/invoke` 선언 확인. `src/pipeline.py`는 조회 시점에 임시 응답/TODO였음 |

### 지원 대상 모델 10개

잉크젯: `DCP-T530DW`, `DCP-T730DW`, `DCP-T830DW`, `DCP-T835DW`, `MFC-T930DW`

레이저: `HL-L2464DW`, `DCP-L2605DW`, `DCP-L2640DW`, `MFC-L2805DW`, `MFC-L2885DW`

공식 문서 ID:

- `MAN-INKJET-CVT830`
- `MAN-LASER-CVL2508`

`source_pdf_page`는 PDF 파일의 **1부터 시작하는 물리 페이지 번호**이며, 설명서 내부 인쇄 페이지 번호(`printed_page`)와 혼동하지 않는다.

## 2. 개발 환경 및 의존성

- 개발 PC: Apple Silicon MacBook
- 로컬 프로젝트: `~/projects/brother-rag`
- Python: 3.12.9 (Mac ARM64)
- 가상환경: `.venv`
- 핵심 패키지: `chromadb==1.5.9`, `openai==3.57.0`, `python-dotenv`, `pyyaml`, `streamlit`
- 임베딩: `text-embedding-3-small`, 출력 차원 **1536**
- 벡터 저장소: ChromaDB 영속 저장, **cosine 거리**
- 기존 `requirements.txt`에 B 관련 패키지 2개 추가 및 GitHub 푸시 완료

Mac 가상환경 실행:

```bash
cd ~/projects/brother-rag
source .venv/bin/activate
python -m pip install -r requirements.txt
```

`.env`에는 `OPENAI_API_KEY`와 `OPENAI_EMBEDDING_MODEL=text-embedding-3-small`를 설정한다. **비밀키를 GitHub, 채팅방, 보고서에 올리지 않는다.**

주의: 프로젝트의 `python - <<'PY' ... PY` 실행 방식에서는 `load_dotenv()`만 쓰면 `AssertionError`가 발생한 적이 있으므로, 코드에서 `load_dotenv(ROOT / ".env")`처럼 경로를 명시했다.

## 3. 구현 파일과 인터페이스

| 파일 | 작업 내용 |
| --- | --- |
| `config/model_catalog.json` | 지원 모델 10개 등록 |
| `src/model_router.py` | `extract_models(question)` 구현. 모델 누락·모호·미지원·지원 상태 구분 |
| `tests/test_model_extraction.py` | 모델 라우팅 자동 테스트 7개 |
| `src/build_index.py` | JSONL 읽기 → OpenAI 임베딩 → ChromaDB 영속 인덱싱 |
| `src/vector_search.py` | 질문에서 모델 코드 제거 후 임베딩, 유사 청크 검색, 적용 모델 기준 필터링 |
| `src/retriever.py` | 통합 `retrieve(query, target_models=None, mode="vector", top_k=5)` |
| `tests/test_retrieval.py` | 통합 검색·오류 처리 자동 테스트 5개 |
| `docs/experiment_log.md` | 기준선 검색 실험 기록 (2026-11-22) |
| `requirements.txt` | OpenAI 및 Chroma 의존성 등록 |

### 검색 파이프라인

1. `extract_models()`가 질문의 프린터 모델명을 확인한다.
2. 모델명은 구조적 필터로 사용하고, 임베딩 검색어에서는 제거한다.
3. `text-embedding-3-small`이 검색 문장을 벡터로 변환한다.
4. ChromaDB에서 cosine 거리가 가까운 청크를 조회한다.
5. `applicable_models`에 요청 모델이 있는 후보만 남긴다.
6. `retrieve()`가 후보와 문서 ID, PDF 페이지, 청크 ID 등을 반환한다.

```python
from src.retriever import retrieve

result = retrieve(
    query="MFC-L2805DW의 피크 소비 전력은 얼마입니까?",
    mode="vector",
    top_k=5,
)
hits = result["candidates"]
```

**주의:** 이 코드는 Python 문법이다. `zsh` 터미널에 직접 한 줄씩 붙여 넣으면 오류가 날 수 있다. `.py` 파일 안에서 실행하거나, Mac에서는 `python - <<'PY'`와 마지막 `PY`로 감싸 실행한다.

지원 상태: `resolved`, `missing_model`, `ambiguous_model`, `unsupported_model`. 통합 검색에서 `retrieved`는 B 내부의 검색 성공 상태이며, 공식 Runner의 최종 답변 상태 `answered`와 구분해야 한다.

현재 `mode="vector"`만 구현되어 있다. `hybrid`, `hybrid_rerank`를 지정하면 정상 검색하지 않는다.

**검색 후보 메타데이터:** `document_id`, `chunk_id`, `content`, `applicable_models`, `source_pdf_page`, `printed_page`, `related_pdf_pages`, `rank`, `score`, `score_type`, `retrieval_stage` 등. `score_type="vector_distance"`에서는 **거리가 작을수록** 가까운 후보이다.

모델 두 개를 묻는 질문은 모델별로 **독립 검색**한다. 이 동작은 단위 테스트에서 모의 검색 결과로 검증했다.

## 4. A에게 전달한 샘플 데이터

- 파일: `brother_rag_sample_chunks_v1.jsonl`
- 로컬 B 작업 경로: `data/processed/chunks.jsonl`
- 샘플 개수: **10개** (잉크젯 5개, 레이저 5개)
- 실제 Brother 설명서 내용을 참고해 **수동 작성한 구조 기반 샘플**이다.
- **A의 전체 PDF 파싱·청킹을 완료한 것은 아니다.**
- 표, 각주, 모델 적용 범위, 수치 충돌 등은 A가 원본 PDF와 대조해 검수해야 한다.
- 팀 메신저로 A에게 파일과 메타데이터 규격을 전달했다.

주요 JSONL 필드:

`document_id`, `chunk_id`, `document_type`, `title`, `section`, `content`, `applicable_models`, `source_pdf_page`, `printed_page`, `related_pdf_pages`, `source_url`, `version`, `collected_at`, `data_version`

각 줄이 독립적인 JSON 객체이며, `applicable_models`는 실제 해당 설명서 항목이 적용되는 모델 목록이어야 한다. `docs/interfaces.md`를 최종 계약으로 사용한다.

> 샘플 청크 파일은 `.gitignore` 정책상 GitHub에 올라가지 않았다. A와 C가 실행하려면 별도로 전달받아야 한다.

## 5. 테스트 및 수치 결과

### 자동 테스트

Mac에서 다음 명령으로 실행:

```bash
python -m unittest discover -s tests -v
```

**결과:** `Ran 12 tests ... OK` — 모델명 추출 7개 + 통합 검색 5개.

단위 테스트의 독립 모델 검색은 `unittest.mock`으로 검증했으며, 최종 전체 PDF 및 공식 Runner 평가를 의미하지는 않는다.

### 실험 A — 모델명 분리 효과

질문: `MFC-L2805DW의 피크 소비 전력은 얼마입니까?`

| 방식 | 정답 청크 순위 | Cosine 거리 |
| --- | ---: | ---: |
| 원본 질문 전체를 임베딩 | 4위 | 0.5069 |
| 모델명 제거 + 메타데이터 필터 | **1위** | **0.2488** |

정답 청크: `MAN-LASER-CVL2508#p622#b-sample-06`, PDF 622쪽. 수동 샘플 내용상 피크 소비 전력은 약 **920 W**.

이 결과는 **샘플 10개와 이 질문에서 확인된 개선**이며 모든 질문에 대한 보편적인 성능 향상을 보증하지 않는다.

### 실험 B — 샘플 검색 평가

미리 정해 둔 샘플 청크를 기준으로 4문제를 평가한 결과:

- **Hit@1 = 4/4 (100%)**
- **Hit@3 = 4/4 (100%)**

네 질문 모두 기대 청크가 1위였다. **공식 대회 정확도 100%가 아니다.** 질문은 샘플 데이터를 보고 수동 선택했고 `evaluation/dev_questions.jsonl`은 확인 당시 0줄이었다. `evaluation/run_eval.py`도 설명 문자열만 있었다.

### 실험 C — A4 다용도 용지함 조건

질문: `DCP-T830DW의 다용도 용지함에 A4 용지를 몇 장 넣을 수 있나요?`

1. 1위: PDF **460쪽** Letter/A4 각주 — 거리 **0.2514**
2. 2위: PDF **61쪽** 용지 크기별 용량표 — 거리 **0.2758**
3. 3위: PDF **459쪽** 사양표 — 거리 **0.3640**

수동 샘플에는 **1매와 80매**가 서로 다른 조건으로 기록되어 있다. B 검색기는 관련 청크를 함께 찾았지만, **원본 PDF에서 표의 적용 범위, 용지 크기 경계, 각주를 검수하지 않은 상태에서 단일 답변으로 확정하면 안 된다.** A에게 검수 요청 사항으로 전달했다.

### 현재 검색기의 한계

- 샘플이 **10개**라 후보 전체를 Chroma에서 읽고 **Python 단계에서 적용 모델을 필터**한다. 전체 PDF 규모에서는 확장성이 낮다.
- 전체 데이터를 받아 재인덱싱할 때 샘플 청크가 남지 않도록 인덱스 버전을 분리하거나 기존 샘플 인덱스를 명시적으로 정리해야 한다.
- Hybrid(BM25+Vector), RRF, Re-ranking, 공식 DEV 질문 기반 평가가 아직 미완료이다.
- 최종 답변 품질은 C의 생성기 연결 이후 별도로 측정해야 한다.

## 6. C와의 연결 계약

C 브랜치 확인 당시:

- `app.py`: Streamlit UI를 위한 기본 파일
- `server.py`: FastAPI, `GET /health`, `POST /agent/invoke` 정의
- `src/pipeline.py`: `answer_question()`에 TODO가 남은 임시 거부 응답
- `src/generate.py`: `generate(question, hits, llm=None)`의 OpenAI 호출 구현 부분 확인

연결 흐름의 예시:

```python
from src.retriever import retrieve
from src.generate import generate

result = retrieve(question, mode="vector", top_k=5)
hits = result["candidates"]
response = generate(question, hits)
```

C는 `result["status"]`를 확인해 모델 누락·미지원·검색 오류를 처리해야 한다. 반환되는 `response`의 `meta` 등 측정용 부가 정보는 C의 API 규격에 맞게 제거/처리해야 한다.

Runner의 응답 형식:

```json
{
  "answer": "근거에 따른 한국어 답변",
  "evidence": [
    {
      "document_id": "MAN-LASER-CVL2508",
      "pdf_page": 622,
      "title": "피크 소비 전력",
      "section": null,
      "url": null
    }
  ],
  "abstained": false,
  "retrieved_chunk_ids": ["MAN-LASER-CVL2508#p622#b-sample-06"]
}
```

위 JSON은 **형식 예시**이며, 전체 API 연동 테스트 성공 기록이 아니다. `pdf_page`는 물리 PDF 페이지를 사용한다.

## 7. GitHub 작업 내역

확인된 커밋:

| 커밋 | 내용 |
| --- | --- |
| `47482c8` | `feat: add baseline vector retrieval` |
| `8522650` | `chore: add vector search dependencies` |
| `95e1213` | `docs: record baseline retrieval experiments` |

모두 `dara` 브랜치에 푸시되었다. `git status --short --branch` 결과는 `## dara...origin/dara`로 변경사항 없는 동기화 상태였다.

PR #28: https://github.com/jin-park0115/brother-rag/pull/28

**PR 생성과 코드의 `main` 병합은 다르다.** 팀원 검토 및 C와의 통합 테스트 후 병합해야 한다.

Git은 로컬 사용자명/호스트명을 커밋 작성자로 자동 설정했다는 경고를 표시했지만 Push는 성공했다. 이후 커밋 작성자 이메일을 GitHub 계정 설정에 맞게 고정하면 좋다.

## 8. 다음 날 Windows에서 다시 시작하기

### 시작 전 준비물

1. Git 및 **Python 3.12 (64비트)** 설치 가능한 Windows PC.
2. GitHub 저장소 접근 권한.
3. A에게 전달한 **샘플 JSONL** 또는 A가 완성한 **전체 `chunks.jsonl`** 파일.
4. 개인 OpenAI API 키 (안전한 경로로 준비하고 채팅방에 공유 금지).
5. Windows용 가상환경을 **새로 생성**할 것. Mac의 `.venv` 폴더는 복사해서 사용하지 않는다.

### 8-1. Windows PowerShell에서 코드 받기

```powershell
git clone https://github.com/jin-park0115/brother-rag.git
cd brother-rag
git fetch origin
git switch dara
```

이미 프로젝트가 클론돼 있다면:

```powershell
cd <프로젝트_폴더>
git fetch origin
git switch dara
git pull --ff-only origin dara
```

> PowerShell 코드에서 `<프로젝트_폴더>`는 실제 경로로 교체한다. 실행 시 꺾쇠를 그대로 쓰지 않는다.

### 8-2. 가상환경 및 패키지

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m pip check
```

Windows가 PowerShell 실행 정책 때문에 가상환경 활성화를 거부한다면, 해당 **PowerShell 창에만** 다음을 적용하고 다시 활성화한다.

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

학교 PC 보안정책상 변경이 금지된 경우 무리하게 우회하지 말고 관리자/운영 규정을 따른다.

### 8-3. `.env` 만들기

프로젝트 최상위 폴더에서 `notepad .env`를 실행하여 다음 형식을 입력한다. `여기에_키`는 본인의 실제 키로 교체한다.

```dotenv
OPENAI_API_KEY=여기에_키
OPENAI_EMBEDDING_MODEL=text-embedding-3-small
```

`.env` 파일은 Git에 추가하지 않는다.

### 8-4. 청크 파일 배치 및 인덱스 생성

팀 메신저/USB 등으로 받은 파일을 다음 위치에 저장한다.

```text
brother-rag/
└─ data/
   └─ processed/
      └─ chunks.jsonl
```

PowerShell:

```powershell
(Get-Content data\processed\chunks.jsonl | Measure-Object -Line).Lines
python src/build_index.py
```

샘플 파일이라면 **10**줄이 예상된다. 전체 PDF 데이터로 교체하면 줄 수가 달라진다.

**주의 — 인덱스 오염 방지:** B의 현재 인덱스 경로는 `data/indexes/chroma_sample_v1`이다. 샘플에서 전체 데이터로 교체할 경우, `build_index.py`가 `upsert`로 새 청크를 추가하면서 예전 청크를 그대로 남길 수 있다. 전체 파일을 준비하고 경로를 확인한 뒤 샘플 인덱스만 지우고 다시 빌드한다.

```powershell
Remove-Item -Recurse -Force data\indexes\chroma_sample_v1
python src/build_index.py
```

경로가 없다면 삭제 명령을 생략하면 된다. 다른 인덱스 디렉터리나 원본 PDF, JSONL 파일은 삭제하지 않는다.

### 8-5. 테스트

```powershell
python -m unittest discover -s tests -v
```

다음 명령은 인덱스와 API 키가 준비돼 있을 때 실행한다.

```powershell
python -c "from src.retriever import retrieve; r=retrieve('MFC-L2805DW의 피크 소비 전력은?',mode='vector',top_k=3); print(r['status']); print([x['chunk_id'] for x in r['candidates']])"
```

샘플 10개를 그대로 사용했다면 `MAN-LASER-CVL2508#p622#b-sample-06`이 첫 번째 결과로 나오는 것이 기존 Mac 테스트 결과이다.

## 9. Mac에서 이어서 시작할 때

```bash
cd ~/projects/brother-rag
source .venv/bin/activate
git fetch origin
git status --short --branch
python -m unittest discover -s tests -v
```

`git status`가 다른 팀원의 작업을 반영했다고 뜻하지는 않는다. 브랜치 전환이나 병합 전에는 **항상 현재 브랜치·변경사항을 확인**한다.

## 10. 다음 우선순위

1. **A의 전체 청크 검수·수령:** PDF 페이지, 모델별 적용 범위, 표/각주를 대조하고 `data/processed/chunks.jsonl` 받기.
2. **전체 인덱스 재구축:** 이전 샘플 인덱스와 섞이지 않게 새 인덱스를 생성한 뒤 전체 청크 수 검증.
3. **C와 API 연동:** C가 `src/pipeline.py`에서 B의 `retrieve()` 및 `generate()`를 연결. 처음에는 `vector` 모드 사용.
4. **평가셋 확보:** 공인 DEV 평가 질문을 받으면 검색 Hit@k, 페이지 정확도, 답변 정확도를 분리해 측정.
5. **성능 개선:** BM25 Hybrid, RRF, Re-ranking, 구조적/의미적 청킹을 동일한 평가 기준으로 비교.
6. **병합·재현성:** 팀원 코드 리뷰, CI/API 계약 검사, Windows 재현 후 `main` 병합 및 대회 서버 배포.

### 기록 원칙

**확인된 성과**(테스트 12개 통과, 샘플 Hit@1 4/4, Push 성공)와 **아직 검증하지 않은 성과**(전체 PDF 검색 품질, 실전 제출 점수, 최종 API 연동)를 명확하게 구분한다.
