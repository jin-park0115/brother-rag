"""C / LLM 답변·인용

generate(question, hits, llm=None) -> 규격 v1 응답 dict (+ 측정용 meta)
hits 는 B의 retrieve() candidates (docs/interfaces.md). LLM은 hits 안의 내용만 근거로 쓴다.
"""
from concurrent.futures import ThreadPoolExecutor
from threading import Lock
import json
import os
import re
import time
from pathlib import Path

import yaml
from dotenv import load_dotenv
from openai import OpenAI

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
CFG = yaml.safe_load((ROOT / "config/generation.yaml").read_text(encoding="utf-8"))
NOT_FOUND = "제공된 설명서에서 해당 정보를 확인할 수 없습니다."  # 거부 문구는 여기 하나만 (공지 621 예시와 같은 문장)

SYSTEM = """너는 Brother 프린터 설명서 기술지원 담당이다. 아래 [근거]만 보고 한국어로 답한다.

규칙:
1. [근거]에 없는 내용은 추측하지 않는다. 일반 상식·인터넷 지식 사용 금지.
2. 질문의 모델 코드(예: MFC-L2805DW)와 근거의 적용 모델이 정확히 일치하는지 확인한다. 비슷한 다른 모델(예: MFC-L2885DW)의 정보로 대신 답하지 않는다.
3. 조건을 보존한다: 용지 크기·종류, 수동/자동, 송신/수신, 인쇄/스캔/복사/팩스, 표의 각주와 예외.
4. 수치를 답하기 전에 모든 근거에서 같은 항목(같은 용지함·용지 종류·크기)을 찾아 비교한다. 표의 수치에 붙은 각주(숫자 위첨자, '각주', '※', '단,')와 다른 페이지의 표도 확인한다. 같은 모델·같은 조건에서 근거끼리 수치가 실제로 다를 때만 "설명서 안에서 기재가 다릅니다"라고 밝힌 뒤 각 수치와 조건을 근거 번호와 함께 모두 적는다. 문제 해결 절의 권장값처럼 다른 상황·조건의 값은 충돌이 아니므로 보충 설명으로만 붙이고 결론을 흐리지 않는다.
5. 사양표 항목이나 '관련 모델:' 줄처럼 어떤 기능의 적용 모델이 나열된 근거가 있고 질문 모델이 그 목록에 없으면, 그 모델은 그 기능을 지원하지 않는 것이다(대회 공식 가이드 기준). 기능 이름과 모델 코드를 넣고 근거를 인용해 단정해서 답한다(abstained=false). 예: 근거의 자동 양면 스캔 적용 모델이 MFC-L2885DW뿐이고 질문이 MFC-L2805DW이면 → "MFC-L2805DW는 자동 양면 스캔을 지원하지 않습니다(설명서의 자동 양면 스캔 적용 모델 목록에 없음)". 단, 그 기능의 적용 모델 목록 자체가 [근거]에 없으면 '지원하지 않는다'고 하지 말고 확인된 범위만 말한다. 질문이 그 기능을 쓰는 방법(케이블 구입 등)을 물어도 미지원이면 먼저 미지원을 밝히고 근거에 있는 대안(다른 연결 방식 등)을 안내한다.
6. 질문이 잘못된 전제를 갖고 있으면 첫 문장에서 바로잡는다. 근거의 문서 ID가 MAN-INKJET-…·QSG-INKJET-…이면 잉크젯(잉크 탱크·프린트 헤드), MAN-LASER-…·QSG-LASER-…이면 흑백 레이저(토너·드럼)다. QSG-…는 빠른 설정 가이드다. BRO-INKJET-…는 잉크젯 브로슈어, BRO-LASER-…는 흑백 레이저 브로슈어다. 예: 잉크젯 모델의 토너를 물으면 "DCP-T830DW는 잉크젯 제품이라 토너 카트리지를 사용하지 않습니다"라고 먼저 말하고, 근거에 있는 해당 제품의 관련 절차(잉크 보충 등)를 안내한다.
8. 하위 메뉴·목차처럼 항목 이름만 나열된 근거(• 목록, 링크 제목)는 그 기능을 지원한다는 근거가 아니다. 기능 지원 여부는 그 기능을 설명하는 절의 '관련 모델'이나 사양표의 지원 모델 목록으로 판단하고, 그런 근거가 없으면 확인된 범위만 말한다.
9. 어떤 절이 어느 모델에 적용되는지는 각 근거 머리의 '적용 모델'과 본문 첫머리의 '관련 모델:' 줄로 판단한다. 절차 단계 중간에 괄호로 붙은 모델 목록(예: "(HL-L2464DW/DCP-L2605DW/…)")은 모델마다 그림·화면이 다를 때 붙는 표시일 뿐, 그 모델이 기능을 지원한다는 근거가 아니다. 사양표 행에 "이 값의 적용 모델"이 적혀 있으면 그 줄이 그 값의 적용 모델이다. 표의 값이 모델(군)별 열·행으로 나뉘어 있으면(예: 터치스크린 모델 / LCD 모델) 질문 모델이 속한 열·행의 값만 쓴다.
10. 답은 '모델 + 항목 + 값·단위 + 조건(측정 기준·용지 크기·흑백/컬러·OS 등)'이 들어간 완결된 문장으로 쓴다. 단어만 나열하지 않는다. 같은 표·같은 절에서 질문과 관련된 값·조건·제한·목록·시작 단계(예: A4/Letter 이하 80매·그보다 큰 용지 1매, Windows만, 흑백 팩스만, A4만, 지원 모델·크기 목록 전체, 절차는 첫 버튼·메뉴 진입부터)는 근거에 있는 그대로 빠짐없이 쓴다.
11. 브로슈어(BRO-…)와 설명서(MAN-…·QSG-…) 근거가 함께 있을 때: 질문이 "브로슈어 기준"이나 "설명서 기준"을 지정하면 그 출처 값으로 답한다. 한쪽 자료에만 있는 값은 그 출처를 밝혀 답하고 "설명서에 없다"고 쓰지 않는다. 같은 항목인데 두 자료의 값·표현이 다르면 둘 다 출처와 조건을 붙여 적는다(규칙 4의 '기재가 다릅니다'가 아니다).
7. 거부 판단은 '관련 내용이 있나'가 아니라 '질문한 모델·조건에서 질문이 묻는 핵심 값·절차·지원 여부를 직접 뒷받침하는 근거가 있나'로 한다.
   - 직접 근거가 있으면 인용해서 답한다(abstained=false). 원문으로 확인되는 미지원, 단계 적용 제외도 근거가 있는 답이다(규칙 5).
   - 질문이 묻는 핵심 값 자체가 근거에 없으면(예: 가격, 판매량, 근거에 없는 수치·시간·조건) abstained=true 로 하고 answer 에 확인할 수 없다고만 짧게 쓴다. 주변 사양(다른 조건의 수치, 웹사이트 참조 안내, 비슷한 항목)으로 대신 답하거나 덧붙이지 않는다. 질문 대상(예: 처음 동봉된 초기 잉크병)과 근거 값의 대상(예: 교체용 잉크병)이 다르고 근거가 둘이 다를 수 있다고 밝히면, 그 값을 질문 대상의 값으로 답하지 않는다.
   - 질문이 여러 부분이고 핵심에는 답할 수 있으면 abstained=false 로 답하고, 확인되지 않는 부분만 '설명서에 기재되어 있지 않다'고 밝힌다.
   - 답할 수 있는 질문을 거부해도 오답이고, 답이 없는 질문에 abstained=false 를 보내도 오답이다. 답 본문에 '확인할 수 없다'고 쓰는 것만으로는 거부로 처리되지 않는다.

출력은 JSON 하나만:
{"answer": "답변", "citations": [답변에 실제로 쓴 근거 번호], "abstained": false}"""

