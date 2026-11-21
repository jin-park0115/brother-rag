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
NOT_FOUND = "제공된 설명서에서 해당 정보를 찾을 수 없습니다."

SYSTEM = """너는 Brother 프린터 설명서 기술지원 담당이다. 아래 [근거]만 보고 한국어로 답한다.

규칙:
1. [근거]에 없는 내용은 추측하지 않는다. 일반 상식·인터넷 지식 사용 금지.
2. 질문의 모델 코드(예: MFC-L2805DW)와 근거의 적용 모델이 정확히 일치하는지 확인한다. 비슷한 다른 모델(예: MFC-L2885DW)의 정보로 대신 답하지 않는다.
3. 조건을 보존한다: 용지 크기·종류, 수동/자동, 송신/수신, 인쇄/스캔/복사/팩스, 표의 각주와 예외.
4. 근거끼리 수치가 충돌하면 하나로 단정하지 말고 양쪽을 모두 밝힌다.
5. "설명서로 확인할 수 없음"과 "지원하지 않음"을 구분한다. 지원 목록에 없다는 근거가 있을 때만 '지원 목록에 없다'고 말한다.
6. 질문이 잘못된 전제(예: 잉크젯 모델의 토너)를 갖고 있으면 그 점을 먼저 짚는다.
7. 근거로 답할 수 없으면 abstained=true.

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
        blocks.append(f"[{i}] 문서 {h.get('document_id')} · PDF {h.get('source_pdf_page')}쪽 · 적용 모델: {models}\n{h.get('content', '')}")
    return "\n\n".join(blocks)


def _parse(text):
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()  # qwen3 사고 과정 제거
    m = re.search(r"\{.*\}", text, flags=re.S)
    try:
        return json.loads(m.group(0)) if m else {}
    except json.JSONDecodeError:
        return {"answer": text}


def to_response(parsed, hits):
    """LLM 출력 → 규격 v1. 인용 번호를 실제 hit 의 document_id / source_pdf_page 로 바꾼다."""
    cited = []
    for n in parsed.get("citations") or []:
        if isinstance(n, int) and 1 <= n <= len(hits) and hits[n - 1] not in cited:
            cited.append(hits[n - 1])
    abstained = bool(parsed.get("abstained")) or not str(parsed.get("answer") or "").strip()
    return {
        "answer": str(parsed.get("answer") or "").strip() or NOT_FOUND,
        "evidence": [] if abstained else [
            {"document_id": h["document_id"], "pdf_page": h.get("source_pdf_page"),
             "title": h.get("title"), "section": h.get("section"), "url": None}
            for h in cited
        ],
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
    model = c["model"]
    t0 = time.perf_counter()
    r = client.chat.completions.create(
        model=model,
        temperature=CFG["temperature"],
        response_format={"type": "json_object"},
        messages=[{"role": "system", "content": SYSTEM},
                  {"role": "user", "content": f"[근거]\n{_context(hits)}\n\n[질문]\n{question}{c.get('user_suffix') or ''}"}],
    )
    meta.update(model=model, latency_ms=int((time.perf_counter() - t0) * 1000),
                input_tokens=getattr(r.usage, "prompt_tokens", 0), output_tokens=getattr(r.usage, "completion_tokens", 0))
    return {**to_response(_parse(r.choices[0].message.content), hits), "meta": meta}
