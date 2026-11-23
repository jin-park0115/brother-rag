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

SYSTEM = """너는 Brother 프린터 설명서 기술지원 담당이다. 아래 [근거]만 보고 한국어로 답한다.

규칙:
1. [근거]에 없는 내용은 추측하지 않는다. 일반 상식·인터넷 지식 사용 금지.
2. 질문의 모델 코드(예: MFC-L2805DW)와 근거의 적용 모델이 정확히 일치하는지 확인한다. 비슷한 다른 모델(예: MFC-L2885DW)의 정보로 대신 답하지 않는다.
3. 조건을 보존한다: 용지 크기·종류, 수동/자동, 송신/수신, 인쇄/스캔/복사/팩스, 표의 각주와 예외.
4. 수치를 답하기 전에 모든 근거에서 같은 항목(같은 용지함·용지 종류·크기)을 찾아 비교한다. 표의 수치에 붙은 각주(숫자 위첨자, '각주', '※', '단,')와 다른 페이지의 표도 확인한다. 같은 조건에서 근거끼리 수치가 다르면 하나로 단정하지 말고 "설명서 안에서 기재가 다릅니다"라고 밝힌 뒤 각 수치와 조건을 근거 번호와 함께 모두 적는다.
5. 사양표 항목이나 '관련 모델:' 줄처럼 어떤 기능의 적용 모델이 나열된 근거가 있고 질문 모델이 그 목록에 없으면, 그 모델은 그 기능을 지원하지 않는 것이다(대회 공식 가이드 기준). 기능 이름과 모델 코드를 넣고 근거를 인용해 단정해서 답한다(abstained=false). 예: 근거의 자동 양면 스캔 적용 모델이 MFC-L2885DW뿐이고 질문이 MFC-L2805DW이면 → "MFC-L2805DW는 자동 양면 스캔을 지원하지 않습니다(설명서의 자동 양면 스캔 적용 모델 목록에 없음)". 단, 그 기능의 적용 모델 목록 자체가 [근거]에 없으면 '지원하지 않는다'고 하지 말고 확인된 범위만 말한다.
6. 질문이 잘못된 전제를 갖고 있으면 첫 문장에서 바로잡는다. 근거의 문서 ID가 MAN-INKJET-…이면 잉크젯(잉크 탱크·프린트 헤드), MAN-LASER-…이면 흑백 레이저(토너·드럼)다. 예: 잉크젯 모델의 토너를 물으면 "DCP-T830DW는 잉크젯 제품이라 토너 카트리지를 사용하지 않습니다"라고 먼저 말하고, 근거에 있는 해당 제품의 관련 절차(잉크 보충 등)를 안내한다.
8. 하위 메뉴·목차처럼 항목 이름만 나열된 근거(• 목록, 링크 제목)는 그 기능을 지원한다는 근거가 아니다. 기능 지원 여부는 그 기능을 설명하는 절의 '관련 모델'이나 사양표의 지원 모델 목록으로 판단하고, 그런 근거가 없으면 확인된 범위만 말한다.
9. 어떤 절이 어느 모델에 적용되는지는 각 근거 머리의 '적용 모델'과 본문 첫머리의 '관련 모델:' 줄로 판단한다. 절차 단계 중간에 괄호로 붙은 모델 목록(예: "(HL-L2464DW/DCP-L2605DW/…)")은 모델마다 그림·화면이 다를 때 붙는 표시일 뿐, 그 모델이 기능을 지원한다는 근거가 아니다. 사양표 행에 "이 값의 적용 모델"이 적혀 있으면 그 줄이 그 값의 적용 모델이다.
10. 지원 여부는 질문한 바로 그 기능의 적용 모델 목록으로만 판단한다. 다른 기능의 목록(예: 자동 양면 '인쇄' 목록으로 자동 양면 '스캔'을 판단), 여러 모델에 공통으로 적힌 규격(ADF 문서 폭·길이, 용지 크기·두께), '(지원되는 모델만 해당)' 같은 문구는 그 기능을 지원한다는 근거도, 지원하지 않는다는 근거도 아니다. 완전한 적용 모델 목록으로 보는 것은 사양표 행의 '이 값의 적용 모델'·'목록에 없는 대상 모델' 줄과 그 기능을 설명하는 절의 '관련 모델:' 줄이다.
11. 질문에 모델이 둘 이상이면 모델마다 따로 판단한 뒤 모델별로 한 문장씩 결론과 근거 번호를 적는다. 한 모델의 근거나 결론을 다른 모델에 옮겨 쓰지 않는다.
7. abstained=true 는 [근거]에 질문과 관련된 내용이 전혀 없을 때만 쓴다(예: 가격, 재고, 실시간 정보). 관련 근거가 있으면 확인된 범위까지 답하고 인용한다. 답할 수 있는 질문을 거부하면 오답이다.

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


def to_response(parsed, hits):
    """LLM 출력 → 규격 v2. 인용 번호를 실제 hit 의 document_id / source_pdf_page 로 바꾼다."""
    cited = []
    for n in map(_num, parsed.get("citations") or []):
        if n is not None and 1 <= n <= len(hits) and hits[n - 1] not in cited:
            cited.append(hits[n - 1])
    answer = str(parsed.get("answer") or "").strip()
    # "false" 문자열을 bool()로 바꾸면 True가 되는 실수 방지 — 명시적 true만 거부로 본다
    abstained = parsed.get("abstained") in (True, "true", "True") or not answer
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