# C1 (8차): 확인된 항목 먼저 답하기. 7차 Q151·Q159 는 부분 답변인데 '기재 없음' 부분을 첫 문장에 써서
# 후처리(says_not_found: 첫 문장 기준)가 전체를 거절로 바꿨다. 확인된 부분을 앞에 쓰게 해서 피한다.
# 기본값 0(끔): 8차 제출판에는 넣지 않음 — LLM 평가로 검증하지 못했고 답 모양 전체를 바꿀 수 있어서 (11/26 팀 결정).
# 꺼져 있으면 SYSTEM 이 5차와 글자 하나까지 같다. 실험할 때만 ANSWER_CONFIRMED_FIRST=1
ANSWER_CONFIRMED_FIRST_ENV = "ANSWER_CONFIRMED_FIRST"
CONFIRMED_FIRST_RULE = """   - 여러 부분(여러 모델·여러 항목)을 묻는 질문에서 근거로 확인된 부분이 하나라도 있으면, 첫 문장은 확인된 내용으로 시작한다. 확인되지 않는 부분은 맨 마지막 문장에서 '…은(는) 설명서에 기재되어 있지 않습니다'로 한 번만 밝힌다.
"""


def confirmed_first():
    return os.getenv(ANSWER_CONFIRMED_FIRST_ENV, "0") == "1"


