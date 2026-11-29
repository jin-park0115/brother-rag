# FINAL 제출 전 확인

| 항목 | 결과 |
|---|---|
| 권장 로컬 후보 | `da7e645499a576fb5ffdcc94a1401395e10c2af4` |
| 작업 브랜치 | `final-accuracy-optimization` |
| 로컬 서버 | 루프백에서 실제 기동 및 색인/사양표 예열 확인. 검증용 프로세스 종료 |
| `GET /health` | HTTP 200, status=ok |
| `POST /agent/invoke` | 로컬 사전 점검 통과. 실제 정전 질문 결과 24시간, 잉크젯 설명서 PDF 413쪽, 2.656초, 730바이트 |
| API v2 | 46개 unittest 통과. 1,042회 실응답에서 usage 모델 및 토큰 합계와 Evidence 최대 5개 검증 |
| Evidence | 6문서 ID와 문서별 물리 PDF 페이지 범위, 중복 제거, 문항별 인용 확인 |
| 독립 실행 | 521문항×2, 완성 답변 캐시 적중 0회 |
| 타임아웃 | 서버 50초 예산, 전체 측정 최대 17.771초 |
| 인증 | 기존 Brother `.env`로 공식 모델 호출 성공. Platform 프로젝트 이름은 인증 결과로 확인 불가. `.env` Git 제외 확인 |
| FINAL Portal Preflight | 미실행. 공식 엔드포인트 및 포털에서 별도 검증 필요 |
| 실제 제출 / 원격 push | 미실행 |

## Windows 실행

작업 사본으로 이동한 뒤 기존 Brother 프로젝트의 `.env`를 Uvicorn에 넘긴다. 아래 실행 경로는 이번 환경에서 설치와 검증을 마친 가상환경을 사용한다. 이미 만든 Chroma 색인은 이 사본의 `data/indexes/chroma_v1`에 있다.

```powershell
Set-Location 'C:/Users/dara0/Documents/Codex/2026-11-30/files-mentioned-by-the-user-official/outputs/brother-rag'
$RagPython = '../../work/runtime/Scripts/python.exe'
& $RagPython -m uvicorn server:app --host 127.0.0.1 --port 18744 --env-file 'C:/dev/brother-rag/.env'
```

별도 터미널에서 동일 디렉터리로 이동해 확인한다.

```powershell
Invoke-RestMethod 'http://127.0.0.1:18744/health'
& '../../work/runtime/Scripts/python.exe' -m unittest discover -s tests
& '../../work/runtime/Scripts/python.exe' evaluation/final_replay.py evaluation/final_mock.jsonl --out logs/recheck_mock.jsonl
```

새 환경에는 `requirements.txt`를 설치하고 같은 PDF·청크·색인을 준비한다. 색인을 재생성할 때는 승인된 프로젝트 키를 로컬 .env로 제공하고 `python -m src.build_index`를 사용한다. 운영자는 Portal에서 요구하는 실제 접근 가능한 엔드포인트와 제출 SHA를 확인한 뒤 외부 Preflight를 수행해야 한다.
