"""C / Streamlit 시연 화면 — 질문 → 검색(B) → 답변(C) → 근거·페이지 표시.

실행: streamlit run app.py
공식 채점은 server.py(API)로만 한다. 이 화면은 팀 확인·발표 시연용.
"""
import json
import time
from pathlib import Path

import streamlit as st

from src.generate import generate
from src.pipeline import EMBED_MODEL, GEN_MODEL, NOT_FOUND, UNSUPPORTED, interleave, usage
from src.retriever import retrieve

ROOT = Path(__file__).resolve().parent
EXAMPLES = [json.loads(l)["question"] for l in open(ROOT / "evaluation/dev_questions.jsonl", encoding="utf-8") if l.strip()]

st.set_page_config(page_title="Brother RAG", layout="wide")
st.title("Brother 프린터 설명서 RAG")
st.caption(f"생성 `{GEN_MODEL}` · 임베딩 `{EMBED_MODEL}` · 검색 vector top 5")

pick = st.selectbox("예시 질문 (evaluation/dev_questions.jsonl)", ["직접 입력"] + EXAMPLES)
question = st.text_input("질문", value="" if pick == "직접 입력" else pick)

if st.button("질문하기", type="primary", disabled=not question.strip()):
    t0 = time.perf_counter()
    try:
        r = retrieve(question, mode="vector", top_k=5)
    except Exception as e:  # 인덱스 없음·API 키 없음 등
        st.error(f"검색 오류: {type(e).__name__} — 인덱스(`python src/build_index.py`)와 `.env`의 OPENAI_API_KEY를 확인하세요.")
        st.stop()
    hits = interleave(r["candidates"])
    t_search = time.perf_counter() - t0

    if r["status"] == "unsupported_model":
        out, status = {"answer": UNSUPPORTED, "evidence": [], "abstained": True, "usage": usage()}, "unsupported_model"
    elif not hits:
        status = "retrieval_error" if r["status"] == "retrieval_error" else "abstained"
        out = {"answer": NOT_FOUND, "evidence": [], "abstained": True, "usage": usage()}
    else:
        try:
            out = generate(question, hits)
        except Exception as e:
            st.error(f"답변 생성 오류: {type(e).__name__} — OpenAI API 상태나 키를 확인하세요.")
            st.stop()
        out["usage"] = usage(out.pop("meta", None))
        status = "abstained" if out["abstained"] else "answered"
    total = time.perf_counter() - t0

    left, right = st.columns([3, 2])
    with left:
        st.subheader("답변")
        (st.warning if out["abstained"] else st.success)(f"상태: {status}" + (" (거부)" if out["abstained"] else ""))
        st.write(out["answer"])
        st.markdown("**인용 근거** (채점에는 앞 5개)")
        if out["evidence"]:
            for e in out["evidence"]:
                st.markdown(f"- `{e['document_id']}` · PDF **{e['pdf_page']}쪽**" + (f" · {e['title']}" if e.get("title") else ""))
        else:
            st.caption("근거 없음 (evidence: [])")
    with right:
        st.subheader("측정")
        u = out["usage"]
        c1, c2, c3 = st.columns(3)
        c1.metric("전체 시간", f"{total:.1f}초")
        c2.metric("검색", f"{t_search:.1f}초")
        c3.metric("토큰", f"{u['total_tokens']:,}")
        st.caption(f"검색 상태 `{r['status']}` · 사유 `{r.get('reason')}` · 대상 모델 {r['target_models'] or '없음 (전체 검색)'}")

    st.subheader(f"검색 후보 {len(hits)}개 (B retrieve)")
    for i, h in enumerate(hits, 1):
        with st.expander(f"{i}. `{h['document_id']}` PDF {h['source_pdf_page']}쪽 · {h['score_type']} {h['score']:.4f} · 적용 {', '.join(h['applicable_models'])}"):
            st.text(h["content"][:3000])