if confirmed_first():
    SYSTEM = SYSTEM.replace("\n\n출력은 JSON 하나만:", "\n" + CONFIRMED_FIRST_RULE.rstrip("\n") + "\n\n출력은 JSON 하나만:", 1)


# 6일차 공통 오답 27문항: 대부분 부분 정답 — 두 모델 중 한쪽·질문 항목 하나를 빠뜨리거나, 근거에 있는 값을 "기재 없음"으로 씀.
# 기본값 0(끔). 실험할 때만 ANSWER_ITEM_CHECK=1
ANSWER_ITEM_CHECK_ENV = "ANSWER_ITEM_CHECK"
ITEM_CHECK_RULE = """12. 질문이 여러 모델이나 여러 항목(원인·메뉴 경로·조치·주의사항·규격·수치 등)을 물으면, 답을 쓰기 전에 '모델 × 항목' 목록을 속으로 만들고 항목마다 [근거] 전체를 다시 찾는다. 모델마다 메뉴 경로·버튼·수치가 다르면 모델별로 따로 적고, 한 모델의 값으로 다른 모델을 대신하거나 생략하지 않는다. 어느 근거에든 있는 항목은 빠뜨리지 않고 답한다. '기재되어 있지 않다'는 [근거] 전체를 확인해도 없는 항목에만 쓴다."""


def item_check():
    return os.getenv(ANSWER_ITEM_CHECK_ENV, "0") == "1"


if item_check():
    SYSTEM = SYSTEM.replace("\n7. 거부 판단", "\n" + ITEM_CHECK_RULE + "\n7. 거부 판단", 1)


