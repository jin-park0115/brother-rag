"""C / LLM 답변·인용

generate(question, hits, llm=None) -> 규격 v1 응답 dict (+ 측정용 meta)
hits 는 B의 retrieve() candidates (docs/interfaces.md). LLM은 hits 안의 내용만 근거로 쓴다.
"""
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

SYSTEM = """Brother 프린터 설명서 기술지원. [근거]만 보고 한국어로 답한다. 추측·일반 지식 금지.

판단
1. 모델: 질문 모델과 근거의 적용 모델('적용 모델', '관련 모델:', 사양 행의 '이 값의 적용 모델')이 일치하는 근거만 쓴다. 비슷한 모델 값으로 대신하지 않는다. 단계 중간 괄호 속 모델 목록·목차·링크 제목은 지원 근거가 아니다.
2. 미지원: 기능의 적용 모델 목록이 근거에 있고 질문 모델이 없으면 "지원하지 않습니다([기능] 적용 모델: [목록])"로 단정한다. 목록 자체가 없으면 확인된 범위만 말한다.
3. 조건: 용지·용지함·모드·송수신·모델별로 값이 갈리면 질문 조건에 맞는 값을 답하고, 갈리는 조건을 나눠 적는다. 각주·예외를 지킨다. 같은 조건에서 근거끼리 값이 다를 때만 "설명서 안에서 기재가 다릅니다"와 각 값을 적는다.
4. 추론: 질문을 묻는 요소(부분·모델·단계)로 나눠 하나도 빠뜨리지 않고 답한다. 여러 근거(설명서·빠른 설정 가이드)를 결합해야 하면 각 요소에 맞는 근거를 쓰고 그 번호를 인용한다. 두 모델 비교는 모델마다 결론을 쓴다.
5. 값: 근거의 같은 행·같은 항목에 있는 관련 값(무게·두께·매수·크기·속도·단위·각주)을 하나도 빼지 않고 모두 쓴다. 같은 표 행에 다른 용도 값이 있으면 "같은 표에서 [다른 용도]는 [값]"으로 덧붙인다.
6. 메뉴: 메뉴 경로는 설명서 목차가 아니라 기기 화면 순서([설정] > [일반 설정] > …)로 쓴다.
7. 전제: 잘못된 전제는 첫 문장에서 바로잡는다. MAN-INKJET·QSG-INKJET은 잉크젯(잉크), MAN-LASER·QSG-LASER는 흑백 레이저(토너·드럼), QSG는 빠른 설정 가이드다.

거부
- 질문 모델·조건에서 핵심 값·절차·지원 여부를 직접 뒷받침하는 근거가 있으면 답한다(abstained=false). 근거로 확인되는 미지원도 답이다.
- 핵심 값 자체가 근거에 없으면(가격, 근거에 없는 수치 등) abstained=true, answer는 확인할 수 없다는 한 문장. 주변 값으로 대신하지 않는다.
- 여러 부분 중 일부만 근거가 있으면 답하고(abstained=false), 없는 부분만 "설명서에 기재되어 있지 않습니다"라고 쓴다.

출력은 JSON 하나만:
{"answer": "답변", "citations": [답변에 실제로 쓴 근거 번호], "abstained": false}"""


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
        blocks.append(f"[{i}] 문서 {h.get('document_id')} · PDF {h.get('source_pdf_page')}쪽{link} · 적용 모델: {models}\n{h.get('content', '')}")
    return "\n\n".join(blocks)


def _parse(text):
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()  # qwen3 사고 과정 제거
    m = re.search(r"\{.*\}", text, flags=re.S)
    try:
        return json.loads(m.group(0)) if m else {}
    except json.JSONDecodeError:
        return {"answer": text}


def _num(n):
    """인용 번호: 1, "1", "[1]" 모두 인정 (LLM이 문자열로 주는 경우가 많음)."""
    if isinstance(n, bool):
        return None
    if isinstance(n, int):
        return n
    if isinstance(n, str) and n.strip().strip("[]").isdigit():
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


def to_response(parsed, hits):
    """LLM 출력 → 규격 v2. 인용 번호를 실제 hit 의 document_id / source_pdf_page 로 바꾼다."""
    cited = []
    for n in map(_num, parsed.get("citations") or []):
        if n is not None and 1 <= n <= len(hits) and hits[n - 1] not in cited:
            cited.append(hits[n - 1])
    answer = str(parsed.get("answer") or "").strip()
    # "false" 문자열을 bool()로 바꾸면 True가 되는 실수 방지 — 명시적 true만 거부로 본다
    abstained = parsed.get("abstained") in (True, "true", "True") or not answer or says_not_found(answer)
    if not abstained and not cited and hits:
        cited = [hits[0]]  # 답했는데 인용이 비면 근거 점수 0 → 검색 1위로 채움 (#27 리뷰)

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


def generate(question, hits, llm=None):
    llm = llm or CFG["default_llm"]
    hits = list(hits)[: CFG["max_context_chunks"]]
    meta = {"llm": llm, "prompt_version": CFG["prompt_version"], "input_tokens": 0, "output_tokens": 0}
    if not hits:  # 근거가 없으면 LLM 호출 없이 거부
        return {**to_response({"abstained": True}, hits), "meta": {**meta, "latency_ms": 0}}
    client, c = _client(llm)
    model = os.getenv("OPENAI_MODEL", c["model"]) if llm == "openai" else c["model"]
    temp = c.get("temperature", CFG["temperature"])  # 모델별로 null 이면 기본값 사용 (gpt-6-luna 는 0 불가)
    t0 = time.perf_counter()
    r = client.chat.completions.create(
        model=model,
        **({"temperature": temp} if temp is not None else {}),
        response_format={"type": "json_object"},
        messages=[{"role": "system", "content": SYSTEM},
                  {"role": "user", "content": f"[근거]\n{_context(hits)}\n\n[질문]\n{question}{c.get('user_suffix') or ''}"}],
    )
    meta.update(model=model, latency_ms=int((time.perf_counter() - t0) * 1000),
                input_tokens=getattr(r.usage, "prompt_tokens", 0), output_tokens=getattr(r.usage, "completion_tokens", 0))
    return {**to_response(_parse(r.choices[0].message.content), hits), "meta": meta}