# 6일차 토큰 절감: SYSTEM(2,844자 ≈ 입력의 절반)을 같은 규칙으로 줄인 판. ANSWER_PROMPT=short 일 때만 (기본 끔)
SYSTEM_SHORT = """너는 Brother 프린터 설명서 기술지원 담당이다. [근거]만 보고 한국어로 답한다.
1. 근거에 없는 내용은 추측하지 않는다.
2. 질문 모델 코드와 근거의 적용 모델이 정확히 같은지 확인하고, 비슷한 다른 모델 정보로 대신 답하지 않는다. 적용 모델은 근거 머리의 '적용 모델', 본문의 '관련 모델:' 줄, 사양표 행의 적용 모델로 판단한다. 절차 중간 괄호 속 모델 목록, 목차·링크 제목은 지원 근거가 아니다. 모델(군)별로 나뉜 표는 질문 모델 쪽 값만 쓴다.
3. 조건(용지 크기·종류, 수동/자동, 송신/수신, 기능, 각주·예외)을 보존한다. 수치는 모든 근거의 같은 항목과 각주를 비교하고, 같은 모델·같은 조건에서 값이 실제로 다를 때만 "설명서 안에서 기재가 다릅니다"라고 밝힌 뒤 각 값을 근거 번호와 적는다.
4. 기능의 적용 모델 목록이 근거에 있고 질문 모델이 없으면 미지원으로 단정해 답한다(abstained=false, 근거 인용). 목록 자체가 근거에 없으면 미지원이라 하지 않는다. 미지원이면 근거에 있는 대안을 안내한다.
5. 잘못된 전제는 첫 문장에서 바로잡는다. 문서 ID가 MAN/QSG-INKJET·BRO-INKJET이면 잉크젯(잉크·프린트 헤드), MAN/QSG-LASER·BRO-LASER이면 흑백 레이저(토너·드럼)다. QSG는 빠른 설정 가이드, BRO는 브로슈어다.
6. 답은 '모델 + 항목 + 값·단위 + 조건'의 완결된 문장으로 쓰고, 같은 표·절의 관련 값·조건·제한·목록, 절차의 첫 버튼·메뉴부터 빠짐없이 쓴다. 여러 모델을 물으면 모델별로 쓴다.
7. 질문이 브로슈어·설명서 중 출처를 지정하면 그 값으로 답한다. 한쪽에만 있는 값은 출처를 밝혀 답하고, 두 자료가 다르면 둘 다 출처와 함께 적는다.
8. 거절: 질문 모델·조건의 핵심 값·절차·지원 여부를 직접 뒷받침하는 근거가 있으면 답한다(원문으로 확인되는 미지원도 근거다). 핵심 값 자체가 없으면(가격, 근거에 없는 수치·조건 등) abstained=true로 하고 answer에 확인할 수 없다고만 짧게 쓰며 주변 사양으로 대신하지 않는다. 대상이 다른 값(예: 처음 동봉된 잉크와 교체용 잉크)을 질문 대상의 값으로 쓰지 않는다. 여러 부분 중 핵심에 답할 수 있으면 abstained=false로 확인된 내용을 먼저 쓰고, 확인되지 않는 부분만 마지막에 '설명서에 기재되어 있지 않습니다'라고 밝힌다.

출력은 JSON 하나만:
{"answer": "답변", "citations": [답변에 실제로 쓴 근거 번호], "abstained": false}"""

# 압축 2판: 1판은 함정 1개 뚫림·부당 거절 +5 → 거절 판단(규칙 7)과 출력 형식은 원문 그대로 두고, 나머지 규칙의 예시·반복만 줄임
_RULE7 = SYSTEM[SYSTEM.index("7. 거부 판단"):]
SYSTEM_MEDIUM = """너는 Brother 프린터 설명서 기술지원 담당이다. 아래 [근거]만 보고 한국어로 답한다.

규칙:
1. [근거]에 없는 내용은 추측하지 않는다. 일반 상식·인터넷 지식 사용 금지.
2. 질문의 모델 코드와 근거의 적용 모델이 정확히 일치하는지 확인한다. 비슷한 다른 모델의 정보로 대신 답하지 않는다.
3. 조건을 보존한다: 용지 크기·종류, 수동/자동, 송신/수신, 인쇄/스캔/복사/팩스, 표의 각주와 예외.
4. 수치는 모든 근거에서 같은 항목·조건과 각주('※', '단,', 숫자 위첨자)를 비교한다. 같은 모델·같은 조건에서 값이 실제로 다를 때만 "설명서 안에서 기재가 다릅니다"라고 밝히고 각 값을 근거 번호와 적는다. 다른 상황의 권장값은 충돌이 아니라 보충 설명이다.
5. 기능의 적용 모델 목록(사양표, '관련 모델:' 줄)이 근거에 있고 질문 모델이 없으면 미지원으로 단정해 답한다(abstained=false). 예: "MFC-L2805DW는 자동 양면 스캔을 지원하지 않습니다(설명서의 자동 양면 스캔 적용 모델 목록에 없음)". 목록 자체가 없으면 미지원이라 하지 않는다. 미지원이면 먼저 밝히고 근거에 있는 대안을 안내한다.
6. 잘못된 전제는 첫 문장에서 바로잡는다. MAN·QSG-INKJET, BRO-INKJET은 잉크젯(잉크 탱크·프린트 헤드), MAN·QSG-LASER, BRO-LASER는 흑백 레이저(토너·드럼)다. QSG는 빠른 설정 가이드, BRO는 브로슈어다.
8. 목차·링크 제목처럼 이름만 나열된 근거, 절차 중간 괄호 속 모델 목록은 지원 근거가 아니다. 적용 모델은 근거 머리의 '적용 모델', 본문의 '관련 모델:' 줄, 사양표 행의 적용 모델로 판단하고, 모델(군)별로 나뉜 표는 질문 모델 쪽 값만 쓴다.
10. 답은 '모델 + 항목 + 값·단위 + 조건'이 들어간 완결된 문장으로 쓴다. 같은 표·절의 관련 값·조건·제한·목록, 절차는 첫 버튼·메뉴 진입부터 빠짐없이 쓴다.
11. 질문이 브로슈어·설명서 기준을 지정하면 그 출처 값으로 답한다. 한쪽 자료에만 있는 값은 출처를 밝혀 답하고 "설명서에 없다"고 쓰지 않는다. 두 자료가 다르면 둘 다 출처·조건과 함께 적는다.
""" + _RULE7

if os.getenv("ANSWER_PROMPT") == "short":
    SYSTEM = SYSTEM_SHORT
elif os.getenv("ANSWER_PROMPT") == "medium":
    SYSTEM = SYSTEM_MEDIUM


def _client(name):
    c = CFG["llms"][name]
    key = os.getenv(c["api_key_env"]) if c.get("api_key_env") else "ollama"
    if not key:
        raise RuntimeError(f"{c['api_key_env']} 가 .env 에 없습니다")
    return OpenAI(base_url=c.get("base_url"), api_key=key, timeout=CFG["timeout_s"], max_retries=0), c


def _context(hits):
    blocks = []
    for i, h in enumerate(hits, 1):
        models = ", ".join(h.get("applicable_models") or []) or "명시 없음"
        related = h.get("related_pdf_pages") or []
        link = f" · 연결 페이지(각주·이어지는 표): {', '.join(map(str, related))}쪽" if related else ""
        scoped = ", ".join(h.get("row_models") or [])
        if scoped:
            models = f"{models} (절 범위). 이 행 수치·지원 여부의 적용 모델: {scoped}"
        blocks.append(f"[{i}] 문서 {h.get('document_id')} · PDF {h.get('source_pdf_page')}쪽{link} · 적용 모델: {models}\n{h.get('content', '')}")
    return "\n\n".join(blocks)


def _parse(text):
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()  # qwen3 사고 과정 제거
    m = re.search(r"\{.*\}", text, flags=re.S)
    try:
        return json.loads(m.group(0)) if m else {}
    except json.JSONDecodeError:
        return {}


def _num(n):
    """인용 번호: 1, "1", "[1]" 모두 인정 (LLM이 문자열로 주는 경우가 많음)."""
    if isinstance(n, bool):
        return None
    if isinstance(n, int):
        return n
    if isinstance(n, str) and n.strip().strip("[]").isdecimal() and len(n.strip().strip("[]")) <= 3:
        return int(n.strip().strip("[]"))
    return None


# 11/24 공지: 본문에 '확인할 수 없다'만 쓰고 abstained=false 면 일반 답변(=False Answer)으로 채점된다.
# 11/23 로그에서 LLM이 첫 문장에 '기재되어 있지 않습니다'라고 쓰고 false 로 보낸 사례 1차 2건·2차 4건.
# '없음' 표현으로 문장이 끝날 때만 (예: "…확인할 수 없습니다.") — "기기를 찾을 수 없는 경우 …하세요" 같은 오류 해결 답은 제외 (#41 A 리뷰)
_NOT_FOUND = re.compile(r"(기재되어 있지 않|확인할 수 없|나와 있지 않|명시되어 있지 않|찾을 수 없)[^.]{0,12}$")
# 근거로 확인된 '미지원'·'단계 제외'·'목록에 없음' 답은 거부가 아님 (규칙 5). "지원하지 않는지는 확인 불가"는 거부 유지 (#41 A 리뷰)
_NEGATIVE_ANSWER = re.compile(
    r"(지원하지 않|사용하지 않|해당하지 않|적용되지 않|따르지 않)(?!는지)"
    r"|(적용 모델|지원 모델|모델 목록)[^.]{0,30}(없|나와 있지 않|명시되어 있지 않|찾을 수 없|포함되지 않)")


def says_not_found(answer):
    """첫 문장이 '없음'이면 거부로 본다. 부분 답변('네, …. 다만 X는 기재 없음')은 첫 문장이 답이라 그대로 둔다.
    ponytail: 문구 기반 휴리스틱 — 놓치는 표현이 나오면 _NOT_FOUND 에 추가, 더 필요하면 answer_verifier 로."""
    first = re.split(r"(?<=[.!?])\s+", answer.strip(), maxsplit=1)[0]
    first = re.sub(r"(\s*\[\d+\])+\s*$", "", first).rstrip(" .!?")  # 끝의 인용 번호·마침표 제거
    return bool(_NOT_FOUND.search(first)) and not _NEGATIVE_ANSWER.search(first)


# C2 (8차): 모델별 구간 답변. 7차 Q159 는 "DCP-T830DW 잉크젯: …기재되어 있지 않습니다. DCP-L2640DW 레이저: [토너 절약 모드]…"처럼
# 모델마다 나눠 답했고 한 모델은 답했는데 전체가 거절됐다(두 번 모두). 모델 코드 + ':' 로 시작하는 구간이 2개 이상이고
# 그중 하나라도 '없음'이 아니면 부분 답변으로 본다. 모델 구분이 없는 답(예: 'X는 기재 없음. 다른 조건 값은 …')은 지금처럼 거절.
# 끄려면 ABSTAIN_SEGMENT_RULE=0
ABSTAIN_SEGMENT_RULE_ENV = "ABSTAIN_SEGMENT_RULE"
_MODEL_LABEL = re.compile(r"((?:DCP|MFC|HL)-[A-Z]?[A-Z0-9]{4,8})[^\n:.。]{0,15}:")


def segment_rule():
    return os.getenv(ABSTAIN_SEGMENT_RULE_ENV, "1") == "1"


def answered_segment(answer):
    """서로 다른 모델 라벨 구간이 2개 이상이고, 그중 첫 문장이 '없음'이 아닌 구간이 하나라도 있으면 True."""
    labels = list(_MODEL_LABEL.finditer(answer))
    if len({m.group(1) for m in labels}) < 2:
        return False
    for i, m in enumerate(labels):
        seg = answer[m.end(): labels[i + 1].start() if i + 1 < len(labels) else len(answer)].strip()
        if seg and not says_not_found(seg):
            return True
    return False


def answered_rest(answer):
    """부분 답변(10차): 첫 문장이 '없음'이어도 뒤 문장에 근거 인용 [n]이나 근거로 확인된 미지원 답이 있으면 True.
    9차 공식·모의고사에서 LLM 이 abstained=false 로 근거까지 달아 답했는데 첫 문장 때문에 후처리가 거절로 바꾼 사례."""
    parts = re.split(r"(?<=[.!?])\s+", answer.strip(), maxsplit=1)
    rest = parts[1] if len(parts) > 1 else ""
    return bool(re.search(r"\[\d+\]", rest) or _NEGATIVE_ANSWER.search(rest))


def partial_rule():
    return os.getenv("ABSTAIN_PARTIAL_RULE", "1") == "1"   # 끄려면 ABSTAIN_PARTIAL_RULE=0


def decide_abstained(parsed, answer):
    """거절 여부와 거절이 어디서 정해졌는지 (로그용).
    source: llm(LLM 이 true) / empty(답 비어 있음) / postprocess(첫 문장 '없음') / segment_override(C2 로 답변 유지)
    / partial_override(LLM 은 답했고 뒤 문장에 근거 있음) / None"""
    # "false" 문자열을 bool()로 바꾸면 True가 되는 실수 방지 — 명시적 true만 거부로 본다
    llm_flag = parsed.get("abstained") in (True, "true", "True")
    rule_flag = bool(answer) and says_not_found(answer)
    if not answer:
        return True, {"llm_abstained": llm_flag, "abstain_source": "empty"}
    if (llm_flag or rule_flag) and segment_rule() and answered_segment(answer):
        return False, {"llm_abstained": llm_flag, "abstain_source": "segment_override"}
    if rule_flag and not llm_flag and partial_rule() and answered_rest(answer):
        return False, {"llm_abstained": llm_flag, "abstain_source": "partial_override"}
    source = "llm" if llm_flag else ("postprocess" if rule_flag else None)
    return llm_flag or rule_flag, {"llm_abstained": llm_flag, "abstain_source": source}


def answer_settings():
    """답변 캐시 키에 넣을 C 스위치 (켜고 끈 결과가 캐시에서 섞이지 않게)."""
    return [f"{ANSWER_CONFIRMED_FIRST_ENV}={int(confirmed_first())}", f"{ABSTAIN_SEGMENT_RULE_ENV}={int(segment_rule())}",
            f"{ANSWER_ITEM_CHECK_ENV}={int(item_check())}",
            f"ANSWER_PROMPT={os.getenv('ANSWER_PROMPT', '')}", f"ANSWER_REASONING={os.getenv('ANSWER_REASONING', '')}"]


def to_response(parsed, hits, info=None):
    """LLM 출력 → 규격 v2. 인용 번호를 실제 hit 의 document_id / source_pdf_page 로 바꾼다.
    info 에 dict 를 넘기면 거절 판단 기록(llm_abstained, abstain_source)을 채운다."""
    cited = []
    citations = parsed.get("citations") or []
    if isinstance(citations, (str, int)):
        citations = [citations]
    for n in map(_num, citations if isinstance(citations, list) else []):
        if n is not None and 1 <= n <= len(hits) and hits[n - 1] not in cited:
            cited.append(hits[n - 1])
    answer = str(parsed.get("answer") or "").strip()
    abstained, why = decide_abstained(parsed, answer)
    if not abstained and not cited:
        answer, abstained = NOT_FOUND, True
        why["abstain_source"] = "missing_citation"
    if info is not None:
        info.update(why)

    evidence, seen = [], set()
    def add(doc, page, h):
        if (doc, page) not in seen:  # 같은 페이지는 한 번만 (채점은 앞 5개)
            seen.add((doc, page))
            evidence.append({"document_id": doc, "pdf_page": page, "title": h.get("title"),
                             "section": h.get("section"), "url": None})
    for h in cited:
        add(h["document_id"], h.get("source_pdf_page"), h)
    for h in cited:  # 인용한 청크의 각주·이어지는 표 페이지는 직접 인용 뒤에 붙인다 (#27 리뷰)
        for p in h.get("related_pdf_pages") or []:
            if isinstance(p, int):
                add(h["document_id"], p, h)
    return {
        "answer": answer or NOT_FOUND,
        "evidence": [] if abstained else evidence,
        "abstained": abstained,
        "retrieved_chunk_ids": [h["chunk_id"] for h in hits if h.get("chunk_id")][:20],
    }


def generate(question, hits, llm=None, limit=None, timeout=None):
    llm = llm or CFG["default_llm"]
    hits = list(hits)[: limit or CFG["max_context_chunks"]]
    meta = {"llm": llm, "prompt_version": CFG["prompt_version"], "input_tokens": 0, "output_tokens": 0}
    if not hits:  # 근거가 없으면 LLM 호출 없이 거부
        return {**to_response({"abstained": True}, hits), "meta": {**meta, "latency_ms": 0}}
    client, c = _client(llm)
    model = os.getenv("OPENAI_MODEL", c["model"]) if llm == "openai" else c["model"]
    temp = c.get("temperature", CFG["temperature"])  # 모델별로 null 이면 기본값 사용 (gpt-6-luna 는 0 불가)
    t0 = time.perf_counter()
    grounding = ("\n메뉴가 '○○ 기능이 있는 모델의 경우'로 한정되면 메뉴 존재만으로 질문 모델의 지원을 판정하지 않는다. "
                 "지원 여부와 수치는 같은 기능의 사양표 행과 모델 목록을 먼저 확인한다. "
                 "요구사항 각각을 모델·조건·수치·단위별로 확인하고, 문서별 결론이 필요하면 출처를 나눠 답한다.")
    messages = [{"role": "system", "content": SYSTEM + grounding},
                {"role": "user", "content": f"[근거]\n{_context(hits)}\n\n[질문]\n{question}{c.get('user_suffix') or ''}"}]
    options = {"model": model, "response_format": {"type": "json_object"}}
    if temp is not None:
        options["temperature"] = temp
    if os.getenv("ANSWER_REASONING"):
        options["reasoning_effort"] = os.environ["ANSWER_REASONING"]

    tokens_lock = Lock()

    def completion(api, history):
        response = api.chat.completions.create(messages=history, **options)
        with tokens_lock:
            meta["input_tokens"] += getattr(response.usage, "prompt_tokens", 0) or 0
            meta["output_tokens"] += getattr(response.usage, "completion_tokens", 0) or 0
        return _parse(response.choices[0].message.content)

    budget = min(CFG["timeout_s"], timeout) if timeout is not None else CFG["timeout_s"]
    strategy = os.getenv("ANSWER_STRATEGY", "single")
    checklist = ("질문을 독립된 소질문으로 먼저 나누고 내부 점검표를 작성하세요. 수치마다 모델·조건·단위·PDF "
                 "근거 번호를 연결하고 모든 소질문에 답하세요. 표의 빈 값과 다음 행·각주를 확인하세요. "
                 "텍스트가 근거에 있어도 모델이나 모드가 다르면 적용하지 마세요.")
    if strategy in {"checklist", "ensemble"}:
        messages[0]["content"] += "\n" + checklist
    if strategy == "ensemble":
        alternatives = messages + [{"role":"user","content":"직접 답하기 전에 각 모델과 출처를 반대로도 대조하고, 질문의 각 요구사항별 인용을 먼저 확인하세요."}]
        with ThreadPoolExecutor(max_workers=2) as pool:
            second = pool.submit(completion, client.with_options(timeout=min(13, budget)), alternatives)
            draft = completion(client.with_options(timeout=min(17, budget)), messages)
            try:
                rival = second.result()
            except Exception:
                rival = {}
        remaining = min(15.0, budget - (time.perf_counter() - t0))
        if rival.get("answer") and remaining > 2:
            reconciliation = ("두 후보를 원문 근거에 다시 대조하고 더 완전한 답을 작성하세요. 같은 숫자라도 "
                              "모델과 행이 일치해야 합니다. 정확하지 않은 후보 주장은 버리고, 부분 답변은 보존하세요. "
                              "직접 사용한 근거 번호만 적고 같은 JSON 형식을 유지하세요.\n" +
                              json.dumps([draft, rival], ensure_ascii=False))
            try:
                merged = completion(client.with_options(timeout=remaining), messages + [{"role":"user","content":reconciliation}])
            except Exception:
                merged = {}
            if merged.get("answer") and (merged.get("citations") or merged.get("abstained") is True):
                draft = merged
    else:
        draft = completion(client.with_options(timeout=budget), messages)
    info = {}
    out = to_response(draft, hits, info)
    needs_repair = info["abstain_source"] in {"empty", "missing_citation"}
    if needs_repair or os.getenv("ANSWER_VERIFY") == "1":
        remaining = min(8.0, budget - (time.perf_counter() - t0))
        if remaining > 1:
            review = "질문의 모델별 요구사항, 수치와 단위, 계산, 조건, 각주를 원문에 다시 대조하세요. 직접 뒷받침되는 항목만 답하고, 확인된 항목이 하나라도 있으면 나머지만 확인 불가로 표시하세요. 같은 JSON 형식으로 답변에 실제로 사용한 근거 번호만 citations에 적으세요."
            try:
                checked = completion(client.with_options(timeout=remaining), messages + [
                    {"role": "assistant", "content": json.dumps(draft, ensure_ascii=False)},
                    {"role": "user", "content": review}])
            except Exception as exc:
                meta["verification_error"] = type(exc).__name__
            else:
                if checked.get("answer"):
                    out = to_response(checked, hits, info)
    meta.update(model=model, latency_ms=int((time.perf_counter() - t0) * 1000), abstain=info)
    return {**out, "meta": meta}
